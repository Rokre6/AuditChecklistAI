# -*- coding: utf-8 -*-
"""PDF 标准上传与纯标准库文本抽取器单元测试。

测试样本全部由本文件按 PDF 规范即时构造（不依赖外部 PDF 文件、不依赖第三方库），
保证在 VSCode / TRAE / 任一带标准库的 Python 环境中可复现。
"""

import os
import tempfile
import unittest
import zlib

from auditcheck.pdf_reader import PdfTextError, _text_quality, extract_pdf_text
from auditcheck.readers import DataReader

CN_TEXT = "GB/T 28827.1-2022 信息技术服务 运行维护服务能力成熟度模型"
STREAM_HEX = ""


def _cmap(text):
    """为文本中每个字符分配一个 CID，生成标准 ToUnicode CMap 流。"""
    pairs = []
    for i, ch in enumerate(text, start=1):
        u = ch.encode("utf-16-be").hex().upper()
        pairs.append("<%04X> <%s>" % (i, u))
    body = ("\n".join(pairs) + "\n").encode("ascii")
    return (b"/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n"
            + str(len(pairs)).encode("ascii")
            + b" beginbfchar\n" + body + b"endbfchar\nendcmap\nend end\n")


def _cid_hex(text):
    return "".join("%04X" % i for i in range(1, len(text) + 1)).encode("ascii")


def _assemble(objs, tail=b""):
    """按对象号输出带 xref/trailer 的完整 PDF 字节。"""
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = {}
    for num in sorted(objs):
        offsets[num] = len(out)
        out += b"%d 0 obj\n" % num + objs[num] + b"\nendobj\n"
    xref = len(out)
    size = max(objs) + 1
    out += b"xref\n0 %d\n" % size + b"0000000000 65535 f \n"
    for num in sorted(objs):
        out += b"%010d 00000 n \n" % offsets[num]
    out += b"trailer\n<</Size %d/Root 1 0 R%s>>\nstartxref\n%d\n%%%%EOF\n" % (
        size, tail, xref)
    return bytes(out)


def _stream(data, flate=False, extra=b""):
    body = zlib.compress(data) if flate else data
    filt = b"/Filter/FlateDecode" if flate else b""
    return b"<</Length %d%s%s>>\nstream\n" % (len(body), filt, extra) + body + b"\nendstream"


def _chinese_pdf(text=CN_TEXT, flate=False):
    content = b"BT /F1 12 Tf 72 720 Td <" + _cid_hex(text) + b"> Tj ET\n"
    cmap = _cmap(text)
    return _assemble({
        1: b"<</Type/Catalog/Pages 2 0 R>>",
        2: b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        3: b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]"
           b"/Resources<</Font<</F1 5 0 R>>>>/Contents 4 0 R>>",
        4: _stream(content, flate),
        5: b"<</Type/Font/Subtype/Type0/BaseFont/STSong/Encoding/Identity-H"
           b"/ToUnicode 6 0 R>>",
        6: _stream(cmap, flate),
    })


def _two_font_pdf():
    """F1 -> 中文，F2 -> 标准；验证 /F1 12 Tf 切换 CMap 不串字。"""
    t1, t2 = "中文", "标准"
    content = (b"BT /F1 12 Tf <" + _cid_hex(t1) + b"> Tj ET\n"
               b"BT /F2 12 Tf <" + _cid_hex(t2) + b"> Tj ET\n")
    return _assemble({
        1: b"<</Type/Catalog/Pages 2 0 R>>",
        2: b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        3: b"<</Type/Page/Resources<</Font<</F1 5 0 R/F2 7 0 R>>>>/Contents 4 0 R>>",
        4: _stream(content),
        5: b"<</Type/Font/Subtype/Type0/ToUnicode 6 0 R>>",
        6: _stream(_cmap(t1)),
        7: b"<</Type/Font/Subtype/Type0/ToUnicode 8 0 R>>",
        8: _stream(_cmap(t2)),
    })


def _ascii_pdf(text=b"GB/T 28827.1-2022 General Requirements"):
    content = b"BT /F1 12 Tf (" + text + b") Tj ET\n"
    return _assemble({
        1: b"<</Type/Catalog/Pages 2 0 R>>",
        2: b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        3: b"<</Type/Page/Resources<</Font<</F1 5 0 R>>>>/Contents 4 0 R>>",
        4: _stream(content),
        5: b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    })


