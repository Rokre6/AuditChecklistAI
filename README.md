# AuditChecklist AI —— 基于大语言模型的管理体系审核检查表辅助生成系统

结合熟悉的 **ITSS 信息技术服务标准评估** 领域开发的完整 AI 应用系统：**单一审核员账号**（邮箱注册、密码、验证码、找回账号），按三步流程把「管理体系标准 + 检查表模板 + 体系文件夹材料」自动变成逐条款填写完成的检查表，并导出可直接使用的 `.docx`。

**零第三方依赖**（仅 Python 标准库），VSCode / TRAE 可直接开发调试，无密钥也能完整复现全流程。

## 快速开始

```bash
# 1) 一键跑通完整三步实例（无需浏览器，产出全部结果文件）
python run_demo.py            # 单模板
python run_demo.py --all      # 两个模板各跑一遍，验证「适用于任一管理体系审核」
python run_demo.py --model deepseek-v4.1-flash --folder "D:/体系文件夹"
python run_demo.py --standard-pdf "D:/标准.pdf"   # 第一步改用 PDF 标准（文本型，零依赖解析）

# 2) 启动 Web 应用（浏览器访问 http://127.0.0.1:8765）
set AUDIT_LLM_API_KEY=sk-你的百炼Key   # CMD；Git Bash 用 export DASHSCOPE_API_KEY=sk-...
python app.py                          # 不设密钥也能用离线引擎完整跑通

# 3) 运行单元测试（122 项）
python -m unittest discover -s tests -v
```

实验环境：Windows 10/11、Python 3.11、VSCode / TRAE、Git。第三步可在界面下拉选择大模型；**默认端点为阿里云百炼 OpenAI 兼容模式**，只需设置 `AUDIT_LLM_API_KEY`（或百炼官方名 `DASHSCOPE_API_KEY`）即可调用真实模型。`AUDIT_LLM_API_URL` 可改其它端点，`AUDIT_LLM_EXTRA_MODELS` 可追加模型。未配置密钥或调用失败自动降级到离线规则引擎，降级原因写进结果与 `trace`。

## 可选模型（默认百炼端点）

**默认端点**：`https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions`（北京地域，OpenAI 兼容模式）。百炼一个端点同时托管 Qwen / DeepSeek / GLM 系列，最适合课程演示。

**下拉中的远端模型名与百炼端点 `recommended` 完全一致**（v1.5.2 起），不再保留与真实名不符、选中必然 400 的课程指定 ID。

| 模型 ID（★ 推荐） | 说明 | 百炼端点下 |
| --- | --- | --- |
| ★ `deepseek-v4.1-flash` | DeepSeek V4.1 Flash | ✅ 真实名一致 |
| ★ `qwen3.8-flash` | Qwen 3.8 Flash | ✅ 真实名一致 |
| ★ `glm-5.3` | GLM 5.3 | ✅ 真实名一致 |
| `rule-based-offline` | 离线规则引擎（默认，无需密钥，结果可复现） | ✅ 始终可用 |

**只需一个密钥**：`set AUDIT_LLM_API_KEY=sk-你的百炼Key`（CMD）或 `export DASHSCOPE_API_KEY=sk-...`（Git Bash），然后重启 `python app.py`。`/api/models` 的 `endpoint_configured` 变 `true`、`recommended` 给出上面 3 个模型，第三步 `provider` 显示 `openai-compatible:<模型ID>` 即真实调通。

课程要求里出现的 `Qwen-3.8-flash` / `hy4-flash` / `GLM-5.3-flash` 是展示用 ID，与百炼真实名不符，已从目录移除；如确有对应厂商端点，可切换 `AUDIT_LLM_API_URL` 并用 `AUDIT_LLM_EXTRA_MODELS` 追加该端点真实支持的模型名。

`AUDIT_LLM_API_URL` 可切换到 DeepSeek / 智谱 / 腾讯混元 / 任意 OpenAI 兼容端点；`AUDIT_LLM_EXTRA_MODELS=模型A,模型B` 可扩展下拉。百炼端点会自动附加 `enable_thinking=false`（Qwen3.8 系列默认开启思考，JSON Object 模式需非思考模式），其它端点不附加。模型目录由 `auditcheck/llm/catalog.py` 维护，`GET /api/models` 返回目录、默认端点、推荐模型与可用状态。

