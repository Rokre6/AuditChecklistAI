# -*- coding: utf-8 -*-
"""核心功能单元测试：证据检索、离线规则引擎、可插拔提供方与降级。"""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from auditcheck.analyzer import ClauseAnalyzer
from auditcheck.llm import (BAILIAN_MODELS, OFFLINE_MODEL, BaseLLMProvider,
                           EvidenceRetriever, OpenAICompatibleProvider, RuleBasedProvider,
                           is_known_model, model_catalog, resolve_provider)
from auditcheck.llm.rule_based import split_sentences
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


class TestMaterialDrivenGeneration(unittest.TestCase):
    """回归：评估说明必须来自第二步体系文件夹材料原文，而不是复述条款要求。"""

    def setUp(self):
        import re
        self.re = re
        self.docs = load()
        self.tpl = DocxTemplateParser(TPL).parse()
        self.p = RuleBasedProvider()
        self.sentences = [s for d in self.docs for s in split_sentences(d.text)]
        self.allowed = {d.citation for d in self.docs}

    def _coverage(self, desc):
        g = self.re.sub(r"^\d+\.\s*查阅《[^》]*》，?", "", desc)
        tri = {g[i:i + 3] for i in range(len(g) - 2)}
        if not tri:
            return 0.0
        return max(len(tri & {s[i:i + 3] for i in range(len(s) - 2)}) / len(tri)
                   for s in self.sentences)

    def test_descriptions_grounded_in_material_text(self):
        for c in self.tpl.clauses[:6]:
            r = self.p.generate(c, self.docs)
            for d in r["descriptions"]:
                # 首段允许拼接同文档的指标句，故阈值略低于单句完全重合的 1.0
                self.assertGreaterEqual(self._coverage(d), 0.40,
                                        f"{c.code} 段落与材料原文脱节：{d}")

    def test_no_repeated_paragraphs(self):
        for c in self.tpl.clauses[:6]:
            r = self.p.generate(c, self.docs)
            self.assertEqual(len(r["descriptions"]), len(set(r["descriptions"])))

    def test_citations_within_material_folder(self):
        for c in self.tpl.clauses[:6]:
            r = self.p.generate(c, self.docs)
            text = r["files_text"] + "".join(r["descriptions"])
            for cite in self.re.findall(r"《[^》]+》", text):
                self.assertIn(cite, self.allowed)

    def test_analyzer_scopes_evidence(self):
        an = ClauseAnalyzer()
        item, _ = an.analyze_clause(self.tpl.clause_dict["7.8.2"], self.docs)
        for cite in self.re.findall(r"《[^》]+》", item.files_text + "".join(item.descriptions)):
            self.assertIn(cite, self.allowed)
        self.assertTrue(set(item.evidence_refs).issubset({d.name for d in self.docs}))


class TestModelCatalog(unittest.TestCase):
    def test_required_models_present(self):
        """目录中的远端模型名必须与百炼端点推荐名完全一致（v1.5.2）。"""
        cat = model_catalog()
        ids = [m["id"] for m in cat["models"]]
        remote = [m["id"] for m in cat["models"] if not m["offline"]]
        self.assertEqual(tuple(remote), BAILIAN_MODELS)
        self.assertEqual(remote, cat["recommended"])
        for mid in BAILIAN_MODELS:
            self.assertIn(mid, ids)
            self.assertTrue(is_known_model(mid))
        self.assertIn(OFFLINE_MODEL, ids)

    def test_course_ids_not_in_catalog(self):
        """与百炼真实名不符的课程指定 ID 已从目录移除，选中会被白名单拒绝。"""
        ids = [m["id"] for m in model_catalog()["models"]]
        for old in ("Qwen-3.8-flash", "hy4-flash", "GLM-5.3-flash", "gpt-4o-mini"):
            self.assertNotIn(old, ids)
            self.assertFalse(is_known_model(old))
            with self.assertRaises(ValueError):
                resolve_provider(old)

    def test_recommended_flags_only_for_bailian_models(self):
        for m in model_catalog()["models"]:
            self.assertEqual(m["recommended"],
                             not m["offline"] and m["id"] in BAILIAN_MODELS)

    def test_default_provider_model_is_recommended(self):
        self.assertIn(OpenAICompatibleProvider(api_key="sk-test").model, BAILIAN_MODELS)

    def test_resolve_provider_selected_model(self):
        p = resolve_provider("deepseek-v4.1-flash")
        self.assertIsInstance(p, OpenAICompatibleProvider)
        self.assertEqual(p.model, "deepseek-v4.1-flash")
        self.assertIn("deepseek-v4.1-flash", p.name)
        self.assertIsInstance(resolve_provider(), RuleBasedProvider)

    def test_unknown_model_rejected(self):
        self.assertFalse(is_known_model("../../evil"))
        with self.assertRaises(ValueError):
            resolve_provider("../../evil")


