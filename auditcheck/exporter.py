# -*- coding: utf-8 -*-
"""结果展示模块：导出已填写 .docx、JSON、HTML 展示页与校验报告。

docx 回写沿用 itss-checklist-filler 技能的 OpenXML 操作规范：
  * 精确条款匹配（正则 ^7.4.1，避免 7.4.1 误配 7.4.10）；
  * Col2 保留「检查的文件或记录：」「访谈对象：」标签前缀，不整格覆盖；
  * Col3 一段一事：克隆段落生成多个独立 w:p；
  * Col4 统一「满足要求」并清理模板自带的多余「:」段落。
"""

import copy
import html
import json
import os
import re
import zipfile
import xml.etree.ElementTree as ET

from .models import ChecklistItem

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W}
Q = lambda tag: f"{{{W}}}{tag}"
CLAUSE_HEAD_RE = re.compile(r"^(\d+\.\d+(?:\.\d+)?)")


def _register_namespaces(xml_bytes):
    """注册原文档所有命名空间前缀，避免 ET 重写后 mc:Ignorable 引用失效。"""
    for prefix, uri in re.findall(rb'xmlns:([A-Za-z0-9]+)="([^"]+)"', xml_bytes):
        try:
            ET.register_namespace(prefix.decode(), uri.decode())
        except ValueError:
            pass


def _cell_text(cell):
    return "".join(t.text or "" for t in cell.findall(".//w:t", NS)).strip()


def _paragraphs(cell):
    return cell.findall("w:p", NS)


def _set_paragraph_text(p, text):
    """把段落文本设为 text：复用第一个 w:t，清空其余 w:t；无 run 时新建 run。"""
    ts = p.findall(".//w:t", NS)
    if ts:
        ts[0].text = text
        for t in ts[1:]:
            t.text = ""
    else:
        r = ET.SubElement(p, Q("r"))
        t = ET.SubElement(r, Q("t"))
        t.text = text
    return p


def _clone_paragraph(p, text):
    np = copy.deepcopy(p)
    for t in np.findall(".//w:t", NS):
        t.text = ""
    return _set_paragraph_text(np, text)


def _fill_col2(cell, files_text, interview):
    """保留两个标签前缀，分别写入文件清单与访谈对象。"""
    ps = _paragraphs(cell)
    idx_f = next((i for i, p in enumerate(ps) if "检查的文件或记录" in _cell_text(p)), None)
    idx_i = next((i for i, p in enumerate(ps) if "访谈对象" in _cell_text(p)), None)
    if idx_f is None:
        idx_f = 0
        if ps:
            _set_paragraph_text(ps[0], "检查的文件或记录：" + files_text)
    else:
        _set_paragraph_text(ps[idx_f], "检查的文件或记录：" + files_text)
    if idx_i is None or idx_i == idx_f:
        base = ps[idx_f]
        newp = _clone_paragraph(base, "访谈对象：" + interview)
        cell.insert(list(cell).index(base) + 1, newp)
    else:
        _set_paragraph_text(ps[idx_i], "访谈对象：" + interview)
    # 清理仅含冒号的空段落
    for p in _paragraphs(cell):
        s = _cell_text(p).strip()
        if s in ("：", ":", ""):
            continue  # 保留空段落不影响显示；不删除以免破坏结构


def _fill_col3(cell, descriptions):
    ps = _paragraphs(cell)
    if not ps:
        p = ET.SubElement(cell, Q("p"))
        _set_paragraph_text(p, descriptions[0] if descriptions else "")
        ps = [p]
    _set_paragraph_text(ps[0], descriptions[0] if descriptions else "")
    for p in ps[1:]:
        for t in p.findall(".//w:t", NS):
            t.text = ""
    parent_pos = list(cell).index(ps[0]) + 1
    for i, desc in enumerate(descriptions[1:], 1):
        cell.insert(parent_pos + i - 1, _clone_paragraph(ps[0], desc))


def _fill_col4(cell, finding):
    ps = _paragraphs(cell)
    if ps:
        _set_paragraph_text(ps[0], finding)
        for p in ps[1:]:
            for t in p.findall(".//w:t", NS):
                t.text = ""


