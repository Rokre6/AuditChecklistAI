# -*- coding: utf-8 -*-
"""数据输入模块单元测试：模板解析、体系文件读取、子目录归档与编号识别。"""

import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from auditcheck.analyzer import ClauseAnalyzer
from auditcheck.llm import RuleBasedProvider
from auditcheck.models import ChecklistItem
from auditcheck.readers import DataReader, DocxTemplateParser
from auditcheck.validator import ChecklistValidator

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TPL1 = os.path.join(ROOT, "templates", "ITSS检查表(能力、质量、应急、交付、技术）.docx")
TPL2 = os.path.join(ROOT, "templates", "ITSS检查表(人员、过程、资源).docx")
DOCS = os.path.join(ROOT, "examples", "docs")


class TestTemplateParser(unittest.TestCase):
    def test_parse_counts(self):
        self.assertEqual(len(DocxTemplateParser(TPL1).parse().clauses), 20)
        self.assertEqual(len(DocxTemplateParser(TPL2).parse().clauses), 23)

    def test_table_specs(self):
        t = DocxTemplateParser(TPL1).parse()
        self.assertEqual(len(t.tables), 5)
        self.assertEqual(sum(len(x.clause_codes) for x in t.tables), 20)
        self.assertIn("评估情况说明", t.tables[0].header)

    def test_sub_items(self):
        t = DocxTemplateParser(TPL1).parse()
        c = t.clause_dict["7.1.1"]
        self.assertGreaterEqual(len(c.sub_items), 3)
        self.assertTrue(all(x[1] == ")" for x in c.sub_items))
        self.assertEqual(c.domain, "能力管理")

    def test_precise_clause_code(self):
        t = DocxTemplateParser(TPL2).parse()
        self.assertIn("7.4.10", t.clause_dict)
        self.assertIn("7.4.11", t.clause_dict)

    def test_clause_dict_o1(self):
        t = DocxTemplateParser(TPL1).parse()
        self.assertEqual(t.clause_dict["7.8.2"].title, "应急预案")


class TestDataReader(unittest.TestCase):
    def test_classify_system(self):
        kind, no = DataReader.classify("EBJ-ITSS-0801 人员招聘管理制度.md")
        self.assertEqual(kind, "制度")
        self.assertEqual(no.upper(), "EBJ-ITSS-0801")

    def test_classify_record(self):
        kind, no = DataReader.classify("培训记录.md")
        self.assertEqual(kind, "记录")
        self.assertEqual(no, "")

    def test_read_folder(self):
        docs = DataReader.read_folder(DOCS)
        self.assertEqual(len(docs), 11)
        self.assertEqual(sum(1 for d in docs if d.kind == "制度"), 5)
        self.assertEqual(sum(1 for d in docs if d.kind == "记录"), 6)
        self.assertTrue(all(d.text.strip() for d in docs))

    def test_read_standard(self):
        text = DataReader.read_text(os.path.join(ROOT, "examples", "standard.md"))
        self.assertIn("7.1", text)
        self.assertIn("GB/T 28827.1-2022", text)

    def test_unsupported_ext(self):
        with self.assertRaises(ValueError):
            DataReader.read_text("a.exe")


SYS_TEXT = ("文件编号：ITSS-0301\n"
            "本制度规定运维服务能力管理计划的编制、实施、监督与考核要求。\n"
            "能力指标完成率 96.2%（考核要求≥95%），缺陷闭环率 97.4%（考核要求≥90%）。\n"
            "访谈对象：能力管理部经理张三。\n")
REC_TEXT = ("2026年度运维服务能力管理计划明确人员、资源、技术、过程四要素的年度目标。\n"
            "本年度服务质量目标为客户满意度 95.5%（考核要求≥95%），按季度跟踪考核。\n"
            "访谈对象：质量管理部经理李四。\n")


