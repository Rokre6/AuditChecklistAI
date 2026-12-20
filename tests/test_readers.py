# -*- coding: utf-8 -*-
"""数据输入模块单元测试：模板解析与体系文件读取。"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from auditcheck.readers import DataReader, DocxTemplateParser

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


if __name__ == "__main__":
    unittest.main(verbosity=2)
