# -*- coding: utf-8 -*-
"""模型目录与提供方解析：让「第三步」可选择具体大语言模型。

设计要点：
  * 模型目录与调用代码解耦，新增模型只需改 DEFAULT_MODELS 或环境变量
    AUDIT_LLM_EXTRA_MODELS（逗号分隔），无需改动任何业务模块；
  * 所有远端模型统一走 OpenAI 兼容 /chat/completions 接口，差异只在 model 字段；
  * 默认端点为阿里云百炼，目录中的远端模型名与百炼推荐名 BAILIAN_MODELS
    完全一致，保证「界面里能选的」就是「端点真实能调的」，不出现选中必降级项；
  * 未配置密钥时仍可「选择」远端模型，由 ClauseAnalyzer 捕获异常后降级到
    离线规则引擎并写入 degradation 原因，保证无密钥环境也能完整复现系统全流程。
"""

import os

from .openai_compatible import (OpenAICompatibleProvider, resolved_api_key,
                                resolved_api_url)
from .rule_based import RuleBasedProvider

OFFLINE_MODEL = "rule-based-offline"

# 百炼端点（OpenAI 兼容模式）推荐的真实模型名；目录 ID 以此为准
BAILIAN_MODELS = ("deepseek-v4.1-flash", "qwen3.8-flash", "glm-5.3")

# id 即传给 OpenAI 兼容接口的 model 值；offline=True 表示本地可复现引擎
DEFAULT_MODELS = [
    {"id": "deepseek-v4.1-flash", "name": "DeepSeek V4.1 Flash（百炼推荐）",
     "vendor": "阿里云百炼 / DeepSeek", "offline": False},
    {"id": "qwen3.8-flash", "name": "Qwen 3.8 Flash（百炼推荐）",
     "vendor": "阿里云百炼 / 通义千问", "offline": False},
    {"id": "glm-5.3", "name": "GLM 5.3（百炼推荐）",
     "vendor": "阿里云百炼 / 智谱 GLM", "offline": False},
    {"id": OFFLINE_MODEL, "name": "离线规则引擎（无需密钥，结果可复现）",
     "vendor": "本地", "offline": True},
]


def _extra_models():
    raw = os.getenv("AUDIT_LLM_EXTRA_MODELS", "")
    return [x.strip() for x in raw.split(",") if x.strip()]


def model_catalog():
    """返回模型目录及可用状态，供 /api/models 与前端下拉使用。"""
    items = [dict(m) for m in DEFAULT_MODELS]
    known = {m["id"] for m in items}
    for mid in _extra_models():
        if mid not in known:
            items.append({"id": mid, "name": mid, "vendor": "自定义", "offline": False})
            known.add(mid)
    url = resolved_api_url()
    configured = bool(resolved_api_key())
    bailian = "dashscope" in url
    for m in items:
        m["configured"] = True if m["offline"] else configured
        # 前端据此给推荐项加「★」标记；自定义/其它端点追加的模型不算推荐
        m["recommended"] = bailian and not m["offline"] and m["id"] in BAILIAN_MODELS
    return {"models": items, "default": OFFLINE_MODEL,
            "endpoint_configured": configured, "api_url": url,
            "endpoint": "bailian" if bailian else "custom",
            "recommended": list(BAILIAN_MODELS) if bailian else []}


def is_known_model(model):
    return model == OFFLINE_MODEL or any(m["id"] == model for m in model_catalog()["models"])


def resolve_provider(model=None):
    """按模型 ID 选择提供方；未知模型抛错由 Web 层转成 400（白名单防注入）。"""
    if not model or model == OFFLINE_MODEL:
        return RuleBasedProvider()
    if not is_known_model(model):
        raise ValueError(f"未知模型：{model}（可用 /api/models 查询）")
    return OpenAICompatibleProvider(model=model)
