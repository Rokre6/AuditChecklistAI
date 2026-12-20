# -*- coding: utf-8 -*-
"""三步业务流程编排 + 项目持久化（有限状态机）。

created -> blank_generated -> confirmed -> submitted -> completed
  审核员（唯一角色，邮箱注册登录）：上传标准与模板、生成并确认空白检查表、
  选择体系文件夹导入材料并提交、调用 LLM 逐条生成、校验、导出
"""

import base64
import hashlib
import json
import os
import re
import uuid
from collections import Counter
from datetime import datetime

from .accounts import AccountService, AccountStore, resolve_mail_transport
from .analyzer import ClauseAnalyzer
from .llm import OFFLINE_MODEL, resolve_provider
from .auth import AuthManager
from .blank_generator import BlankChecklistGenerator
from .exporter import ResultExporter
from .models import (STATE_BLANK, STATE_COMPLETED, STATE_CONFIRMED, STATE_CREATED,
                     STATE_SUBMITTED, AuditProject, ChecklistTemplate)
from .readers import DataReader, DocxTemplateParser
from .validator import ChecklistValidator

NEXT_STATE = {
    STATE_CREATED: STATE_BLANK, STATE_BLANK: STATE_CONFIRMED,
    STATE_CONFIRMED: STATE_SUBMITTED, STATE_SUBMITTED: STATE_COMPLETED,
}


class StateError(RuntimeError):
    pass


