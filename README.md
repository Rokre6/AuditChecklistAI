# AuditChecklist AI —— 基于大语言模型的管理体系审核检查表辅助生成系统

结合熟悉的 **ITSS 信息技术服务标准评估** 领域开发的完整 AI 应用系统：审核员与企业两类账号，按三步流程把「管理体系标准 + 检查表模板 + 企业体系文件/记录」自动变成逐条款填写完成的检查表，并导出可直接使用的 `.docx`。

**零第三方依赖**（仅 Python 标准库），VSCode / TRAE 可直接开发调试，无密钥也能完整复现全流程。

## 快速开始

```bash
# 1) 一键跑通完整三步实例（无需浏览器，产出全部结果文件）
python run_demo.py            # 单模板
python run_demo.py --all      # 两个模板各跑一遍，验证「适用于任一管理体系审核」

# 2) 启动 Web 应用（浏览器访问 http://127.0.0.1:8765）
python app.py

# 3) 运行单元测试（47 项）
python -m unittest discover -s tests -v
```

实验环境：Windows 10/11、Python 3.11、VSCode / TRAE、Git。可选远端 LLM 通过环境变量 `AUDIT_LLM_API_URL` / `AUDIT_LLM_API_KEY` / `AUDIT_LLM_MODEL` 配置，未配置或调用失败自动降级到离线规则引擎。

## 三步业务流程

| 步骤 | 角色 | 输入 | 系统动作 | 输出 |
| --- | --- | --- | --- | --- |
| ① | 审核员账号 | 管理体系标准、检查表模板 `.docx` | 解析模板生成空白检查表页面，支持逐条手动调整（改要求文字/停用）并确认 | 可交互空白检查表 HTML |
| ② | 企业账号 | 体系文件夹（选择文件夹或填本机路径） | 一次性导入文件夹内全部材料、自动区分制度/记录并提交，无需逐个上传 | 结构化证据集 |
| ③ | 系统（LLM） | 上述全部材料 | 证据检索 → 逐条款生成检查表全部内容 → 校验 → 导出 | 已填写 `.docx`、JSON、HTML 展示页、校验报告 |

## 目录结构

```
AuditChecklistAI/
├── app.py                  # Web 应用入口（http.server）
├── run_demo.py              # 一键运行实例
├── requirements.txt         # 零依赖说明
├── auditcheck/              # 系统源码（面向对象分层）
│   ├── models.py            # dataclass 领域模型、权限矩阵、状态常量
│   ├── auth.py              # 两类账号与会话管理
│   ├── readers.py           # DataReader / DocxTemplateParser（数据输入）
│   ├── blank_generator.py   # 空白检查表生成与手动调整
│   ├── analyzer.py          # 核心编排：证据检索 -> LLM -> 结构化结果
│   ├── llm/                 # 可插拔 LLM 策略
│   │   ├── base.py          #   BaseLLMProvider 抽象
│   │   ├── rule_based.py    #   离线规则引擎（自实现 TF-IDF 检索 + 写作规范）
│   │   └── openai_compatible.py  # OpenAI 兼容适配器（自动降级）
│   ├── exporter.py          # ResultExporter：docx / json / html / 校验报告
│   ├── validator.py         # 填写结果质量校验
│   ├── workflow.py          # AuditSystem 三步状态机 + 持久化
│   ├── web.py / web_pages.py# Web 路由与前端页面
├── templates/               # 两份真实 ITSS 检查表模板（示例输入）
├── examples/               # 示例标准与 11 份体系文件/记录
├── tests/                   # 47 项 unittest 用例
├── docs/                    # 完整开发与使用文档（评分重点）
│   ├── 01_需求分析.md
│   ├── 02_总体设计.md
│   ├── 03_详细设计.md
│   ├── 04_测试分析报告.md
│   ├── 05_用户手册.md
│   └── 06_运行实例与反馈更新计划.md
└── output/                  # 运行产物（.gitignore 忽略，可一键复现）
```

## 文档索引（50 分重点）

| 文档 | 内容 |
| --- | --- |
| [01 需求分析](docs/01_需求分析.md) | 开发背景、功能性/非功能性需求、角色用例、业务流程图 |
| [02 总体设计](docs/02_总体设计.md) | 分层架构、类图、数据结构选型、状态机、数据流图 |
| [03 详细设计](docs/03_详细设计.md) | 核心算法与伪代码、API 接口表、OpenXML 处理、LLM 提示词与降级 |
| [04 测试分析报告](docs/04_测试分析报告.md) | 47 项用例、覆盖矩阵、结果、外部交叉验证 |
| [05 用户手册](docs/05_用户手册.md) | 环境、启动、两类账号操作步骤、常见问题 |
| [06 运行实例与反馈更新计划](docs/06_运行实例与反馈更新计划.md) | 具体运行实例、用户反馈、系统更新计划 |

## 设计要点（可复现性）

1. **不依赖密钥或网络**：内置离线规则引擎为默认 LLM 提供方，远端接口异常自动降级并写入 `trace`，评分环境可完整复现。
2. **不依赖 python-docx**：用 `zipfile + ElementTree` 直接读写 OpenXML，模板格式 100% 保留。
3. **不依赖前端构建**：Web 界面为内嵌 HTML/JS，标准库 `http.server` 直接托管。
4. **结合 itss-checklist-filler 工作流**：制度带编号/记录不带编号、Col2 双标签保护、逐条编号体、一段一事、数据带标尺、评估发现统一「满足要求」，全部固化为可测试代码。

## 远程仓库

**可访问 URL**：https://github.com/Rokre6/AuditChecklistAI

本仓库采用 `main` 分支，按功能模块分阶段语义化提交（初始化 → 模型与解析 → 空白检查表 → LLM 核心算法 → 导出/校验/流程 → Web 与实例 → 单元测试 → 模板与示例数据 → 完整文档 → Web 安全与边界修复），可用 `git log --oneline` 查看设计演进。后续改动执行 `git add -A && git commit -m "..." && git push` 即可。
