# -*- coding: utf-8 -*-
"""LLM 提供方抽象：把「生成条款填写内容」封装成可替换的策略（多态）。"""

from abc import ABC, abstractmethod


class BaseLLMProvider(ABC):
    """所有 LLM 适配器必须实现 generate()，返回统一结构的 dict。"""

    name = "base"

    @property
    def available(self):
        return True

    @abstractmethod
    def generate(self, clause, evidence, standard_text="", context=None):
        """返回 {files_text, interview, descriptions, finding, evidence_refs}。"""
        raise NotImplementedError


RESULT_KEYS = ("files_text", "interview", "descriptions", "finding", "evidence_refs")


def normalize_result(raw, provider_name):
    """统一后处理：补齐字段、清理空段落、限定评估发现，保证导出格式稳定。"""
    out = {k: raw.get(k, "" if k != "evidence_refs" else []) for k in RESULT_KEYS}
    out["descriptions"] = [str(p).strip() for p in out["descriptions"] if str(p).strip()]
    out["finding"] = out["finding"] or "满足要求"
    out["provider"] = provider_name
    return out