class AuditSystem:
    """门面类（Facade）：对外提供三步流程 API，内部组合各模块，低耦合。"""

    def __init__(self, storage_dir="output/projects", output_dir="output", accounts=None):
        os.makedirs(storage_dir, exist_ok=True)
        os.makedirs(output_dir, exist_ok=True)
        self.accounts = accounts or AccountService(
            AccountStore(os.path.join(output_dir, "accounts.json")),
            mail=resolve_mail_transport(),
        )
        self.auth = AuthManager(self.accounts)
        self.analyzer = ClauseAnalyzer()
        self.storage_dir = storage_dir
        self.output_dir = output_dir
        self.projects = {}

    # ------------------------------------------------------------ 账号
    def login(self, email, password):
        return self.auth.login(email, password)

    def send_code(self, email, purpose):
        return self.accounts.send_code(email, purpose)

    def register(self, email, password, display_name, code):
        acc = self.accounts.register(email, password, display_name, code)
        return self.auth.login(acc.email, password)   # 注册后自动登录

    def recover_account(self, email, code):
        return self.accounts.recover_account(email, code)

    def reset_password(self, email, code, new_password):
        self.accounts.reset_password(email, code, new_password)
        return {"email": email, "ok": True}

    def logout(self, token):
        return bool(self.auth.logout(token))

    @property
    def auth_mode(self):
        return self.accounts.mode

    def _require(self, token, action):
        user = self.auth.require(token, action)
        if not user:
            raise PermissionError(f"账号无「{action}」权限或会话失效")
        return user

    # ------------------------------------------------------------ 项目
    def create_project(self, token, name, standard_text="", template_path=None):
        user = self._require(token, "upload_template")
        pid = re.sub(r"[^\w\u4e00-\u9fff-]", "_", name)[:24] or "project"
        # 时间戳 + 随机后缀：同一秒内创建同名项目也不会覆盖彼此
        pid = f"P{datetime.now().strftime('%m%d%H%M%S')}_{pid}_{uuid.uuid4().hex[:6]}"
        template = DocxTemplateParser(template_path).parse() if template_path else ChecklistTemplate("")
        p = AuditProject(id=pid, name=name, standard_text=standard_text, template=template)
        p.log(user.username, "create_project", f"模板={template.name}")
        self.projects[pid] = p
        self.save(p)
        return p

    def step1_upload(self, token, project_id, standard_text="", template_path=None, standard_file=None):
        """第一步前半：审核员上传管理体系标准与检查表模板。"""
        user = self._require(token, "upload_standard")
        p = self.get_project(project_id)
        if p.state != STATE_CREATED:
            raise StateError(f"当前状态 {p.state}，不能重复上传模板")
        if standard_file and os.path.exists(standard_file):
            standard_text = DataReader.read_text(standard_file)
        if template_path:
            tpl = DocxTemplateParser(template_path).parse()
            p.template = tpl
        if standard_text:
            p.standard_text = standard_text
        p.log(user.username, "step1_upload",
              f"标准{len(p.standard_text)}字 / 模板{p.template.name}({len(p.template.clauses)}条)")
        self.save(p)
        return p

    def step1_generate_blank(self, token, project_id):
        """第一步：自动生成空白检查表页面。"""
        user = self._require(token, "confirm_blank")
        p = self.get_project(project_id)
        if p.state != STATE_CREATED:
            raise StateError(f"当前状态 {p.state}，无法生成空白检查表")
        gen = BlankChecklistGenerator(p.template)
        blank = gen.generate()
        p.blank_html = gen.to_html(blank, project_id)
        p.state = STATE_BLANK
        p.log(user.username, "step1_generate_blank", f"{blank['total']} 条条款")
        self.save(p)
        return blank

    def step1_confirm(self, token, project_id, adjustments):
        """第一步收尾：审核员手动调整并确认。"""
        user = self._require(token, "confirm_blank")
        p = self.get_project(project_id)
        if p.state != STATE_BLANK:
            raise StateError(f"当前状态 {p.state}，空白检查表未生成或已确认")
        p.template = BlankChecklistGenerator.apply_adjustments(p.template, adjustments)
        p.state = STATE_CONFIRMED
        p.log(user.username, "step1_confirm",
              f"启用 {len(p.template.enabled_clauses)}/{len(p.template.clauses)} 条")
        self.save(p)
        return p

    # ------------------------------------------------------------ 第二步
    @staticmethod
    def _decode(payload):
        name = payload.get("name", "unnamed.txt")
        if payload.get("text") is not None:
            return name, payload["text"]
        if payload.get("base64"):
            raw = base64.b64decode(payload["base64"])
            ext = os.path.splitext(name)[1].lower()
            if ext == ".docx":
                import io
                import zipfile
                import xml.etree.ElementTree as ET
                from .readers import NS, _doc_text_from_xml
                with zipfile.ZipFile(io.BytesIO(raw)) as z:
                    root = ET.fromstring(z.read("word/document.xml"))
                return name, _doc_text_from_xml(root)
            if ext == ".pdf":
                return name, DataReader.read_pdf_bytes(raw)
            return name, raw.decode("utf-8", errors="ignore")
        raise ValueError(f"上传内容为空：{name}")

    def step2_add_evidence(self, token, project_id, payloads):
        user = self._require(token, "upload_evidence")
        p = self.get_project(project_id)
        if p.state != STATE_CONFIRMED:
            raise StateError(f"当前状态 {p.state}，请等待审核员确认空白检查表")
        added = []
        for payload in payloads:
            name, text = self._decode(payload)
            added.append(DataReader.read_evidence(name, text))
        p.evidence.extend(added)
        p.log(user.username, "step2_add_evidence",
              f"新增 {len(added)} 份（制度{sum(1 for d in added if d.kind=='制度')}/"
              f"记录{sum(1 for d in added if d.kind=='记录')}）")
        self.save(p)
        return added

    def step2_submit(self, token, project_id):
        user = self._require(token, "submit_evidence")
        p = self.get_project(project_id)
        if p.state != STATE_CONFIRMED:
            raise StateError(f"当前状态 {p.state}，不能提交")
        if not p.evidence:
            raise StateError("尚未上传任何体系文件或记录")
        p.state = STATE_SUBMITTED
        p.log(user.username, "step2_submit", f"共 {len(p.evidence)} 份材料")
        self.save(p)
        return p

    # ------------------------------------------------------------ 第三步
    @staticmethod
    def evidence_fingerprint(evidence):
        """第二步材料指纹：文件名 + 全文哈希，用于证明结果基于本次导入的体系文件夹。"""
        h = hashlib.sha256()
        for d in evidence:
            h.update(f"{d.name}\0{d.text}\0".encode("utf-8"))
        return h.hexdigest()[:16]

    def step3_generate(self, token, project_id, model=None):
        self._require(token, "generate")
        p = self.get_project(project_id)
        if p.state != STATE_SUBMITTED:
            raise StateError(f"当前状态 {p.state}，企业尚未提交材料")
        if not p.evidence:
            raise StateError("第二步体系文件夹中没有可用材料，无法生成检查表")
        # 每次生成按所选模型新建分析器：项目之间互不串模型，且避免共享状态竞态
        provider = resolve_provider(model)
        analyzer = ClauseAnalyzer(provider)
        report = analyzer.analyze_project(p)
        used = Counter(r.provider for r in p.results).most_common(1)
        actual_provider = used[0][0] if used else provider.name
        p.model = model or OFFLINE_MODEL
        p.provider = actual_provider
        p.evidence_fingerprint = self.evidence_fingerprint(p.evidence)
        validation = ChecklistValidator(p.template, p.results, p.evidence).validate()
        p.state = STATE_COMPLETED
        p.log("system", "step3_generate",
              f"model={p.model}, provider={actual_provider}, "
              f"materials={len(p.evidence)}, fingerprint={p.evidence_fingerprint}, "
              f"stats={report['stats']}, hard_errors={validation['stats']['hard']}")
        if report["degradations"]:
            p.log("system", "llm_degradation", str(report["degradations"][:2])[:200])
        self.save(p)
        outdir = os.path.join(self.output_dir, project_id)
        os.makedirs(outdir, exist_ok=True)
        exp = ResultExporter(p)
        exports = {
            "docx": exp.export_docx(os.path.join(outdir, "filled_checklist.docx")),
            "json": exp.export_json(os.path.join(outdir, "results.json")),
            "html": exp.export_html(os.path.join(outdir, "results.html"), validation),
            "report": exp.export_validation_report(os.path.join(outdir, "validation_report.md"), validation),
        }
        return {"project": p, "stats": report["stats"], "degradations": report["degradations"],
                "validation": validation, "exports": exports, "outdir": outdir,
                "model": p.model, "provider": actual_provider,
                "materials": {"count": len(p.evidence), "fingerprint": p.evidence_fingerprint}}

    # ------------------------------------------------------------ 持久化
    def get_project(self, project_id):
        p = self.projects.get(project_id)
        if not p:
            path = os.path.join(self.storage_dir, f"{project_id}.json")
            if not os.path.exists(path):
                raise KeyError(f"项目不存在：{project_id}")
            with open(path, "r", encoding="utf-8") as f:
                p = AuditProject.from_dict(json.load(f))
            self.projects[project_id] = p
        return p

    def save(self, project):
        path = os.path.join(self.storage_dir, f"{project.id}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(project.to_dict(), f, ensure_ascii=False, indent=2)

    def list_projects(self):
        return sorted(f[:-5] for f in os.listdir(self.storage_dir) if f.endswith(".json"))
