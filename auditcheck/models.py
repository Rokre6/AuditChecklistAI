# -*- coding: utf-8 -*-
"""领域模型：用 dataclass 封装数据与行为，体现高内聚；用 list/dict/set 承载中间结果。

数据结构选型说明（对应实验目的「数据结构应用能力」）：
  * Clause / ChecklistItem 用 dataclass：字段明确、可序列化，便于单元测试断言；
  * 条款集合用 dict（条款号 -> Clause）：按条款号精确查找 O(1)，避免列表遍历；
  * 证据文档用 list[EvidenceDoc] 保序（保留上传顺序便于溯源），另建倒排 dict 加速检索；
  * 已启用的条款号用 set：审核员手动调整时做 O(1) 增删；
  * 项目状态用有限状态机字符串常量，流转由 AuditSystem 统一守卫。
"""

import os
from dataclasses import dataclass, field, asdict
from datetime import datetime

ROLE_AUDITOR = "auditor"
ROLES = (ROLE_AUDITOR,)          # 系统只保留一种账号类型：审核员

# 三步流程状态机
STATE_CREATED = "created"            # 已建项目
STATE_BLANK = "blank_generated"     # 第一步：已生成空白检查表
STATE_CONFIRMED = "confirmed"       # 第一步：审核员已确认
STATE_SUBMITTED = "submitted"       # 第二步：企业已提交体系文件
STATE_COMPLETED = "completed"       # 第三步：LLM 已生成结果

DOMAIN_MAP = {
    "7.1": "能力管理", "7.2": "质量管理", "7.3": "人员管理", "7.4": "过程管理",
    "7.5": "技术管理", "7.6": "资源管理", "7.7": "交付管理", "7.8": "应急管理",
}


def domain_of(clause_code):
    """由条款号推断领域，如 7.4.10 -> 过程管理。"""
    parts = clause_code.split(".")
    return DOMAIN_MAP.get(".".join(parts[:2]), "其他")


@dataclass
class User:
    """系统账号：审核员（唯一角色，通过邮箱注册）。"""
    username: str
    role: str
    display_name: str = ""

    def __post_init__(self):
        if self.role not in ROLES:
            raise ValueError(f"未知角色：{self.role}")
        self.display_name = self.display_name or self.username

    def can(self, action):
        """权限矩阵：单一审核员角色拥有三步流程的全部权限（保留矩阵便于后续扩展）。"""
        matrix = {
            "upload_standard": ROLES,
            "upload_template": ROLES,
            "confirm_blank": ROLES,
            "upload_evidence": ROLES,
            "submit_evidence": ROLES,
            "view_result": ROLES,
            "generate": ROLES,
        }
        return self.role in matrix.get(action, ())


@dataclass
class Clause:
    """一条审核条款。"""
    code: str                      # 如 7.4.10
    title: str                      # 如 系统容量管理
    requirement: str                # 条款要求全文
    sub_items: list = field(default_factory=list)   # a) b) c) 拆出的子要求
    domain: str = ""
    enabled: bool = True            # 审核员可在空白检查表页面停用

    def __post_init__(self):
        self.domain = self.domain or domain_of(self.code)

    @property
    def label(self):
        return f"{self.code} {self.title}".strip()

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class TableSpec:
    """模板中一个表格的定位信息（导出 docx 时按索引回写）。"""
    index: int
    header: list = field(default_factory=list)
    clause_codes: list = field(default_factory=list)


@dataclass
class ChecklistTemplate:
    """检查表模板：由审核员上传的 .docx 解析而来。"""
    name: str
    source_path: str = ""
    clauses: list = field(default_factory=list)      # list[Clause]
    tables: list = field(default_factory=list)      # list[TableSpec]

    @property
    def clause_dict(self):
        return {c.code: c for c in self.clauses}

    @property
    def enabled_clauses(self):
        return [c for c in self.clauses if c.enabled]

    def to_dict(self):
        return {
            "name": self.name, "source_path": self.source_path,
            "clauses": [c.to_dict() for c in self.clauses],
            "tables": [asdict(t) for t in self.tables],
        }

    @classmethod
    def from_dict(cls, d):
        return cls(
            name=d["name"], source_path=d.get("source_path", ""),
            clauses=[Clause.from_dict(c) for c in d.get("clauses", [])],
            tables=[TableSpec(**t) for t in d.get("tables", [])],
        )


