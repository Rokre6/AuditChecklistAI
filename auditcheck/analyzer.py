# -*- coding: utf-8 -*-
"""核心功能模块：ClauseAnalyzer 编排「证据检索 -> LLM 生成 -> 结构化结果」。

设计要点：策略模式（BaseLLMProvider）+ 自动降级。远端 LLM 不可用时自动切到
离线规则引擎，并把降级原因写入 trace，保证系统可复现、可审计。
"""

from .llm import BaseLLMProvider, RuleBasedProvider, resolve_provider
from .models import ChecklistItem


class ClauseAnalyzer:
    def __init__(self, provider: BaseLLMProvider = None):
        self.provider = provider or resolve_provider()
        self.fallback = RuleBasedProvider()
        self.stats = {"total": 0, "remote": 0, "offline": 0, "fallback": 0}

    def analyze_clause(self, clause, evidence, standard_text=""):
        raw, used, degradation = None, self.provider.name, ""
        try:
            raw = self.provider.generate(clause, evidence, standard_text)
            used = self.provider.name
        except Exception as exc:                       # 网络/配额/格式异常统一降级
            degradation = f"{type(exc).__name__}: {exc}"[:200]
            raw = self.fallback.generate(clause, evidence, standard_text)
            used = self.fallback.name
        item = ChecklistItem(
            clause_code=clause.code,
            files_text=raw["files_text"], interview=raw["interview"],
            descriptions=list(raw["descriptions"]), finding=raw["finding"],
            evidence_refs=list(raw["evidence_refs"]), provider=used,
        )
        return item, degradation

    def analyze_project(self, project):
        """逐条生成；只处理审核员确认后启用的条款。"""
        self.stats = {"total": 0, "remote": 0, "offline": 0, "fallback": 0}
        results, degradations = [], []
        for clause in project.template.enabled_clauses:
            item, degradation = self.analyze_clause(clause, project.evidence, project.standard_text)
            results.append(item)
            self.stats["total"] += 1
            if item.provider == self.provider.name and self.provider.name != self.fallback.name:
                self.stats["remote"] += 1
            else:
                self.stats["offline"] += 1
            if degradation:
                self.stats["fallback"] += 1
                degradations.append({"clause": clause.code, "reason": degradation})
        project.results = results
        return {"results": results, "stats": self.stats, "degradations": degradations}
