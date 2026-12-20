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
from .staging import StagingError, StagingStore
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
        self.staging = StagingStore(output_dir)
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

    # ------------------------------------------------------------ 暂存文件区
    STAGING_ACTION = {1: "upload_template", 2: "upload_evidence", 3: "generate"}
    STAGING_STEP_NAME = {1: "第一步", 2: "第二步", 3: "第三步"}

    def staging_add(self, token, project_id, step, name, data=None,
                    src_path=None, binding="", external=False):
        """登记一个上传/产出文件到该步骤暂存区；Web 层三步流程统一调用。"""
        if step not in self.STAGING_ACTION:
            raise StagingError(f"非法步骤：{step}（仅 1/2/3）")
        user = self._require(token, self.STAGING_ACTION[step])
        p = self.get_project(project_id)
        if binding.startswith("result:") or binding.startswith("evidence:"):
            self.staging.remove_binding(project_id, binding)
        if external:
            rec = self.staging.add_external(project_id, step, src_path, binding, name)
        elif src_path:
            rec = self.staging.add_copy(project_id, step, src_path, binding, name)
        else:
            rec = self.staging.add_bytes(project_id, step, name, data or b"", binding)
        p.log(user.username, "staging_add",
              f"{self.STAGING_STEP_NAME[step]} 暂存 {rec['name']}（{rec['size']}B, {binding or '无绑定'}）")
        self.save(p)
        return rec

    def staging_list(self, token, project_id, step=None):
        self._require(token, "view_result")
        self.get_project(project_id)
        return self.staging.list(project_id, step)

    @staticmethod
    def _staging_guard(p, rec):
        """删除守卫：保证删暂存文件不会破坏状态机与已固化的生成结果。"""
        step, binding = rec["step"], rec["binding"]
        if step == 1 and binding == "template" and p.state != STATE_CREATED:
            raise StateError("第一步已生成/确认空白检查表，模板暂存文件已锁定；如需更换模板请新建项目")
        if step == 2 and binding.startswith("evidence:") and p.state == STATE_COMPLETED:
            raise StateError("第三步已依据该批材料生成结果，材料暂存文件已锁定")
        # standard（标准文本）与 result:*（导出产物）随时可删，前者清文本、后者可重新生成

    def _staging_unbind(self, p, rec):
        """删除暂存文件后同步业务数据，避免「清单删了、项目里还在」。"""
        binding = rec["binding"]
        if binding == "template":
            p.template = ChecklistTemplate("")
        elif binding == "standard":
            p.standard_text = ""
        elif binding.startswith("evidence:"):
            name = binding.split(":", 1)[1]
            before = len(p.evidence)
            p.evidence = [d for d in p.evidence if d.name != name]
            # 已提交状态下材料变动 → 回退到 confirmed，要求重新提交，状态机保持自洽
            if len(p.evidence) != before and p.state == STATE_SUBMITTED:
                p.state = STATE_CONFIRMED
        # result:* 无业务数据联动，产物可重新生成

    def staging_delete(self, token, project_id, file_id):
        user = self._require(token, "upload_template")
        p = self.get_project(project_id)
        rec = self.staging.get(project_id, file_id)
        if not rec:
            raise KeyError(f"暂存文件不存在：{file_id}")
        self._staging_guard(p, rec)
        removed = self.staging.delete(project_id, file_id)
        self._staging_unbind(p, removed)
        p.log(user.username, "staging_delete",
              f"删除 {removed['name']}（{removed['binding'] or '无绑定'}）")
        self.save(p)
        return {"deleted": removed, "state": p.state,
                "evidence": len(p.evidence), "standard_chars": len(p.standard_text)}

    def staging_clear(self, token, project_id, step):
        user = self._require(token, "upload_template")
        p = self.get_project(project_id)
        recs = self.staging.list(project_id, step)
        for rec in recs:                 # 先整体守卫，避免「删一半才报错」
            self._staging_guard(p, rec)
        removed = self.staging.clear(project_id, step)
        for rec in removed:
            self._staging_unbind(p, rec)
        p.log(user.username, "staging_clear",
              f"清空{self.STAGING_STEP_NAME[step]}暂存文件 {len(removed)} 个")
        self.save(p)
        return {"removed": len(removed), "state": p.state, "evidence": len(p.evidence)}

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