class ResultExporter:
    """结果展示与文件保存（对应实验目的「ResultExporter」类）。"""

    def __init__(self, project):
        self.project = project

    # ------------------------------------------------------------ .docx
    def export_docx(self, out_path, template_path=None):
        src = template_path or self.project.template.source_path
        if not src or not os.path.exists(src):
            raise FileNotFoundError(f"找不到检查表模板：{src}")
        results = self.project.result_dict
        with zipfile.ZipFile(src) as z:
            items = {i.filename: z.read(i.filename) for i in z.infolist()}
        xml_bytes = items["word/document.xml"]
        _register_namespaces(xml_bytes)
        root = ET.fromstring(xml_bytes)
        filled = []
        for tbl in root.findall(".//w:tbl", NS):
            for row in tbl.findall("w:tr", NS):
                cells = row.findall("w:tc", NS)
                if len(cells) < 5:
                    continue
                m = CLAUSE_HEAD_RE.match(_cell_text(cells[0]))
                if not m:
                    continue
                code = m.group(1)
                item = results.get(code)
                if not item:
                    continue
                _fill_col2(cells[2], item.files_text, item.interview)
                _fill_col3(cells[3], item.descriptions)
                _fill_col4(cells[4], item.finding)
                filled.append(code)
        items["word/document.xml"] = ET.tostring(root, encoding="UTF-8", xml_declaration=True)
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
            for name, data in items.items():
                z.writestr(name, data)
        return {"path": out_path, "filled_clauses": filled, "count": len(filled)}

    # ------------------------------------------------------------ .json
    def export_json(self, out_path):
        data = {
            "project": self.project.name, "state": self.project.state,
            "template": self.project.template.name,
            "clause_count": len(self.project.results),
            "model": self.project.model, "provider": self.project.provider,
            "evidence_fingerprint": self.project.evidence_fingerprint,
            "materials": [{"name": d.name, "kind": d.kind} for d in self.project.evidence],
            "items": [r.to_dict() for r in self.project.results],
            "trace": self.project.trace,
        }
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return out_path

    # ------------------------------------------------------------ .html
    def export_html(self, out_path, validation=None):
        rows = []
        for c in self.project.template.enabled_clauses:
            r = self.project.result_dict.get(c.code)
            if not r:
                continue
            descs = "".join(f"<p>{html.escape(d)}</p>" for d in r.descriptions)
            rows.append(
                "<tr><td class='code'>{code}<br><span>{domain}</span></td>"
                "<td>{files}</td><td>{interview}</td><td>{descs}</td>"
                "<td class='ok'>{finding}</td><td class='src'>{src}</td></tr>".format(
                    code=html.escape(c.code), domain=html.escape(c.domain),
                    files=html.escape(r.files_text), interview=html.escape(r.interview),
                    descs=descs, finding=html.escape(r.finding),
                    src=html.escape("、".join(r.evidence_refs)),
                )
            )
        val = validation or {}
        hard = val.get("hard", [])
        badge = ("<span class='badge ok'>校验通过</span>" if not hard
                 else f"<span class='badge bad'>{len(hard)} 项硬错误</span>")
        page = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<title>审核检查表生成结果</title><style>
body{{font-family:"Microsoft YaHei",sans-serif;background:#F5F7FA;color:#1F2937;margin:24px}}
h1{{color:#0056D2;font-size:22px}} .card{{background:#fff;border-radius:8px;padding:18px;margin-bottom:18px}}
table{{border-collapse:collapse;width:100%;font-size:13px}} th,td{{border:1px solid #E5E7EB;padding:8px;vertical-align:top}}
th{{background:#0056D2;color:#fff}} td.code{{font-weight:bold;white-space:nowrap}} td.code span{{color:#6B7280;font-weight:normal}}
td.ok{{color:#B45309;white-space:nowrap}} td.src{{color:#6B7280;font-size:12px}}
.badge{{padding:4px 10px;border-radius:12px;font-size:12px}} .badge.ok{{background:#E8F0FE;color:#0056D2}}
.badge.bad{{background:#FEE2E2;color:#B91C1C}} p{{margin:4px 0}}
</style></head><body><h1>管理体系审核检查表 · 生成结果</h1>
<div class="card">项目：{name} ｜ 模板：{tpl} ｜ 完成条款：{n} 条 ｜ {badge}
<div style="font-size:12px;color:#6B7280;margin-top:8px">所选模型：{model} ｜ 实际提供方：{provider} ｜
第二步体系文件夹材料：{nm} 份（指纹 {fp}） ｜ 说明与材料原文平均重合度：{ground}</div></div>
<div class="card"><table><thead><tr><th>条款</th><th>检查的文件或记录</th><th>访谈对象</th>
<th>评估情况说明</th><th>评估发现</th><th>证据溯源</th></tr></thead>
<tbody>{rows}</tbody></table></div></body></html>""".format(
            name=html.escape(self.project.name), tpl=html.escape(self.project.template.name),
            n=len(rows), badge=badge, rows="".join(rows),
            model=html.escape(self.project.model or "-"),
            provider=html.escape(self.project.provider or "-"),
            nm=len(self.project.evidence),
            fp=html.escape(self.project.evidence_fingerprint or "-"),
            ground=f"{(validation or {}).get('stats', {}).get('material_grounding', 0) * 100:.0f}%",
        )
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(page)
        return out_path

    def export_validation_report(self, out_path, validation):
        lines = ["# 检查表校验报告", "",
                 f"- 结论：{'通过' if validation['passed'] else '未通过'}",
                 f"- 条款数：{validation['stats']['clauses']}",
                 f"- 第二步体系文件夹材料：{validation['stats'].get('materials', 0)} 份"
                 f"（指纹 {self.project.evidence_fingerprint or '-'}）",
                 f"- 评估说明与材料原文平均重合度："
                 f"{validation['stats'].get('material_grounding', 0) * 100:.0f}%",
                 f"- 硬性错误：{len(validation['hard'])}，提示项：{len(validation['warn'])}", ""]
        if validation["hard"]:
            lines += ["## 硬性错误"] + [f"- {x}" for x in validation["hard"]] + [""]
        if validation["warn"]:
            lines += ["## 提示项"] + [f"- {x}" for x in validation["warn"]] + [""]
        with open(out_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        return out_path