## PDF 标准上传（v1.4）

第一步「管理体系标准」除粘贴文本、上传 `.md/.txt/.json/.csv` 外，可直接上传 **`.pdf`**：前端 base64 上传 → `/api/projects` 的 `standard_pdf_b64` → 服务端 `auditcheck/pdf_reader.py` 用**纯标准库**抽取文本后进入原有第一步流程，返回 `standard_chars` 供界面显示。

| 能力 | 实现 |
| --- | --- |
| 对象切分 | 按 `N G obj ... endobj` 精确切分，块内用 `/Length` 截出流，避免正则跨对象把图像二进制当内容流 |
| 解压 | `/FlateDecode` 走 `zlib`；`DCTDecode` 等图像过滤器直接跳过 |
| 中文还原 | 解析 `/ToUnicode` CMap 的 `beginbfchar`/`beginbfrange`，按 `/F1 12 Tf` 切换字体映射，CID → Unicode |
| 断行 | 内容流 `(...) Tj` / `<...> Tj` / `[...] TJ`，按 `T*` / `BT` 断行 |
| 质量闸门 | 结果做有意义字符占比校验；**加密 PDF（/Encrypt）、扫描件/图片型 PDF、二进制乱码一律明确报错**，绝不写入提示词 |

第二步体系文件夹同样支持 `.pdf` 材料（浏览器选文件夹与服务端读路径两种模式均可）。`run_demo.py --standard-pdf` 可无浏览器复现该路径。不支持加密/扫描件 PDF 时错误信息会给出可操作建议（另存为未加密文本型 PDF、改用 .md/.txt 或粘贴文本）。

## 真实输入跑通实例（v1.5.3）

用一套真实受评估组织的三份输入做端到端验证：854KB 文本型标准 PDF、11 条条款的 `ITSS检查表(能力、质量、应急）.docx`、36 份按 `1-运维服务目录ok/`、`3-能力管理ok/`、`4-质量管理ok/制度/` 等**子目录归档**的体系材料（含 14 份 PDF 与 2 个 `~$` 锁文件）。

| 环节 | 结果 |
| --- | --- |
| ① 标准 PDF + 模板 | 标准抽出 5028 字符，模板解析 11 条，空白表生成/确认 200 |
| ② 体系文件夹 | 两种方式（浏览器选文件夹 / 服务端读路径）均递归导入 36 份（制度 6 / 记录 30），自动跳过 2 个 `~$` 锁文件，状态 `submitted` |
| ③ 生成与校验 | 11 条、0 硬错误、9 项提示、说明与材料原文重合度 94.2%，引用均为航天拓扑真实文件（如《Aero-Top{ITSS-0301} 运维服务能力管理制度》《2026年度运维服务能力管理计划》） |
| 下载与暂存 | docx/json/html/校验报告 4 类均 200；暂存 42 个（第一步 2 / 第二步 36 / 第三步 4） |
| 一键脚本 | `run_demo.py --standard-pdf ... --folder ...` 同数据 20 条、0 硬错误、重合度 89% |

关键兼容点：`DataReader.iter_folder` 递归保序遍历、`DOC_NO_RE` 识别 `Aero-Top{ITSS-0401}` 花括号编号、`EvidenceDoc.citation` 只取文件名不写归档路径。一键脚本示例：

```bash
python run_demo.py --standard-pdf "D:/标准.pdf" --folder "D:/2026年审体系材料"
```

## 暂存文件与删除（v1.5）

三步流程每一步都有独立的**暂存文件区**，界面每步卡片下方显示清单（文件名、大小、业务绑定、时间），支持**单个删除**与**清空本步**：

| 步骤 | 暂存内容 | 删除后的业务联动 |
| --- | --- | --- |
| ① | 管理体系标准文件（含粘贴文本落盘的 `管理体系标准.txt`）、检查表模板 `.docx` | 删标准 → 清空项目 `standard_text`；模板在空白表生成后锁定，避免破坏状态机 |
| ② | 体系文件夹导入的全部材料（浏览器选文件夹 / 服务端读路径两种模式） | 删材料 → 同步从 `p.evidence` 移除；已提交状态回退到 `confirmed`，需重新提交 |
| ③ | 4 个导出产物（docx/json/html/校验报告，登记为外部暂存文件） | 删除即真删产物，对应下载接口 404，可重新生成 |

