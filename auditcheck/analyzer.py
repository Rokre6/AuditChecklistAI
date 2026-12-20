# -*- coding: utf-8 -*-
"""核心功能模块：ClauseAnalyzer 编排「材料检索 -> LLM 生成 -> 引用约束 -> 结构化结果」。

设计要点：策略模式（BaseLLMProvider）+ 自动降级 + 材料绑定：
  * 检索前置：每条条款先从「第二步体系文件夹导入的 evidence」中检索 top-k 材料，
    离线引擎与远端模型拿到的是同一批 scoped 材料，保证两条生成路径口径一致；
  * 引用白名单：生成结果里出现的《文件名》必须属于本批材料，杜绝凭空编造文件；
  * 远端 LLM 不可用时自动切到离线规则引擎，并把降级原因写入 trace，保证可复现、可审计。
"""

import re

from .llm import BaseLLMProvider, RuleBasedProvider, resolve_provider
from .llm.rule_based import EvidenceRetriever
from .models import ChecklistItem

CITATION_RE = re.compile(r"《[^》]+》")


class ClauseAnalyzer:
    def __init__(self, provider: BaseLLMProvider = None):
        self.provider = provider or resolve_provider()
        self.fallback = RuleBasedProvider()
        self.stats = {"total": 0, "remote": 0, "offline": 0, "fallback": 0}

    @staticmethod
    def _constrain(raw, scoped, allowed):
        """引用白名单：结果中只能引用第二步导入、且本条款命中的材料。"""
        if not raw.get("files_text"):
            systems = [d.citation for d in scoped if d.kind == "制度"][:1]
            records = [d.citation for d in scoped if d.kind == "记录"][:1]
            raw["files_text"] = "".join(systems + records) or (scoped[0].citation if scoped else "")
        keep = [c for c in CITATION_RE.findall(raw["files_text"]) if c in allowed]
        if keep:
            raw["files_text"] = "".join(keep)
        elif allowed:
            systems = [d.citation for d in scoped if d.kind == "制度"][:1]
            records = [d.citation for d in scoped if d.kind == "记录"][:1]
            raw["files_text"] = "".join(systems + records) or "".join(sorted(allowed)[:2])
        replace = sorted(allowed)[0] if allowed else ""
        if replace:
            raw["descriptions"] = [
                CITATION_RE.sub(lambda m: m.group(0) if m.group(0) in allowed else replace,
                                str(d)) if CITATION_RE.search(str(d)) else str(d)
                for d in raw["descriptions"]
            ]
        names = {d.name for d in scoped}
        raw["evidence_refs"] = [n for n in raw.get("evidence_refs", []) if n in names]
        return raw

    def analyze_clause(self, clause, evidence, standard_text=""):
        docs = list(evidence)
        retriever = EvidenceRetriever(docs)
        hits = retriever.retrieve(clause, topk=6)
        scoped = [d for d, _ in hits] or docs[:6]
        # 检索候选可能只剩单一类别；补齐制度/记录两类，
        # 保证 Col2 双标签硬性要求不因检索收窄而失效
        for kind in ("制度", "记录"):
            if not any(d.kind == kind for d in scoped):
                extra = next((d for d in docs if d.kind == kind and d not in scoped), None)
                if extra:
                    scoped.append(extra)
        allowed = {d.citation for d in scoped}
        context = {"retriever": retriever, "materials": scoped}
        raw, used, degradation = None, self.provider.name, ""
        try:
            raw = self.provider.generate(clause, scoped, standard_text, context=context)
            used = self.provider.name
        except Exception as exc:                       # 网络/配额/格式异常统一降级
            degradation = f"{type(exc).__name__}: {exc}"[:200]
            raw = self.fallback.generate(clause, scoped, standard_text, context=context)
            used = self.fallback.name
        raw = self._constrain(raw, scoped, allowed)
        item = ChecklistItem(
            clause_code=clause.code,
            files_text=raw["files_text"], interview=raw["interview"],
            descriptions=list(raw["descriptions"]), finding=raw["finding"],
            evidence_refs=list(raw["evidence_refs"]), provider=used,
        )
        return item, degradation

    def analyze_project(self, project):
        """逐条生成；只处理审核员确认后启用的条款，材料全部来自 project.evidence。"""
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
