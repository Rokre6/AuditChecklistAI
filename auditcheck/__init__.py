# -*- coding: utf-8 -*-
"""AuditChecklist AI —— 基于大语言模型的管理体系审核检查表辅助生成系统。

模块分层（面向对象、高内聚低耦合）：
  models / auth         领域模型与账号权限
  readers / blank_generator  数据输入与第一步空白检查表
  llm / analyzer         核心功能：可插拔 LLM 与逐条分析
  exporter / validator  结果展示与质量校验
  workflow / web / app   三步流程编排与 Web 应用
"""

__version__ = "1.0.0"