@dataclass
class EvidenceDoc:
    """企业上传的体系文件或记录（已抽取为纯文本）。"""
    name: str                       # 原始文件名（不含扩展名）
    text: str
    kind: str = "记录"               # 制度 / 记录
    doc_no: str = ""                 # 制度文件编号（记录文件为空）
    path: str = ""

    @property
    def citation(self):
        """规范要求：制度文件带编号，记录文件不带编号；文件名已含编号时不重复拼接。

        name 可能是「子目录/文件名」的相对路径（体系文件夹按子目录归档时），
        书名号内只放文件名，绝不把归档路径写进检查表。
        """
        stem = os.path.basename(self.name)
        if self.doc_no and self.doc_no not in stem:
            return f"《{self.doc_no} {stem}》"
        return f"《{stem}》"

    def to_dict(self):
        return asdict(self)


@dataclass
class ChecklistItem:
    """一条条款的填写结果（对应模板 5 列中的后 3 列）。"""
    clause_code: str
    files_text: str = ""            # Col2 检查的文件或记录
    interview: str = ""              # Col2 访谈对象
    descriptions: list = field(default_factory=list)  # Col3 评估情况说明，一段一事
    finding: str = "满足要求"         # Col4 评估发现
    evidence_refs: list = field(default_factory=list)  # 溯源：命中的证据文件名
    provider: str = ""               # 生成该条所用 LLM 提供方

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class AuditProject:
    """一次审核项目，聚合三步流程的全部数据。"""
    id: str
    name: str
    standard_text: str = ""
    template: ChecklistTemplate = field(default_factory=lambda: ChecklistTemplate(""))
    blank_html: str = ""
    evidence: list = field(default_factory=list)    # list[EvidenceDoc]
    results: list = field(default_factory=list)      # list[ChecklistItem]
    state: str = STATE_CREATED
    trace: list = field(default_factory=list)       # 操作日志（list[dict]）
    created_at: str = ""
    updated_at: str = ""
    model: str = ""                 # 第三步选择的 LLM 模型 ID
    provider: str = ""              # 本次生成实际生效的提供方
    evidence_fingerprint: str = "" # 第二步体系文件夹材料指纹，用于「结果是否基于本次材料」溯源

    def __post_init__(self):
        now = datetime.now().isoformat(timespec="seconds")
        self.created_at = self.created_at or now
        self.updated_at = self.updated_at or now

    def log(self, actor, action, detail=""):
        self.trace.append({
            "time": datetime.now().isoformat(timespec="seconds"),
            "actor": actor, "action": action, "detail": detail,
        })
        self.updated_at = datetime.now().isoformat(timespec="seconds")

    @property
    def result_dict(self):
        return {r.clause_code: r for r in self.results}

    def to_dict(self):
        return {
            "id": self.id, "name": self.name, "standard_text": self.standard_text,
            "template": self.template.to_dict(), "blank_html": self.blank_html,
            "evidence": [e.to_dict() for e in self.evidence],
            "results": [r.to_dict() for r in self.results],
            "state": self.state, "trace": self.trace,
            "created_at": self.created_at, "updated_at": self.updated_at,
            "model": self.model, "provider": self.provider,
            "evidence_fingerprint": self.evidence_fingerprint,
        }

    @classmethod
    def from_dict(cls, d):
        p = cls(
            id=d["id"], name=d["name"],
            standard_text=d.get("standard_text", ""),
            template=ChecklistTemplate.from_dict(d["template"]) if d.get("template") else ChecklistTemplate(""),
            blank_html=d.get("blank_html", ""),
            evidence=[EvidenceDoc(**e) for e in d.get("evidence", [])],
            results=[ChecklistItem.from_dict(r) for r in d.get("results", [])],
            state=d.get("state", STATE_CREATED), trace=d.get("trace", []),
            created_at=d.get("created_at", ""), updated_at=d.get("updated_at", ""),
            model=d.get("model", ""), provider=d.get("provider", ""),
            evidence_fingerprint=d.get("evidence_fingerprint", ""),
        )
        return p
