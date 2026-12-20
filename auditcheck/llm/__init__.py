# -*- coding: utf-8 -*-
"""LLM 提供方包：可插拔策略（离线规则引擎 / OpenAI 兼容接口）。"""

from .base import BaseLLMProvider, normalize_result
from .openai_compatible import OpenAICompatibleProvider, resolve_provider
from .rule_based import EvidenceRetriever, RuleBasedProvider

__all__ = ["BaseLLMProvider", "normalize_result", "OpenAICompatibleProvider",
           "RuleBasedProvider", "EvidenceRetriever", "resolve_provider"]