def _image_only_pdf():
    """扫描件/图片型 PDF：只有 /Subtype /Image 流，没有文本层。"""
    return _assemble({
        1: b"<</Type/Catalog/Pages 2 0 R>>",
        2: b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        3: b"<</Type/Page/Resources<</XObject<</Im0 4 0 R>>>>>>",
        4: _stream(b"\xff\xd8\xff\xe0JFIF\x00" + b"\x80\xff" * 40,
                   extra=b"/Subtype/Image/Width 10/Height 10/ColorSpace/DeviceRGB"
                         b"/BitsPerComponent 8/Filter/DCTDecode"),
    })


class TestPdfTextExtraction(unittest.TestCase):

    def test_chinese_text_plain(self):
        self.assertEqual(extract_pdf_text(_chinese_pdf()), CN_TEXT)

    def test_chinese_text_flate(self):
        self.assertEqual(extract_pdf_text(_chinese_pdf(flate=True)), CN_TEXT)

    def test_two_fonts_switch_cmap(self):
        self.assertEqual(extract_pdf_text(_two_font_pdf()), "中文\n标准")

    def test_ascii_literal_string(self):
        self.assertEqual(extract_pdf_text(_ascii_pdf()),
                         "GB/T 28827.1-2022 General Requirements")

    def test_non_pdf_rejected(self):
        with self.assertRaisesRegex(PdfTextError, "不是有效的 PDF"):
            extract_pdf_text(b"just some plain text, not a pdf")

    def test_empty_rejected(self):
        with self.assertRaises(PdfTextError):
            extract_pdf_text(b"")

    def test_encrypted_pdf_rejected(self):
        d = _chinese_pdf()
        d = d.replace(b"<</Size 7/Root 1 0 R>>",
                      b"<</Size 7/Root 1 0 R/Encrypt 9 0 R>>")
        with self.assertRaisesRegex(PdfTextError, "已加密"):
            extract_pdf_text(d)

    def test_image_only_pdf_rejected(self):
        with self.assertRaisesRegex(PdfTextError, "扫描件|图片"):
            extract_pdf_text(_image_only_pdf())

    def test_binary_garbage_rejected(self):
        """内容流虽含 BT/Tj 但为二进制乱码时不得作为标准文本入库。"""
        garbage = b"BT (\x00\xff\x80\x1b\x7f\xfe) Tj ET\n" * 3
        d = _assemble({
            1: b"<</Type/Catalog/Pages 2 0 R>>",
            2: b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            3: b"<</Type/Page/Contents 4 0 R>>",
            4: _stream(garbage),
        })
        with self.assertRaises(PdfTextError):
            extract_pdf_text(d)

    def test_text_quality_thresholds(self):
        self.assertGreaterEqual(_text_quality("信息技术服务运行维护服务能力成熟度模型"), 0.95)
        self.assertLess(_text_quality("\x00\xff\x80\x1b\x7f\xfe"), 0.70)


class TestDataReaderPdf(unittest.TestCase):

    def test_supported_includes_pdf(self):
        self.assertIn(".pdf", DataReader.SUPPORTED)

    def test_read_pdf_bytes(self):
        self.assertEqual(DataReader.read_pdf_bytes(_chinese_pdf()), CN_TEXT)

    def test_read_text_pdf_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "standard.pdf")
            with open(path, "wb") as f:
                f.write(_chinese_pdf())
            self.assertEqual(DataReader.read_text(path), CN_TEXT)

    def test_read_folder_includes_pdf(self):
        """第二步体系文件夹若含 PDF 材料也应被读取（与 SUPPORTED 保持一致）。"""
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "巡检记录.md"), "w", encoding="utf-8") as f:
                f.write("2026年3月完成设备巡检，结果合格。")
            with open(os.path.join(tmp, "运维服务能力管理制度.pdf"), "wb") as f:
                f.write(_chinese_pdf())
            docs = DataReader.read_folder(tmp)
            self.assertEqual(len(docs), 2)
            self.assertTrue(any(d.text == CN_TEXT for d in docs))

    def test_read_pdf_error_propagates(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "scan.pdf")
            with open(path, "wb") as f:
                f.write(_image_only_pdf())
            with self.assertRaises(PdfTextError):
                DataReader.read_text(path)


if __name__ == "__main__":
    unittest.main()
