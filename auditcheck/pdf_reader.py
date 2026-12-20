# -*- coding: utf-8 -*-
"""纯标准库 PDF 文本抽取（不依赖 pypdf / pymupdf，保持项目零第三方依赖）。

支持文本型 PDF：
  1. 按 `N G obj ... endobj` 精确切分间接对象，块内用 `/Length` 截出流数据，
     避免「正则跨对象错配」把图像/字体二进制当成内容流；
  2. 对 `/FlateDecode` 流用 `zlib` 解压，跳过 `/Image`、`/ObjStm`、XRef 等非内容流；
  3. 解析 `/ToUnicode` CMap 的 `beginbfchar` / `beginbfrange`，把 CID 映射为 Unicode，
     并按内容流的 `/F1 12 Tf` 指令切换当前字体映射（多字体中文 PDF 必需）；
  4. 从内容流的 `(...) Tj` / `<...> Tj` / `[...] TJ` 指令抽取文本并按 `T*` / `BT` 断行；
  5. 结果做「可打印/有意义字符占比」质量校验，不合格一律抛错。

明确不支持（抛 PdfTextError 并给出可操作提示，绝不返回二进制乱码污染提示词）：
  * 加密 PDF（`/Encrypt`，如 AESV3/R=6）；
  * 扫描件 / 图片型 PDF（`/Subtype /Image`，无文本层）；
  * 无 ToUnicode CMap 且非 ASCII 编码的自定义字体 PDF。
"""

import re
import zlib

# 对象边界：先定位 obj 起始，再在该对象内找 stream，避免跨对象错配
OBJ_HEAD_RE = re.compile(rb"(\d+)\s+\d+\s+obj\b")
STREAM_RE = re.compile(rb"stream(?:\r\n|\n|\r)")
LENGTH_RE = re.compile(rb"/Length\s+(\d+)")
TOUNICODE_RE = re.compile(rb"/ToUnicode\s+(\d+)\s+\d+\s+R")
FONT_RES_RE = re.compile(rb"/([A-Za-z0-9_.+-]+)\s+(\d+)\s+\d+\s+R")
BFCHAR_RE = re.compile(rb"beginbfchar(.*?)endbfchar", re.S)
BFRANGE_RE = re.compile(rb"beginbfrange(.*?)endbfrange", re.S)
HEXPAIR_RE = rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>"
RANGE_RE = rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>"
TOKEN_RE = re.compile(
    rb"\((?:\\.|[^\\()])*\)|<[0-9A-Fa-f\s]+>|/[A-Za-z0-9_.+-]+|T\*|Tj|TJ|Tf|'|BT|ET",
    re.S,
)
MEANINGFUL_RE = re.compile(r"[\u4e00-\u9fffA-Za-z0-9，。；：、（）()《》\[\]【】“”\"'\-—/\\.%,;:！？!?≥≤\s]")
# 明确不支持的过滤器：交给 zlib 会解压失败，直接跳过比盲解压安全
UNSUPPORTED_FILTERS = (
    b"DCTDecode", b"JPXDecode", b"CCITTFaxDecode", b"JBIG2Decode",
    b"ASCII85Decode", b"ASCIIHexDecode", b"LZWDecode", b"RunLengthDecode",
    b"Crypt",
)


class PdfTextError(ValueError):
    """PDF 无法解析、已加密或未提取到可读文本。"""


def _unescape(raw):
    """处理 PDF 字面字符串转义（含八进制 \\ddd）。"""
    out = bytearray()
    i = 0
    simple = {ord("n"): 10, ord("r"): 13, ord("t"): 9,
              ord("b"): 8, ord("f"): 12}
    while i < len(raw):
        c = raw[i]
        if c != 0x5C:                     # 反斜杠
            out.append(c)
            i += 1
            continue
        i += 1
        if i >= len(raw):
            break
        c = raw[i]
        if c in simple:
            out.append(simple[c])
            i += 1
        elif 0x30 <= c <= 0x37:           # 八进制
            j = i
            while j < len(raw) and j < i + 3 and 0x30 <= raw[j] <= 0x37:
                j += 1
            out.append(int(raw[i:j], 8) & 0xFF)
            i = j
        elif c == 0x0A:                   # 续行
            i += 1
        elif c == 0x0D:
            i += 1
            if i < len(raw) and raw[i] == 0x0A:
                i += 1
        else:
            out.append(c)
            i += 1
    return bytes(out)


