# -*- coding: utf-8 -*-
"""领域模型与权限的单元测试。"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from auditcheck.models import (ROLE_AUDITOR, ROLE_ENTERPRISE, AuditProject,
                              ChecklistTemplate, Clause, EvidenceDoc, User, domain_of)


class TestUser(unittest.TestCase):
    def test_role_validation(self):
        with self.assertRaises(ValueError):
            User("x", "guest")

    def test_permission_matrix(self):
        a = User("a", ROLE_AUDITOR)
        e = User("e", ROLE_ENTERPRISE)
        self.assertTrue(a.can("upload_template"))
        self.assertFalse(a.can("upload_evidence"))
        self.assertTrue(e.can("submit_evidence"))
        self.assertFalse(e.can("confirm_blank"))
        self.assertTrue(a.can("view_result") and e.can("view_result"))


class TestClauseAndEvidence(unittest.TestCase):
    def test_domain_inference(self):
        self.assertEqual(domain_of("7.4.10"), "过程管理")
        self.assertEqual(domain_of("7.8.3"), "应急管理")
        self.assertEqual(domain_of("9.9"), "其他")

    def test_clause_label(self):
        self.assertEqual(Clause("7.1.1", "能力策划", "要求").label, "7.1.1 能力策划")

    def test_citation_rule_system_has_no(self):
        # 文件名已含编号：制度引用不得重复拼接编号
        d = EvidenceDoc("EBJ-ITSS-0501 运维服务能力管理制度", "文本", "制度", "EBJ-ITSS-0501")
        self.assertEqual(d.citation, "《EBJ-ITSS-0501 运维服务能力管理制度》")
        d2 = EvidenceDoc("运维服务能力管理制度", "文本", "制度", "EBJ-ITSS-0501")
        self.assertEqual(d2.citation, "《EBJ-ITSS-0501 运维服务能力管理制度》")

    def test_citation_rule_record_without_no(self):
        d = EvidenceDoc("培训记录", "文本", "记录", "")
        self.assertEqual(d.citation, "《培训记录》")


class TestSerialization(unittest.TestCase):
    def test_template_roundtrip(self):
        t = ChecklistTemplate("T", "p.docx", [Clause("7.1.1", "能力策划", "要求 a) 一")])
        t2 = ChecklistTemplate.from_dict(t.to_dict())
        self.assertEqual(t2.clauses[0].code, "7.1.1")
        self.assertEqual(t2.name, "T")

    def test_project_roundtrip(self):
        p = AuditProject("P1", "演示")
        p.template = ChecklistTemplate("T", "p.docx", [Clause("7.1.1", "能力策划", "要求")])
        p.evidence.append(EvidenceDoc("培训记录", "记录内容"))
        p.log("auditor", "create", "测试")
        p2 = AuditProject.from_dict(p.to_dict())
        self.assertEqual(p2.id, "P1")
        self.assertEqual(p2.template.clauses[0].code, "7.1.1")
        self.assertEqual(len(p2.evidence), 1)
        self.assertEqual(p2.trace[0]["action"], "create")

    def test_result_dict_lookup(self):
        from auditcheck.models import ChecklistItem
        p = AuditProject("P2", "演示")
        p.results = [ChecklistItem("7.1.1"), ChecklistItem("7.1.2")]
        self.assertIn("7.1.2", p.result_dict)


if __name__ == "__main__":
    unittest.main(verbosity=2)
