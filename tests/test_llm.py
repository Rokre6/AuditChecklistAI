# -*- coding: utf-8 -*-
"""核心功能单元测试：证据检索、离线规则引擎、可插拔提供方与降级。"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from auditcheck.analyzer import ClauseAnalyzer
from auditcheck.llm import (BaseLLMProvider, EvidenceRetriever, OpenAICompatibleProvider,
                           RuleBasedProvider, resolve_provider)
from auditcheck.models import Clause, EvidenceDoc
from auditcheck.readers import DataReader, DocxTemplateParser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TPL = os.path.join(ROOT, "templates", "ITSS检查表(能力、质量、应急、交付、技术）.docx")
DOCS = os.path.join(ROOT, "examples", "docs")


def load():
    return DataReader.read_folder(DOCS)


class TestRetriever(unittest.TestCase):
    def setUp(self):
        self.docs = load()
        self.tpl = DocxTemplateParser(TPL).parse()

    def test_retrieve_relevance(self):
        r = EvidenceRetriever(self.docs)
        clause = self.tpl.clause_dict["7.8.2"]
        hits = r.retrieve(clause, 3)
        self.assertTrue(hits)
        self.assertGreater(hits[0][1], 0)
        self.assertIn("应急", hits[0][0].name)

    def test_topk_limit(self):
        r = EvidenceRetriever(self.docs)
        self.assertLessEqual(len(r.retrieve(self.tpl.clauses[0], 2)), 2)


class TestRuleBasedProvider(unittest.TestCase):
    def setUp(self):
        self.docs = load()
        self.tpl = DocxTemplateParser(TPL).parse()
        self.p = RuleBasedProvider()

    def test_generate_structure(self):
        c = self.tpl.clause_dict["7.1.1"]
        r = self.p.generate(c, self.docs)
        self.assertEqual(len(r["descriptions"]), max(len(c.sub_items), 1))
        self.assertTrue(all(d.startswith(f"{i}. 查阅") for i, d in enumerate(r["descriptions"], 1)))
        self.assertEqual(r["finding"], "满足要求")
        self.assertTrue(r["evidence_refs"])

    def test_citation_rules(self):
        import re
        r = self.p.generate(self.tpl.clause_dict["7.1.1"], self.docs)
        cites = re.findall(r"《[^》]+》", r["files_text"])
        self.assertTrue(any(re.search(r"ITSS-?\d{3,4}", c) for c in cites))      # 制度带编号
        self.assertTrue(any(not re.search(r"ITSS-?\d{3,4}", c) for c in cites))  # 记录不带编号
        self.assertEqual(r["files_text"].count("《"), r["files_text"].count("》"))

    def test_metric_from_evidence_only(self):
        r = self.p.generate(self.tpl.clause_dict["7.2.2"], self.docs)
        text = " ".join(r["descriptions"])
        self.assertIn("考核要求", text)                     # 指标句摘自证据原文
        self.assertNotIn("非常完善", text)

    def test_interview_nonempty(self):
        r = self.p.generate(self.tpl.clauses[-1], self.docs)
        self.assertTrue(r["interview"].strip())

    def test_provider_is_subclass(self):
        self.assertIsInstance(self.p, BaseLLMProvider)


class TestAnalyzerFallback(unittest.TestCase):
    def test_default_provider_offline(self):
        self.assertIsInstance(resolve_provider(), RuleBasedProvider)

    def test_fallback_on_remote_error(self):
        class Broken(BaseLLMProvider):
            name = "broken"

            def generate(self, *a, **kw):
                raise RuntimeError("模拟网络故障")

        an = ClauseAnalyzer(Broken())
        c = Clause("7.1.1", "能力策划", "要求 a) 一")
        item, reason = an.analyze_clause(c, load())
        self.assertEqual(item.provider, RuleBasedProvider().name)
        self.assertIn("模拟网络故障", reason)
        self.assertEqual(item.finding, "满足要求")

    def test_openai_provider_unavailable_without_env(self):
        p = OpenAICompatibleProvider(api_url="", api_key="")
        self.assertFalse(p.available)
        with self.assertRaises(RuntimeError):
            p.generate(Clause("7.1.1", "x", "y"), load())


if __name__ == "__main__":
    unittest.main(verbosity=2)