def _utf16be(hex_bytes):
    return hex_bytes.decode("utf-16-be", errors="ignore")


def _parse_cmap(data):
    """解析 ToUnicode CMap：CID -> Unicode 字符串。"""
    mapping = {}
    for block in BFCHAR_RE.findall(data):
        for src, dst in re.findall(HEXPAIR_RE, block):
            try:
                mapping[int(src, 16)] = _utf16be(bytes.fromhex(dst.decode("ascii")))
            except (ValueError, UnicodeDecodeError):
                continue
    for block in BFRANGE_RE.findall(data):
        for lo, hi, dst in re.findall(RANGE_RE, block):
            try:
                start, end = int(lo, 16), int(hi, 16)
                raw = bytes.fromhex(dst.decode("ascii"))
                base = int.from_bytes(raw[-2:], "big") if len(raw) >= 2 else 0
                for offset, cid in enumerate(range(start, min(end, start + 4096) + 1)):
                    mapping[cid] = chr(base + offset)
            except (ValueError, UnicodeDecodeError):
                continue
    return mapping


def _objects(data):
    """切分间接对象，返回 {对象号: (字典字节, 流字节 或 None)}。

    关键点：块内先找 `stream`，再用 `/Length` 精确截断；`/Length` 为间接引用时
    退回到 `endstream` 边界。这样图像流里的二进制不会被误当作内容流指令。
    """
    objs = {}
    heads = list(OBJ_HEAD_RE.finditer(data))
    for idx, m in enumerate(heads):
        num = int(m.group(1))
        start = m.end()
        end = heads[idx + 1].start() if idx + 1 < len(heads) else len(data)
        e = data.find(b"endobj", start, end)
        block = data[start:(e if e >= 0 else end)]
        sm = STREAM_RE.search(block)
        if not sm:
            objs[num] = (block, None)
            continue
        header = block[:sm.start()]
        raw = block[sm.end():]
        lm = LENGTH_RE.search(header)
        if lm:
            raw = raw[:int(lm.group(1))]
        else:
            raw = raw.split(b"endstream")[0].rstrip(b"\r\n")
        objs[num] = (header, raw)
    return objs


def _decode_stream(header, raw):
    """按过滤器解压流；不支持的过滤器返回 None（不猜测、不盲解压）。"""
    if any(f in header for f in UNSUPPORTED_FILTERS):
        return None
    if b"FlateDecode" in header:
        try:
            return zlib.decompress(raw)
        except zlib.error:
            # 带 /DecodeParms 的 PNG Predictor 流（xref 常见），本项目不消费
            return None
    return raw


def _is_content_stream(header, raw):
    """内容流判定：排除图像/对象流/xref，且必须含文本绘制指令。"""
    if b"/Subtype" in header and b"/Image" in header:
        return False
    if b"/ObjStm" in header or b"/Type /XRef" in header or b"/XRef" in header:
        return False
    if b"ToUnicode" in header or b"beginbfchar" in raw or b"beginbfrange" in raw:
        return False
    return b"BT" in raw and (b"Tj" in raw or b"TJ" in raw)


def _collect_font_maps(objs):
    """返回 (字体资源名 -> CMap, 全局 CMap)。

    字体字典 `/ToUnicode N 0 R` 给出 CID->Unicode；页面资源 `/F1 5 0 R` 给出
    资源名到字体对象的映射。二者齐全时按 `Tf` 精确切换，否则合并为全局映射。
    """
    cmaps_by_obj, global_cmap = {}, {}
    for num, (header, raw) in objs.items():
        dec = _decode_stream(header, raw) if raw is not None else None
        if dec and (b"beginbfchar" in dec or b"beginbfrange" in dec):
            cmaps_by_obj[num] = _parse_cmap(dec)
            global_cmap.update(cmaps_by_obj[num])
    # 字体对象 -> 该字体的 CMap（/ToUnicode N 0 R 指向 CMap 流对象）
    font_cmaps = {}
    for num, (header, _) in objs.items():
        m = TOUNICODE_RE.search(header)
        if m and int(m.group(1)) in cmaps_by_obj:
            font_cmaps[num] = cmaps_by_obj[int(m.group(1))]
    font_maps = {}
    for header, _ in objs.values():
        fm = re.search(rb"/Font\s*<<(.*?)>>", header, re.S)
        if not fm:
            continue
        for name, objnum in FONT_RES_RE.findall(fm.group(1)):
            cmap = font_cmaps.get(int(objnum))
            if cmap:
                font_maps[name.decode("latin-1")] = cmap
    return font_maps, global_cmap


