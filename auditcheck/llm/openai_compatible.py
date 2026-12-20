# -*- coding: utf-8 -*-
"""可选 LLM 适配器：OpenAI 兼容 /chat/completions 接口（urllib 标准库实现）。

环境变量：
  AUDIT_LLM_API_URL           例如 https://api.openai.com/v1/chat/completions
  AUDIT_LLM_API_KEY           密钥
  AUDIT_LLM_MODEL             默认模型名（第三步界面选择后以选择值为准）
  AUDIT_LLM_EXTRA_MODELS      逗号分隔的附加模型 ID，扩展 /api/models 目录

未配置密钥时 available=False，分析器自动降级到 RuleBasedProvider，
因此「无密钥、无网络」也能完整复现系统全流程。
"""

import json
import os
import urllib.error
import urllib.request

from .base import BaseLLMProvider, normalize_result

SYSTEM_PROMPT = """你是资深管理体系审核员，依据企业第二步提交的体系文件与记录填写检查表。
输出严格 JSON（不要 markdown 代码块），字段：
files_text, interview, descriptions(数组), finding, evidence_refs(数组)。
写作规范（来自 ITSS 检查表填写工作流）：
1. 制度文件引用带编号《编号 制度名》，记录文件引用不带编号《记录名》；
2. descriptions 采用逐条编号体，每段以「N. 查阅」开头，一段一事，段数与该条款 a)b)c) 子项数一致；
3. 指标数据后必须带标尺（如「（考核要求≥95%）」），数据只能来自给定证据，不得编造；
4. 用留有余地的审核语（较为齐备、较完整、满足标准要求），不用「非常完善」；
5. finding 固定为「满足要求」；
6. 【材料约束·最重要】descriptions 每段必须摘引或改写给定【企业体系文件与记录】中与该子项对应的具体事实句，
   不得只复述条款要求，不得写「未见指标未达成情况」「相关记录较为齐备」等无材料来源的套话；
   files_text、evidence_refs 只能出现本次给定材料中的文件名；人名、日期、指标值须逐字取自材料原文。"""

USER_PROMPT = """【审核条款】{code} {title}
【条款要求（仅用于理解审核点，不要照抄进说明）】{requirement}
【子项】{sub_items}
【管理体系标准（节选）】{standard}
【企业体系文件与记录（第二步体系文件夹导入，唯一允许引用的材料）】
{evidence}
请仅依据上述材料原文，按规范生成该条款的检查表填写内容 JSON。"""


class OpenAICompatibleProvider(BaseLLMProvider):
    def __init__(self, api_url=None, api_key=None, model=None, timeout=20):
        self.api_url = api_url or os.getenv("AUDIT_LLM_API_URL", "")
        self.api_key = api_key or os.getenv("AUDIT_LLM_API_KEY", "")
        self.model = model or os.getenv("AUDIT_LLM_MODEL", "gpt-4o-mini")
        self.timeout = timeout

    @property
    def name(self):
        """把实际调用的模型名写进结果，便于溯源「这一条是哪个模型生成的」。"""
        return f"openai-compatible:{self.model}"

    @property
    def available(self):
        return bool(self.api_url and self.api_key)

    def _chat(self, messages):
        payload = json.dumps({"model": self.model, "messages": messages,
                             "temperature": 0.2, "response_format": {"type": "json_object"}}).encode("utf-8")
        req = urllib.request.Request(
            self.api_url, data=payload,
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self.api_key}"},
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        return body["choices"][0]["message"]["content"]

    def generate(self, clause, evidence, standard_text="", context=None):
        if not self.available:
            raise RuntimeError("未配置 AUDIT_LLM_API_URL / AUDIT_LLM_API_KEY")
        ev_text = "\n".join(
            f"--- {d.citation} ---\n{d.text[:2000]}" for d in evidence
        )
        user = USER_PROMPT.format(
            code=clause.code, title=clause.title, requirement=clause.requirement,
            sub_items="；".join(clause.sub_items), standard=(standard_text or "")[:1500],
            evidence=ev_text[:12000],
        )
        content = self._chat([
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user},
        ])
        raw = json.loads(content)
        if not isinstance(raw.get("descriptions"), list):
            raise ValueError("LLM 返回缺少 descriptions 数组")
        return normalize_result(raw, self.name)
