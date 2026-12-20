# -*- coding: utf-8 -*-
"""数据输入模块：读取标准文本、企业体系文件、检查表模板 .docx。

设计要点：
  * DataReader 只做「字节/文件 -> 纯文本」，不掺杂业务判断（高内聚、低耦合）；
  * DocxTemplateParser 用 zipfile + ElementTree 直接读 OpenXML，不依赖 python-docx，
    保证在 VSCode / TRAE 的任一标准 Python 环境中零依赖可复现；
  * 制度/记录分类规则来自 itss-checklist-filler 技能的工作流约定。
"""

import os
import re
import zipfile
import xml.etree.ElementTree as ET

from .models import Clause, ChecklistTemplate, EvidenceDoc, TableSpec
from .pdf_reader import extract_pdf_text

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W}
CLAUSE_RE = re.compile(r"^(\d+\.\d+(?:\.\d+)?)\s*(.*)$")
# 兼容真实体系文件命名：EBJ-ITSS-0501、Aero-Top{ITSS-0401}（花括号包裹）、纯 ITSS-0401
DOC_NO_RE = re.compile(r"\b([A-Za-z][A-Za-z0-9_-]*-?ITSS-?\d{3,4}|\d{4}-[A-Za-z]+-\d{3,4}|\{?ITSS-?\d{3,4}\}?)\b", re.I)
SYSTEM_KEYWORDS = ("制度", "规范", "办法", "规程", "手册", "程序文件", "管理规定")


def _cell_text(cell):
    return "".join(t.text or "" for t in cell.findall(".//w:t", NS)).strip()


def _doc_text_from_xml(root):
    """按段落提取 docx 全部文本（用于体系文件 .docx 输入）。"""
    lines = []
    for p in root.findall(".//w:p", NS):
        s = "".join(t.text or "" for t in p.findall(".//w:t", NS)).strip()
        if s:
            lines.append(s)
    return "\n".join(lines)


def _split_sub_items(requirement):
    """把条款要求按 a) b) c) 拆成子要求列表。"""
    matches = re.findall(r"([a-z])\)\s*(.*?)(?=\s*[a-z]\)\s*|$)", requirement, re.S)
    out = []
    for letter, body in matches:
        body = re.sub(r"\s+", "", body).strip("；;。 ")
        if body:
            out.append(f"{letter}) {body}")
    return out


class DataReader:
    """统一文本读取器（数据输入模块基类）。"""

    SUPPORTED = (".txt", ".md", ".json", ".docx", ".csv", ".pdf")

    @staticmethod
    def read_pdf_bytes(data):
        """从 PDF 字节抽取文本（供 Web 端 base64 上传的标准文件使用）。"""
        return extract_pdf_text(data)

    @staticmethod
    def read_text(path):
        ext = os.path.splitext(path)[1].lower()
        if ext == ".docx":
            with zipfile.ZipFile(path) as z:
                root = ET.fromstring(z.read("word/document.xml"))
            return _doc_text_from_xml(root)
        if ext == ".pdf":
            with open(path, "rb") as f:
                return DataReader.read_pdf_bytes(f.read())
        if ext in (".txt", ".md", ".json", ".csv"):
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                return f.read()
        raise ValueError(f"不支持的文件格式：{ext}（支持 {', '.join(DataReader.SUPPORTED)}）")

    @staticmethod
    def classify(name, text=""):
        """返回 (kind, doc_no)：制度文件带编号，记录文件不带编号。"""
        stem = os.path.splitext(os.path.basename(name))[0]
        m = DOC_NO_RE.search(stem) or DOC_NO_RE.search(text[:200])
        # 花括号编号（Aero-Top{ITSS-0401}）匹配结果可能带左花括号，统一剥离
        doc_no = m.group(1).strip("{}") if m else ""
        if doc_no and any(k in stem for k in SYSTEM_KEYWORDS):
            return "制度", doc_no
        if any(k in stem for k in SYSTEM_KEYWORDS) and ("文件编号" in text[:200]):
            return "制度", doc_no
        return "记录", ""

    @classmethod
    def read_evidence(cls, name, text):
        kind, doc_no = cls.classify(name, text)
        stem = os.path.splitext(os.path.basename(name))[0]
        return EvidenceDoc(name=stem, text=text, kind=kind, doc_no=doc_no)

    @classmethod
    def iter_folder(cls, folder):
        """递归遍历体系文件夹，保序返回 [(相对路径名, 绝对路径)]。

        真实受评估组织的体系材料通常按「1-运维服务目录 / 3-能力管理 / 制度」等子目录归档，
        因此必须递归；跳过 Office 打开时产生的 `~$` 临时锁文件与不支持的扩展名。
        相对路径以 / 分隔作为材料名，避免不同子目录同名文件互相覆盖。
        """
        out = []
        for root, dirs, files in os.walk(folder):
            dirs.sort()
            for fn in sorted(files):
                if fn.startswith("~$") or os.path.splitext(fn)[1].lower() not in cls.SUPPORTED:
                    continue
                path = os.path.join(root, fn)
                rel = os.path.relpath(path, folder).replace(os.sep, "/")
                out.append((rel, path))
        return out

    @classmethod
    def read_folder(cls, folder):
        """读取一个文件夹（含子目录）内的全部体系文件/记录，返回 list[EvidenceDoc]。"""
        return [cls.read_evidence(rel, cls.read_text(path))
                for rel, path in cls.iter_folder(folder)]


class DocxTemplateParser:
    """解析检查表模板 .docx -> ChecklistTemplate（面向对象封装解析逻辑）。"""

    def __init__(self, path):
        self.path = path
        with zipfile.ZipFile(path) as z:
            self._root = ET.fromstring(z.read("word/document.xml"))
        self._tables = self._root.findall(".//w:tbl", NS)

    def parse(self):
        clauses, specs = [], []
        for ti, tbl in enumerate(self._tables):
            rows = tbl.findall("w:tr", NS)
            header = [_cell_text(c) for c in rows[0].findall("w:tc", NS)] if rows else []
            codes = []
            for row in rows[1:]:
                cells = row.findall("w:tc", NS)
                if len(cells) < 2:
                    continue
                first = _cell_text(cells[0])
                m = CLAUSE_RE.match(first)
                if not m:
                    continue  # 跳过表头、说明行
                code, title = m.group(1), m.group(2).strip()
                requirement = _cell_text(cells[1])
                clauses.append(Clause(
                    code=code, title=title, requirement=requirement,
                    sub_items=_split_sub_items(requirement),
                ))
                codes.append(code)
            specs.append(TableSpec(index=ti, header=header, clause_codes=codes))
        return ChecklistTemplate(
            name=os.path.basename(self.path), source_path=self.path,
            clauses=clauses, tables=specs,
        )

    def summary(self):
        t = self.parse()
        return {"模板": t.name, "表格数": len(t.tables), "条款数": len(t.clauses),
                "领域": sorted({c.domain for c in t.clauses})}


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        print(DocxTemplateParser(sys.argv[1]).summary())
