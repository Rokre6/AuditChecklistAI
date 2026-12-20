# AuditChecklist AI（管理体系审核检查表辅助生成）

这是我这次期末作业做的一套小系统，方向是我比较熟的 ITSS（信息技术服务运行维护标准）管理体系审核。说白了，就是帮审核员把「管理体系标准 + 一份检查表模板 + 被审核方的体系材料」这三样东西，自动整理成逐条填好内容的检查表，最后导出一个能直接用的 Word（.docx）。

整个项目只用了 Python 标准库，没装任何第三方包，所以拿到手就能跑；不调外部大模型也行（内置了一个离线规则引擎兜底），想试真实模型只需要配一个百炼的 API Key。

## 怎么跑

跑之前不用 pip install，Python 3.8 以上就行（我本机 3.11 和 3.14 都试过）。

一键演示，不开浏览器，直接把三步流程走一遍，所有结果文件都会生成出来：

```bash
python run_demo.py            # 用一个模板跑一遍
python run_demo.py --all      # 两个模板都跑，验证换个模板也能用
python run_demo.py --folder "D:/某公司的体系文件夹"
python run_demo.py --standard-pdf "D:/标准.pdf"   # 第一步的标准改用 PDF
```

命令行跑通之后，想看界面就启动 Web：

```bash
python app.py        # 然后浏览器打开 http://127.0.0.1:8765
```

跑单元测试：

```bash
python -m unittest discover -s tests -v   # 一共 122 项
```

## 关于模型和密钥

第三步要「生成每条检查表的内容」，这一层我做成了可插拔的：

- 默认走内置的离线规则引擎（model 选 `rule-based-offline`），不需要联网也不需要密钥，结果每次都能复现，交作业评审用这个最稳。
- 想试真实大模型的话，默认对接的是阿里云百炼的 OpenAI 兼容接口，设一个环境变量就行：

  ```bash
  set AUDIT_LLM_API_KEY=sk-你的百炼Key        # Windows CMD
  # 或者 export DASHSCOPE_API_KEY=sk-...       # Git Bash
  ```

  设好之后重启 `python app.py`，界面下拉里就能选 deepseek / qwen / glm 这些真实模型。没设或者调用失败，程序会自动退回离线引擎，并把这次降级原因记在结果里，不会卡住报错。
- 想用别家端点，改 `AUDIT_LLM_API_URL` 就可以，支持的模型列表在 `auditcheck/llm/catalog.py` 里维护。

## 业务上是分三步走的

1. 第一步：审核员邮箱登录，上传或粘贴一份管理体系标准，再传一个 ITSS 检查表模板（.docx）。系统解析模板生成一张空白检查表，审核员可以逐条改要求、停用某条，然后确认。
2. 第二步：把被审核方的整个体系文件夹导进来（能选文件夹也能填本机路径，里面的 .docx/.md/.txt/.csv/.pdf 都认），系统自动区分「制度」和「记录」并提交，不用一个个传。
3. 第三步：根据第二步导进来的材料来写每条的评估说明——先按条款做一轮文档级检索，再按子项做句子级检索，每段说明尽量摘材料里的原话，引用只允许来自导入的那批文件（有一道校验会专门拦「引用了外部文件」的情况）。生成完导出 docx / json / html 和一份校验报告。

每一步上传和产出的文件我都收进了项目级的「暂存区」，界面上能看清单、能单删、也能清空；删的时候会顺带把对应的业务数据一起回滚，免得状态机对不上。

## 账号

只有一种角色，就是审核员。注册要邮箱 + 验证码 + 密码（密码用 PBKDF2-HMAC-SHA256 加盐存，绝不存明文），支持登录、找回账号、重置密码。演示模式（默认）不接邮箱服务器，验证码直接显示在页面上，方便别人复现；配置了 SMTP 就真发信。仓库里留了个演示账号 `auditor@demo.local / audit123`，第一次启动会自动建出来。

## 目录大概长这样

```
AuditChecklistAI/
├── app.py                启动 Web
├── run_demo.py           一键跑三步演示
├── requirements.txt      其实就一句：零第三方依赖
├── auditcheck/           系统源码，按面向对象分层
│   ├── models.py         领域模型（dataclass）、状态常量、权限
│   ├── readers.py        DataReader / 模板解析（数据输入）
│   ├── pdf_reader.py     纯标准库的 PDF 取文本
│   ├── blank_generator.py空白检查表生成与手动调整
│   ├── analyzer.py       核心：证据检索 -> 调模型 -> 结构化结果
│   ├── llm/              模型策略（base / catalog / rule_based / openai_compatible）
│   ├── exporter.py       导出 docx / json / html / 校验报告
│   ├── validator.py      填写结果质量校验
│   ├── staging.py        三步暂存文件区
│   ├── accounts.py / auth.py  账号与会话
│   └── workflow.py       AuditSystem 三步状态机 + 持久化
├── templates/            两份真实 ITSS 模板
├── examples/             示例标准和若干体系文件（演示用）
├── tests/                122 项 unittest
├── docs/                 开发和使用文档（见下一节）
└── output/               运行产物，已被 git 忽略
```

## 文档

作业比较看重文档，我在 docs 下面按顺序写了六份：需求分析、总体设计、详细设计、测试分析报告、用户手册，外加一份运行实例 + 用户反馈和后续更新计划。类怎么分、数据结构为什么这么选、算法的伪代码和流程图，主要在 02 和 03 这两份里。

## 几个实现上想记一笔的地方

- .docx 我没用 python-docx，而是自己用 zipfile 拆开、改 XML 再打回去，好处是能原样保住模板里的格式。
- PDF 取文本也是手写的：按对象切分、FlateDecode 用 zlib 解、靠 /ToUnicode 里的 CMap 把 CID 还原成中文。加密的、或者扫描图片型的 PDF 会直接报错提示换格式，不会硬塞乱码进结果。
- 生成时一直强调「只依据材料原文」，所以加了引用白名单和材料指纹，另外算了个「说明和材料原文的三 gram 重合度」当质量参考，示例数据大概在 82~84%。
- 中途踩了几个坑：同一秒创建同名项目会撞 ID、模板和下载路径存在目录穿越的风险、真实体系材料是按子目录归档的需要递归读取——这些都修掉了并补了回归测试，细节在提交历史里能看到。

## 仓库

代码在 GitHub：https://github.com/Rokre6/AuditChecklistAI

是用 Git 按功能一点点提交的，`git log --oneline` 能看出从模型解析、空白表、核心算法、导出、Web、测试到文档的推进过程。后面有改动的话，`git add -A && git commit -m "..." && git push` 就行。