def _decode_string(token, cmap):
    if token.startswith(b"<"):
        hx = re.sub(rb"\s", b"", token[1:-1])
        try:
            raw = bytes.fromhex(hx.decode("ascii"))
        except (ValueError, UnicodeDecodeError):
            return ""
    else:
        raw = _unescape(token[1:-1])
    if not raw:
        return ""
    # CID 字符串：2 字节一组查 ToUnicode 映射（中文 PDF 主要路径）
    if cmap and len(raw) % 2 == 0:
        chars = [cmap.get(int.from_bytes(raw[i:i + 2], "big"))
                 for i in range(0, len(raw), 2)]
        if any(c is not None for c in chars):
            return "".join(c or "" for c in chars)
    if raw.startswith(b"\xfe\xff"):
        return raw[2:].decode("utf-16-be", errors="ignore")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1", errors="ignore")


def _content_text(raw, cmap, font_maps):
    """按 Tj/TJ/T*/BT 指令把内容流还原为多行文本，支持 /F1 12 Tf 切换 CMap。"""
    lines, pending = [], []
    cur_cmap = cmap
    pending_font = None

    def flush():
        if pending:
            lines.append("".join(pending))
            pending.clear()

    for m in TOKEN_RE.finditer(raw):
        t = m.group(0)
        if t.startswith(b"(") or t.startswith(b"<"):
            s = _decode_string(t, cur_cmap)
            if s:
                pending.append(s)
        elif t.startswith(b"/"):
            pending_font = t[1:].decode("latin-1")
        elif t == b"Tf":
            if pending_font:
                cur_cmap = font_maps.get(pending_font, cmap)
            pending_font = None
        else:                              # Tj / TJ / ' / T* / BT / ET
            flush()
    flush()
    return "\n".join(x for x in lines if x.strip())


def _text_quality(text):
    """有意义字符占比：低于阈值说明抽出来的是二进制乱码，应报错而非入库。"""
    if not text:
        return 0.0
    meaningful = sum(len(x) for x in MEANINGFUL_RE.findall(text))
    printable = sum(1 for ch in text if ch.isprintable() or ch in "\n\t")
    return min(meaningful, printable) / len(text)


def extract_pdf_text(data):
    """从 PDF 字节抽取纯文本；失败/加密/扫描件时抛 PdfTextError。"""
    if not data or b"%PDF-" not in data[:1024]:
        raise PdfTextError("不是有效的 PDF 文件（缺少 %PDF- 文件头）")
    if re.search(rb"/Encrypt\s+\d+\s+\d+\s+R", data):
        raise PdfTextError("该 PDF 已加密（AES/Standard 安全处理），无法用零依赖解析器提取文本；"
                           "请先用 PDF 阅读器另存为未加密的文本型 PDF，或改用 .md/.txt / 直接粘贴标准文本")
    objs = _objects(data)
    if not objs:
        raise PdfTextError("该 PDF 不含可解析的间接对象，可能为扫描件，请改用文本型 PDF 或粘贴文本")
    font_maps, cmap = _collect_font_maps(objs)
    image_count = sum(1 for h, r in objs.values() if r is not None and b"/Image" in h)
    parts = []
    for header, raw in objs.values():
        if raw is None:
            continue
        dec = _decode_stream(header, raw)
        if dec is None or not _is_content_stream(header, dec):
            continue
        text = _content_text(dec, cmap, font_maps)
        if text.strip() and _text_quality(text) >= 0.70:
            parts.append(text)
    result = re.sub(r"\n{3,}", "\n\n", "\n".join(parts)).strip()
    if len(result) < 4 or _text_quality(result) < 0.70:
        hint = ("该 PDF 以图片为主（检测到 %d 个图像流），可能为扫描件" % image_count
                if image_count else "该 PDF 未提取到可解析文本")
        raise PdfTextError(hint + "；请改用文本型 PDF、.md/.txt 或直接粘贴标准文本")
    return result
