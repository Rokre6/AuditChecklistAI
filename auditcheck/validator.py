# -*- coding: utf-8 -*-
"""填写结果校验：把 itss-checklist-filler 的 verify_checklist.py 规则内建为系统能力。

硬性错误（阻断导出判定）：空说明、空段落、子项数不符、文件列缺制度/记录、
访谈对象为空、评估发现不为「满足要求」、逐条编号体段首不符、书名号不成对。
提示项（不阻断）：个别段无数字、指标缺标尺、同一动词起句。
"""

import re

NUMBERED_RE = re.compile(r"^\d+\.\s*查阅")
CITATION_SYS_RE = re.compile(r"《[^》]*[A-Za-z0-9][^》]*\d{3,4}[^》]*》")
CITATION_REC_RE = re.compile(r"《[^》]+》")
SCALE_RE = re.compile(r"(≥\s*\d+|考核要求|达到.{0,8}要求|要求≥)")


class ChecklistValidator:
    def __init__(self, template, results):
        self.template = template
        self.results = {r.clause_code: r for r in results}

    def validate(self):
        hard, warn = [], []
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
            cites = CITATION_REC_RE.findall(r.files_text)
            if not cites:
                hard.append(f"{tag} 检查的文件或记录为空")
            if not CITATION_SYS_RE.search(r.files_text):
                hard.append(f"{tag} 文件列缺少带编号的制度文件")
            if len(cites) < 2:
                hard.append(f"{tag} 文件列须同时列出制度文件与记录文件")
            if r.files_text.count("《") != r.files_text.count("》"):
                hard.append(f"{tag} 书名号不成对")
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
        return {
            "passed": not hard, "hard": hard, "warn": warn,
            "stats": {"clauses": len(clauses), "results": len(self.results),
                      "hard": len(hard), "warn": len(warn)},
        }