def make_nested_folder(base):
    """构造与真实受评估组织一致的子目录归档结构（含临时锁文件与非支持格式）。"""
    layout = [
        ("3-能力管理/Aero-Top{ITSS-0301} 运维服务能力管理制度.md", SYS_TEXT),
        ("3-能力管理/2026年度运维服务能力管理计划.md", REC_TEXT),
        ("4-质量管理/制度/Aero-Top{ITSS-0401} 运维服务质量管理制度.md", SYS_TEXT),
        ("1-运维服务目录/Aero-Top{ITSS-0102} 运维服务目录.md", REC_TEXT),
        ("~$临时锁文件.md", "不应被读取"),
        ("说明.xlsx", "不支持格式"),
    ]
    for rel, text in layout:
        path = os.path.join(base, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    return base


class TestNestedFolder(unittest.TestCase):
    """回归：真实体系材料按子目录归档、编号形如 Aero-Top{ITSS-0401}。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = make_nested_folder(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_iter_folder_recursive_and_ordered(self):
        pairs = DataReader.iter_folder(self.folder)
        names = [rel for rel, _ in pairs]
        self.assertEqual(len(names), 4)                 # 临时锁文件与非支持格式被跳过
        self.assertEqual(names, sorted(names))          # 保序可复现
        self.assertTrue(all("/" in n and "\\" not in n for n in names))
        self.assertTrue(all(os.path.isabs(p) and os.path.isfile(p) for _, p in pairs))

    def test_read_folder_names_are_file_stems(self):
        """相对路径只用于遍历与暂存登记，EvidenceDoc.name 保持纯文件名（书名号内不出现路径）。"""
        docs = DataReader.read_folder(self.folder)
        self.assertEqual(len(docs), 4)
        self.assertIn("Aero-Top{ITSS-0401} 运维服务质量管理制度", [d.name for d in docs])
        self.assertFalse(any("/" in d.name or "\\" in d.name for d in docs))

    def test_classify_braced_doc_no(self):
        docs = DataReader.read_folder(self.folder)
        sys_doc = next(d for d in docs if "运维服务能力管理制度" in d.name)
        self.assertEqual(sys_doc.kind, "制度")
        self.assertEqual(sys_doc.doc_no, "ITSS-0301")
        rec_doc = next(d for d in docs if "运维服务能力管理计划" in d.name)
        self.assertEqual(rec_doc.kind, "记录")
        self.assertEqual(rec_doc.doc_no, "")
        # 旧版命名仍兼容
        self.assertEqual(DataReader.classify("EBJ-ITSS-0801 人员招聘管理制度.md"),
                         ("制度", "EBJ-ITSS-0801"))

    def test_citation_uses_basename_only(self):
        """书名号内只放文件名，绝不把归档路径写进检查表。"""
        docs = DataReader.read_folder(self.folder)
        systems = [d for d in docs if d.kind == "制度"]
        self.assertGreaterEqual(len(systems), 1)
        for d in docs:
            self.assertNotIn("/", d.citation)
            self.assertNotIn("\\", d.citation)
        for d in systems:
            self.assertIn("ITSS-", d.citation)          # 制度引用带编号

    def test_nested_materials_pass_double_label_validation(self):
        """端到端回归：子目录归档材料生成结果不得因「缺制度/记录」报硬错误。"""
        docs = DataReader.read_folder(self.folder)
        tpl = DocxTemplateParser(TPL1).parse()
        provider = RuleBasedProvider()
        items = []
        for c in tpl.enabled_clauses:
            raw = provider.generate(c, docs)
            items.append(ChecklistItem.from_dict({**raw, "clause_code": c.code}))
        report = ChecklistValidator(tpl, items, docs).validate()
        self.assertTrue(report["passed"], report["hard"])
        self.assertEqual(report["stats"]["materials"], 4)
        self.assertGreater(report["stats"]["material_grounding"], 0.30)

    def test_analyzer_scopes_nested_materials(self):
        docs = DataReader.read_folder(self.folder)
        tpl = DocxTemplateParser(TPL1).parse()
        item, _ = ClauseAnalyzer().analyze_clause(tpl.enabled_clauses[0], docs)
        allowed = {d.citation for d in docs}
        self.assertTrue(set(item.evidence_refs).issubset({d.name for d in docs}))
        for cite in re.findall(r"《[^》]+》", item.files_text):
            self.assertIn(cite, allowed)


if __name__ == "__main__":
    unittest.main(verbosity=2)
