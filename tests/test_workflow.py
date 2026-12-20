# -*- coding: utf-8 -*-
"""三步流程、导出、校验与持久化的端到端单元测试。"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from auditcheck.accounts import DEMO_EMAIL, DEMO_PASSWORD
from auditcheck.blank_generator import BlankChecklistGenerator
from auditcheck.models import (STATE_BLANK, STATE_COMPLETED, STATE_CONFIRMED,
                              STATE_SUBMITTED, ChecklistItem)
from auditcheck.readers import DataReader
from auditcheck.validator import ChecklistValidator
from auditcheck.workflow import AuditSystem, StateError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TPL = os.path.join(ROOT, "templates", "ITSS检查表(能力、质量、应急、交付、技术）.docx")
DOCS = os.path.join(ROOT, "examples", "docs")


class TestWorkflow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.s = AuditSystem(storage_dir=os.path.join(self.tmp.name, "projects"),
                             output_dir=os.path.join(self.tmp.name, "output"))
        self.a = self.s.login(DEMO_EMAIL, DEMO_PASSWORD)["token"]
        self.payloads = [{"name": fn, "text": DataReader.read_text(os.path.join(DOCS, fn))}
                        for fn in sorted(os.listdir(DOCS)) if fn.endswith(".md")]

    def tearDown(self):
        self.tmp.cleanup()

    def _full_run(self):
        p = self.s.create_project(self.a, "测试项目")
        self.s.step1_upload(self.a, p.id, "标准文本", TPL)
        blank = self.s.step1_generate_blank(self.a, p.id)
        self.s.step1_confirm(self.a, p.id, [])
        self.s.step2_add_evidence(self.a, p.id, self.payloads)
        self.s.step2_submit(self.a, p.id)
        return p, blank

    def test_permission_denied(self):
        # 无 token / 会话失效仍被权限守卫拦截
        with self.assertRaises(PermissionError):
            self.s.create_project("invalid-token", "非法")
        from auditcheck.accounts import AccountError
        with self.assertRaises(AccountError):
            self.s.login(DEMO_EMAIL, "wrong-password")

    def test_state_machine_guard(self):
        p = self.s.create_project(self.a, "测试项目")
        with self.assertRaises(StateError):
            self.s.step2_submit(self.a, p.id)      # 未确认先提交
        self.s.step1_upload(self.a, p.id, "标准", TPL)
        self.s.step1_generate_blank(self.a, p.id)
        self.assertEqual(self.s.get_project(p.id).state, STATE_BLANK)
        self.s.step1_confirm(self.a, p.id, [])
        self.assertEqual(self.s.get_project(p.id).state, STATE_CONFIRMED)
        self.s.step2_add_evidence(self.a, p.id, self.payloads)
        self.s.step2_submit(self.a, p.id)
        self.assertEqual(self.s.get_project(p.id).state, STATE_SUBMITTED)
        self.s.step3_generate(self.a, p.id)
        self.assertEqual(self.s.get_project(p.id).state, STATE_COMPLETED)

    def test_step1_blank_generation(self):
        p, blank = self._full_run()
        self.assertEqual(blank["total"], 20)
        self.assertIn("空白检查表", p.blank_html)
        self.assertIn("confirmBlank", p.blank_html)

    def test_step1_adjustments(self):
        p = self.s.create_project(self.a, "调整测试")
        self.s.step1_upload(self.a, p.id, "标准", TPL)
        self.s.step1_generate_blank(self.a, p.id)
        adj = [{"code": "7.1.1", "enabled": False, "requirement": "（审核员修改）"}]
        p2 = self.s.step1_confirm(self.a, p.id, adj)
        self.assertEqual(len(p2.template.enabled_clauses), 19)
        self.assertIn("审核员修改", p2.template.clause_dict["7.1.1"].requirement)

    def test_step3_generate_and_exports(self):
        p, _ = self._full_run()
        r = self.s.step3_generate(self.a, p.id)
        self.assertEqual(r["stats"]["total"], 20)
        self.assertTrue(r["validation"]["passed"])
        self.assertEqual(len(r["project"].results), 20)
        for f in (r["exports"]["docx"]["path"], r["exports"]["json"],
                  r["exports"]["html"], r["exports"]["report"]):
            self.assertTrue(os.path.exists(f) and os.path.getsize(f) > 0, f)
        self.assertEqual(r["exports"]["docx"]["count"], 20)

    def test_exported_docx_readable(self):
        p, _ = self._full_run()
        r = self.s.step3_generate(self.a, p.id)
        path = r["exports"]["docx"]["path"]
        # 复用技能解析器检查导出文件仍是合法 docx 且结构完整
        from auditcheck.readers import DocxTemplateParser
        t = DocxTemplateParser(path).parse()
        self.assertEqual(len(t.clauses), 20)
        self.assertIn("评估情况说明", t.tables[0].header)

    def test_validator_detects_errors(self):
        p, _ = self._full_run()
        self.s.step3_generate(self.a, p.id)
        broken = [ChecklistItem(c.code, "", "", [], "不符合") for c in p.template.enabled_clauses[:3]]
        v = ChecklistValidator(p.template, broken).validate()
        self.assertFalse(v["passed"])
        self.assertGreater(len(v["hard"]), 5)

    def test_persistence_roundtrip(self):
        p, _ = self._full_run()
        self.s.projects.clear()
        p2 = self.s.get_project(p.id)
        self.assertEqual(len(p2.evidence), 11)
        self.assertEqual(p2.state, STATE_SUBMITTED)
        self.assertIn(p.id, self.s.list_projects())

    def test_evidence_decode_base64_txt(self):
        import base64
        name, text = AuditSystem._decode({"name": "a.txt", "base64": base64.b64encode("中文内容".encode()).decode()})
        self.assertEqual(name, "a.txt")
        self.assertEqual(text, "中文内容")


if __name__ == "__main__":
    unittest.main(verbosity=2)