实现：`auditcheck/staging.py` 的 `StagingStore` 管理 `output/staging/<项目ID>/{step1,step2,step3}/` 与 `index.json` 元数据；`AuditSystem.staging_add/list/delete/clear` 负责权限、删除守卫与业务数据联动。安全边界：项目 ID 白名单、文件名 `basename`、uuid 前缀防重名、`realpath` 前缀校验防穿越、删除幂等。API：`GET /api/staging`、`POST /api/staging/delete`、`POST /api/staging/clear`。

## 账号功能（单一审核员角色）

系统**只有一种账号类型**：审核员。企业账号已删除，三步流程全部由同一个审核员账号完成。

| 功能 | 说明 |
| --- | --- |
| 邮箱注册 | 填邮箱、显示名称、密码 → 发送邮箱验证码 → 校验后注册并自动登录 |
| 设置密码 | ≥8 位且含字母和数字；PBKDF2-HMAC-SHA256（12 万轮）+ 随机 salt + `hmac.compare_digest` 校验，绝不存明文 |
| 验证码 | 6 位安全随机数字，10 分钟有效、最多 5 次尝试、60 秒发送间隔，按（邮箱, 用途）隔离、一次性消费 |
| 找回账号 | 邮箱 + 验证码 → 返回账号信息（邮箱、名称、注册时间、最近登录），验证码不消费，可接着重置密码 |
| 重置密码 / 退出登录 | 用同一验证码设置新密码；退出后会话 token 立即失效 |

内置演示账号：`auditor@demo.local` / `audit123`（首次启动自动创建，账号库落在 `output/accounts.json`，可用 `AUDIT_USER_DB` 指定）。

邮件通道可插拔：默认 `console-demo`（演示模式，验证码直接回显在页面上，无网络也能复现）；配置 `AUDIT_SMTP_HOST/PORT/USER/PASS/FROM/SSL` 后自动切到 `smtp` 真实发信。`GET /api/auth/mode` 可查当前模式。

## 三步业务流程

| 步骤 | 角色 | 输入 | 系统动作 | 输出 |
| --- | --- | --- | --- | --- |
| ① | 审核员（邮箱登录） | 管理体系标准（文本 / `.md/.txt/.json/.csv/.pdf`）、检查表模板 `.docx` | 解析模板生成空白检查表页面，支持逐条手动调整（改要求文字/停用）并确认 | 可交互空白检查表 HTML |
| ② | 同一审核员账号 | 体系文件夹（选择文件夹或填本机路径，支持含 `.pdf` 材料） | 一次性导入文件夹内全部材料、自动区分制度/记录并提交，无需逐个上传 | 结构化证据集 |
| ③ | 同一审核员账号 | ② 导入的体系文件夹材料 + 所选模型 | 文档级/句子级两级检索 → 只依据材料原文逐条生成 → 引用白名单与材料绑定校验 → 导出 | 已填写 `.docx`、JSON、HTML 展示页、校验报告、材料指纹 |

**材料驱动**：生成时先按条款从第二步导入的材料中做 TF-IDF 文档级检索，再按 a)b)c) 子项做句子级检索，每段评估说明摘引材料原文事实句，引用文件与正文严格同源；`ChecklistValidator` 会拦截引用体系文件夹之外文件的结果，并以字符 3-gram 计算「说明与材料原文平均重合度」（示例数据约 82–84%）。

## 目录结构

