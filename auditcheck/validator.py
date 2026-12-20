# -*- coding: utf-8 -*-
"""填写结果校验：把 itss-checklist-filler 的 verify_checklist.py 规则内建为系统能力。

硬性错误（阻断导出判定）：空说明、空段落、子项数不符、文件列缺制度/记录、
访谈对象为空、评估发现不为「满足要求」、逐条编号体段首不符、书名号不成对，
以及【材料绑定】引用了第二步体系文件夹之外的文件/记录。
提示项（不阻断）：个别段无数字、指标缺标尺、同一动词起句、
评估说明与材料原文重合度偏低（说明仍在复述条款要求而非依据材料）。
"""

import re

from .llm.rule_based import split_sentences

NUMBERED_RE = re.compile(r"^\d+\.\s*查阅")
CITATION_SYS_RE = re.compile(r"《[^》]*[A-Za-z0-9][^》]*\d{3,4}[^》]*》")
CITATION_REC_RE = re.compile(r"《[^》]+》")
SCALE_RE = re.compile(r"(≥\s*\d+|考核要求|达到.{0,8}要求|要求≥)")
LEAD_RE = re.compile(r"^\d+\.\s*查阅《[^》]*》，?")


def _trigrams(text):
    s = re.sub(r"\s+", "", text or "")
    return {s[i:i + 3] for i in range(len(s) - 2)}


class ChecklistValidator:
    def __init__(self, template, results, evidence=None):
        self.template = template
        self.results = {r.clause_code: r for r in results}
        self.evidence = list(evidence or [])
        self.allowed = {d.citation for d in self.evidence}
        self.names = {d.name for d in self.evidence}
        self.sentences = [s for d in self.evidence for s in split_sentences(d.text)]
        self._sent_grams = [_trigrams(s) for s in self.sentences]

    def _grounding(self, desc):
        """评估说明与第二步材料原文的字符 3-gram 最大覆盖率（0~1）。"""
        g = _trigrams(LEAD_RE.sub("", str(desc)))
        if not g or not self._sent_grams:
            return 0.0
        return max(len(g & sg) / len(g) for sg in self._sent_grams)

    def validate(self):
        hard, warn, grounding = [], [], []
        clauses = self.template.enabled_clauses
        for c in clauses:
            tag = c.code
            r = self.results.get(tag)
            if not r:
                hard.append(f"{tag} 缺少生成结果")
                continue
            if not r.descriptions:
                hard.append(f"{tag} 评估情况说明为空")
                continue
            if any(not str(d).strip() for d in r.descriptions):
                hard.append(f"{tag} 评估情况说明存在空段落")
            expected = max(len(c.sub_items), 1)
            if len(r.descriptions) != expected:
                hard.append(f"{tag} 说明段数 {len(r.descriptions)} 与子项数 {expected} 不一致")
            for i, d in enumerate(r.descriptions, 1):
                if not NUMBERED_RE.match(str(d)):
                    hard.append(f"{tag} 第{i}段未以「N. 查阅」开头")
                is_gap = "材料中未见" in str(d)
                cov = self._grounding(d)
                if not is_gap:
                    grounding.append(cov)   # 明确的材料缺口声明不参与重合度均值
                if self.evidence and not is_gap and cov < 0.30:
                    warn.append(f"{tag} 第{i}段与第二步材料原文重合度偏低（{cov:.0%}），可能仍在复述条款要求")
            cites = CITATION_REC_RE.findall(r.files_text)
            if not cites:
                hard.append(f"{tag} 检查的文件或记录为空")
            if not CITATION_SYS_RE.search(r.files_text):
                hard.append(f"{tag} 文件列缺少带编号的制度文件")
            if len(cites) < 2:
                hard.append(f"{tag} 文件列须同时列出制度文件与记录文件")
            if r.files_text.count("《") != r.files_text.count("》"):
                hard.append(f"{tag} 书名号不成对")
            # 材料绑定：只能引用第二步体系文件夹里实际导入的文件
            if self.evidence:
                for cite in cites + [x for d in r.descriptions for x in CITATION_REC_RE.findall(str(d))]:
                    if cite not in self.allowed:
                        hard.append(f"{tag} 引用了体系文件夹之外的文件 {cite}")
                        break
                bad_refs = [n for n in r.evidence_refs if n not in self.names]
                if bad_refs:
                    hard.append(f"{tag} 证据溯源含非本次材料：{bad_refs[:2]}")
            if not r.interview.strip():
                hard.append(f"{tag} 访谈对象为空")
            if r.finding != "满足要求":
                hard.append(f"{tag} 评估发现不是「满足要求」")
            if not any(re.search(r"\d", str(d)) for d in r.descriptions):
                warn.append(f"{tag} 评估说明整格无数字")
            elif not any(SCALE_RE.search(str(d)) for d in r.descriptions):
                warn.append(f"{tag} 指标值缺标尺（应写「（考核要求≥90%）」）")
            if not r.evidence_refs:
                warn.append(f"{tag} 无证据溯源信息")
        avg = sum(grounding) / len(grounding) if grounding else 0.0
        return {
            "passed": not hard, "hard": hard, "warn": warn,
            "stats": {"clauses": len(clauses), "results": len(self.results),
                      "hard": len(hard), "warn": len(warn),
                      "materials": len(self.evidence),
                      "material_grounding": round(avg, 3)},
        }
