# -*- coding: utf-8 -*-
"""LLM 提供方包：可插拔策略（可选模型目录 / OpenAI 兼容接口 / 离线规则引擎）。"""

from .base import BaseLLMProvider, normalize_result
from .catalog import (BAILIAN_MODELS, OFFLINE_MODEL, is_known_model, model_catalog,
                      resolve_provider)
from .openai_compatible import OpenAICompatibleProvider
from .rule_based import EvidenceRetriever, RuleBasedProvider

__all__ = ["BaseLLMProvider", "normalize_result", "OpenAICompatibleProvider",
           "RuleBasedProvider", "EvidenceRetriever", "resolve_provider",
           "model_catalog", "is_known_model", "OFFLINE_MODEL", "BAILIAN_MODELS"]