```
AuditChecklistAI/
├── app.py                  # Web 应用入口（http.server）
├── run_demo.py              # 一键运行实例
├── requirements.txt         # 零依赖说明
├── auditcheck/              # 系统源码（面向对象分层）
│   ├── models.py            # dataclass 领域模型、权限矩阵、状态常量
│   ├── accounts.py          # 账号服务：PBKDF2 密码哈希、验证码、注册/找回/重置、邮件通道
│   ├── auth.py              # 邮箱密码登录与安全随机 token 会话
│   ├── readers.py           # DataReader / DocxTemplateParser（数据输入）
│   ├── pdf_reader.py        # 纯标准库 PDF 文本抽取（对象切分/CMap/质量闸门）
│   ├── staging.py           # 三步暂存文件区 StagingStore（登记/清单/删除/清空）
│   ├── blank_generator.py   # 空白检查表生成与手动调整
│   ├── analyzer.py          # 核心编排：证据检索 -> LLM -> 结构化结果
│   ├── llm/                 # 可插拔 LLM 策略
│   │   ├── base.py          #   BaseLLMProvider 抽象
│   │   ├── catalog.py       #   模型目录与 resolve_provider(model)
│   │   ├── rule_based.py    #   离线规则引擎（两级 TF-IDF 检索 + 材料原文写作）
│   │   └── openai_compatible.py  # OpenAI 兼容适配器（按所选模型调用）
│   ├── exporter.py          # ResultExporter：docx / json / html / 校验报告
│   ├── validator.py         # 填写结果质量校验
│   ├── workflow.py          # AuditSystem 三步状态机 + 持久化
│   ├── web.py / web_pages.py# Web 路由与前端页面
├── templates/               # 两份真实 ITSS 检查表模板（示例输入）
├── examples/               # 示例标准与 11 份体系文件/记录
├── tests/                   # 122 项 unittest 用例（含账号/PDF/暂存/百炼端点/Web API 专项）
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
| [04 测试分析报告](docs/04_测试分析报告.md) | 122 项用例、覆盖矩阵、结果、外部交叉验证 |
| [05 用户手册](docs/05_用户手册.md) | 环境、启动、注册/登录/找回操作步骤、常见问题 |
| [06 运行实例与反馈更新计划](docs/06_运行实例与反馈更新计划.md) | 具体运行实例、用户反馈、系统更新计划 |

## 设计要点（可复现性）

1. **不依赖密钥或网络**：内置离线规则引擎为默认 LLM 提供方，第三步仍可选择 4 种远端模型；默认端点为百炼且只需一个 Key 即可切换真实模型，远端接口异常自动降级并写入 `trace`，评分环境可完整复现。
2. **不依赖 python-docx**：用 `zipfile + ElementTree` 直接读写 OpenXML，模板格式 100% 保留。
3. **不依赖前端构建**：Web 界面为内嵌 HTML/JS，标准库 `http.server` 直接托管。
4. **结合 itss-checklist-filler 工作流**：制度带编号/记录不带编号、Col2 双标签保护、逐条编号体、一段一事、数据带标尺、评估发现统一「满足要求」，全部固化为可测试代码。
5. **材料驱动、可溯源**：检查表正文只摘引第二步体系文件夹材料原文，引用白名单 + 材料指纹 + 原文重合度三重约束，`results.json` 与展示页均记录本次使用的模型、提供方与材料清单。
6. **账号安全可复现**：单一审核员角色，邮箱注册 + 密码哈希 + 验证码 + 找回账号全部用标准库实现；演示模式无需邮箱服务器即可跑通，配置 SMTP 后切换真实发信。
7. **PDF 零依赖解析**：不引入 pypdf/pymupdf，用 `zlib + 正则 + CMap` 还原文本型 PDF；加密/扫描件明确报错并给出替代方案，单元测试用即时构造的 PDF 字节覆盖中文、多字体、压缩流与拒绝路径。
8. **每一步可追溯、可撤回**：三步上传/产物统一进项目级暂存区，删除同步回滚业务数据（标准文本、evidence、产物文件），并用状态守卫保证不会破坏状态机与已生成结果。

## 远程仓库

**可访问 URL**：https://github.com/Rokre6/AuditChecklistAI

本仓库采用 `main` 分支，按功能模块分阶段语义化提交（初始化 → 模型与解析 → 空白检查表 → LLM 核心算法 → 导出/校验/流程 → Web 与实例 → 单元测试 → 模板与示例数据 → 完整文档 → Web 安全与边界修复），可用 `git log --oneline` 查看设计演进。后续改动执行 `git add -A && git commit -m "..." && git push` 即可。