class TestBailianEndpoint(unittest.TestCase):
    """默认端点为阿里云百炼 OpenAI 兼容模式，兼容 DASHSCOPE_API_KEY。"""

    def test_default_endpoint_is_bailian(self):
        from auditcheck.llm.openai_compatible import DEFAULT_API_URL, resolved_api_url
        with patch.dict(os.environ, {"AUDIT_LLM_API_URL": "", "AUDIT_LLM_API_KEY": ""}):
            self.assertEqual(resolved_api_url(), DEFAULT_API_URL)
            self.assertIn("dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
                          resolved_api_url())
            cat = model_catalog()
            self.assertEqual(cat["endpoint"], "bailian")
            self.assertFalse(cat["endpoint_configured"])   # 仅差密钥
            self.assertIn("qwen3.8-flash", cat["recommended"])
            self.assertIn("deepseek-v4.1-flash", cat["recommended"])
            self.assertIn("glm-5.3", cat["recommended"])

    def test_dashscope_key_alias(self):
        from auditcheck.llm.openai_compatible import resolved_api_key
        with patch.dict(os.environ, {"AUDIT_LLM_API_KEY": "", "DASHSCOPE_API_KEY": "sk-test"}):
            self.assertEqual(resolved_api_key(), "sk-test")
            self.assertTrue(OpenAICompatibleProvider().available)
            self.assertTrue(model_catalog()["endpoint_configured"])
            self.assertEqual(model_catalog()["api_url"],
                             "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions")

    def test_bailian_real_models_in_catalog(self):
        ids = [m["id"] for m in model_catalog()["models"]]
        for mid in ("qwen3.8-flash", "glm-5.3", "deepseek-v4.1-flash"):
            self.assertIn(mid, ids)
            self.assertTrue(is_known_model(mid))
            self.assertIsInstance(resolve_provider(mid), OpenAICompatibleProvider)

    @staticmethod
    def _capture_payload(provider):
        import json
        resp = MagicMock()
        resp.__enter__.return_value.read.return_value = \
            b'{"choices":[{"message":{"content":"{}"}}]}'
        with patch("urllib.request.urlopen", return_value=resp) as mock:
            provider._chat([{"role": "user", "content": "输出 JSON"}])
            return json.loads(mock.call_args[0][0].data)

    def test_bailian_payload_disables_thinking(self):
        p = OpenAICompatibleProvider(api_key="sk-test")
        payload = self._capture_payload(p)
        self.assertEqual(payload["response_format"], {"type": "json_object"})
        self.assertFalse(payload["enable_thinking"])
        self.assertEqual(payload["temperature"], 0.2)

    def test_custom_endpoint_has_no_bailian_only_field(self):
        p = OpenAICompatibleProvider(api_url="https://example.com/v1/chat/completions",
                                     api_key="sk-test")
        self.assertNotIn("enable_thinking", self._capture_payload(p))


if __name__ == "__main__":
    unittest.main(verbosity=2)
