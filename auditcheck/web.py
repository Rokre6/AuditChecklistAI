# -*- coding: utf-8 -*-
"""轻量 Web 应用：基于标准库 http.server，零框架依赖，VSCode 可直接断点调试。"""

import base64
import json
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .accounts import AccountError, DEMO_EMAIL, DEMO_PASSWORD
from .llm import model_catalog
from .readers import DataReader
from .web_pages import INDEX_HTML
from .workflow import AuditSystem

PID_RE = re.compile(r"^P\d{10}_[\w\u4e00-\u9fff-]+$")


def _valid_pid(pid):
    """项目 ID 白名单：防止 ../ 之类的路径穿越读取。"""
    return bool(pid and PID_RE.match(pid))


CONTENT_TYPES = {
    "html": "text/html; charset=utf-8", "json": "application/json; charset=utf-8",
    "report": "text/markdown; charset=utf-8",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


class AuditWebHandler(BaseHTTPRequestHandler):
    system = None

    def _send(self, obj, status=200, content_type="application/json; charset=utf-8"):
        data = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        n = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(n).decode("utf-8")) if n else {}

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/":
            return self._send(INDEX_HTML.encode("utf-8"), content_type="text/html; charset=utf-8")
        if u.path.startswith("/api/download/"):
            kind = u.path.rsplit("/", 1)[-1]
            pid = parse_qs(u.query).get("id", [""])[0]
            return self._download(pid, kind)
        if u.path == "/api/models":
            return self._send(model_catalog())
        if u.path == "/api/auth/mode":
            return self._send({"mode": self.system.auth_mode,
                               "smtp_configured": self.system.auth_mode == "smtp",
                               "demo_account": {"email": DEMO_EMAIL, "password": DEMO_PASSWORD}})
        if u.path == "/api/staging":
            q = parse_qs(u.query)
            pid = q.get("project_id", [""])[0]
            if not _valid_pid(pid):
                return self._send({"error": "非法项目 ID"}, 400)
            step = q.get("step", [None])[0]
            try:
                files = self.system.staging_list(q.get("token", [None])[0], pid,
                                                 int(step) if step else None)
                return self._send({"project_id": pid, "step": step,
                                   "files": files, "total": len(files)})
            except Exception as exc:
                return self._send({"error": str(exc)}, 400)
        if u.path == "/api/project":
            pid = parse_qs(u.query).get("id", [""])[0]
            if not _valid_pid(pid):
                return self._send({"error": "非法项目 ID"}, 400)
            try:
                p = self.system.get_project(pid)
                return self._send({"id": p.id, "state": p.state, "name": p.name,
                                  "clauses": len(p.template.clauses),
                                  "enabled": len(p.template.enabled_clauses),
                                  "evidence": len(p.evidence), "results": len(p.results),
                                  "materials": [{"name": d.name, "kind": d.kind} for d in p.evidence],
                                  "model": p.model, "provider": p.provider,
                                  "evidence_fingerprint": p.evidence_fingerprint,
                                  "trace": p.trace[-5:]})
            except Exception as exc:
                return self._send({"error": str(exc)}, 400)
        self._send({"error": "not found"}, 404)

    def _download(self, pid, kind):
        names = {"docx": "filled_checklist.docx", "json": "results.json",
                "html": "results.html", "report": "validation_report.md"}
        if kind not in names or not _valid_pid(pid):
            return self._send({"error": "bad download request"}, 400)
        path = os.path.realpath(os.path.join(self.system.output_dir, pid, names[kind]))
        base = os.path.realpath(self.system.output_dir)
        if not path.startswith(base + os.sep):
            return self._send({"error": "非法路径"}, 400)
        if not os.path.exists(path):
            return self._send({"error": f"文件尚未生成：{path}"}, 404)
        with open(path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", CONTENT_TYPES[kind])
        if kind in ("docx", "json", "report"):
            self.send_header("Content-Disposition", f'attachment; filename="{names[kind]}"')
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        try:
            body = self._body()
            path = urlparse(self.path).path
            s, token = self.system, body.get("token")
            if path == "/api/login":
                try:
                    r = s.login(body.get("email") or body.get("username"), body.get("password", ""))
                except AccountError as exc:
                    return self._send({"error": str(exc)}, 401)
                return self._send({"token": r["token"], "role": r["user"].role,
                                   "email": r["user"].username,
                                   "display_name": r["user"].display_name})
            if path == "/api/auth/send-code":
                return self._send(s.send_code(body.get("email"), body.get("purpose")))
            if path == "/api/auth/register":
                r = s.register(body.get("email"), body.get("password"),
                               body.get("display_name", ""), body.get("code"))
                return self._send({"token": r["token"], "email": r["user"].username,
                                   "display_name": r["user"].display_name,
                                   "role": r["user"].role})
            if path == "/api/auth/recover":
                return self._send(s.recover_account(body.get("email"), body.get("code")))
            if path == "/api/auth/reset":
                return self._send(s.reset_password(body.get("email"), body.get("code"),
                                                   body.get("password")))
            if path == "/api/auth/logout":
                return self._send({"ok": s.logout(token)})
            if path == "/api/projects":
                p = s.create_project(token, body.get("name", "审核项目"))
                # 第一步全部上传文件进项目独立暂存区（文件名 basename + uuid 前缀防重名/穿越）
                name = os.path.basename(body.get("template_name", "template.docx")) or "template.docx"
                if not name.lower().endswith(".docx"):
                    return self._send({"error": "检查表模板需为 .docx 文件"}, 400)
                tpl_raw = base64.b64decode(body["template_b64"])
                tpl_rec = s.staging_add(token, p.id, 1, name, data=tpl_raw, binding="template")
                tpl_path = s.staging.abs_path(tpl_rec)
                std = body.get("standard_text", "")
                if body.get("standard_pdf_b64"):
                    pdf_name = os.path.basename(body.get("standard_pdf_name", "standard.pdf"))
                    if not pdf_name.lower().endswith(".pdf"):
                        return self._send({"error": "管理体系标准 PDF 需为 .pdf 文件"}, 400)
                    try:
                        pdf_raw = base64.b64decode(body["standard_pdf_b64"])
                        std = DataReader.read_pdf_bytes(pdf_raw)
                    except Exception as exc:
                        return self._send({"error": f"标准 PDF 解析失败：{exc}"}, 400)
                    s.staging_add(token, p.id, 1, pdf_name, data=pdf_raw, binding="standard")
                elif std:
                    std_name = os.path.basename(body.get("standard_name", "管理体系标准.txt"))
                    s.staging_add(token, p.id, 1, std_name,
                                  data=std.encode("utf-8"), binding="standard")
                s.step1_upload(token, p.id, std, tpl_path)
                blank = s.step1_generate_blank(token, p.id)
                return self._send({"project_id": p.id, "total": blank["total"],
                                   "enabled": blank["enabled"], "blank_html": p.blank_html,
                                   "standard_chars": len(p.standard_text)})
            if path == "/api/step1/confirm":
                p = s.step1_confirm(token, body["project_id"], body.get("adjustments", []))
                return self._send({"state": p.state, "enabled": len(p.template.enabled_clauses)})
            if path == "/api/step2/evidence":
                files = body.get("files", [])
                pid = body["project_id"]
                added = s.step2_add_evidence(token, pid, files)
                p = s.get_project(pid)
                for f, d in zip(files, p.evidence[-len(added):] if added else []):
                    if f.get("base64"):
                        s.staging_add(token, pid, 2, f.get("name", ""),
                                      data=base64.b64decode(f["base64"]),
                                      binding="evidence:" + d.name)
                return self._send({"added": len(added), "total": len(p.evidence),
                                   "systems": sum(1 for d in p.evidence if d.kind == "制度"),
                                   "records": sum(1 for d in p.evidence if d.kind == "记录")})
            if path == "/api/step2/folder":
                # 企业选择本机体系文件夹：服务端直接读取目录，无需逐个上传文件
                folder = body.get("folder", "")
                if not folder or not os.path.isdir(folder):
                    return self._send({"error": f"体系文件夹不存在：{folder}"}, 400)
                payloads, entries = [], []
                # 递归读取（真实体系材料按子目录归档），单份文件解析失败时明确报出文件名
                for fn, fp in DataReader.iter_folder(folder):
                    try:
                        payloads.append({"name": fn, "text": DataReader.read_text(fp)})
                    except Exception as exc:
                        return self._send({"error": f"体系文件解析失败：{fn}（{exc}）"}, 400)
                    entries.append((fn, fp))
                if not payloads:
                    return self._send({"error": "文件夹内没有可读取的体系文件（.md/.txt/.docx/.json/.csv/.pdf）"}, 400)
                added = s.step2_add_evidence(token, body["project_id"], payloads)
                p = s.get_project(body["project_id"])
                for (fn, fp), d in zip(entries, p.evidence[-len(added):] if added else []):
                    s.staging_add(token, body["project_id"], 2, fn, src_path=fp,
                                  binding="evidence:" + d.name)
                p = s.step2_submit(token, body["project_id"])
                return self._send({
                    "folder": folder, "added": len(payloads), "total": len(p.evidence),
                    "systems": sum(1 for d in p.evidence if d.kind == "制度"),
                    "records": sum(1 for d in p.evidence if d.kind == "记录"),
                    "state": p.state,
                })
            if path == "/api/step2/submit":
                p = s.step2_submit(token, body["project_id"])
                return self._send({"state": p.state, "evidence": len(p.evidence)})
            if path == "/api/step3/generate":
                r = s.step3_generate(token, body["project_id"], body.get("model"))
                # 第三步导出产物登记为「外部暂存文件」：可在暂存区删除，删除即真删产物
                for kind, v in r["exports"].items():
                    out = v.get("path") if isinstance(v, dict) else v
                    if out and os.path.isfile(out):
                        s.staging_add(token, body["project_id"], 3, os.path.basename(out),
                                      src_path=out, binding="result:" + kind, external=True)
                return self._send({
                    "state": r["project"].state, "stats": r["stats"],
                    "degradations": r["degradations"], "validation": r["validation"],
                    "model": r["model"], "provider": r["provider"],
                    "materials": r["materials"], "outdir": r["outdir"],
                })
            if path == "/api/staging/delete":
                return self._send(s.staging_delete(token, body["project_id"], body.get("file_id")))
            if path == "/api/staging/clear":
                return self._send(s.staging_clear(token, body["project_id"],
                                                  int(body.get("step", 0))))
            return self._send({"error": "not found"}, 404)
        except Exception as exc:
            return self._send({"error": f"{type(exc).__name__}: {exc}"}, 400)

    def log_message(self, fmt, *args):
        pass  # 静默访问日志，便于演示截图


def create_server(host="127.0.0.1", port=8765, system=None):
    handler = type("BoundHandler", (AuditWebHandler,), {"system": system or AuditSystem()})
    return ThreadingHTTPServer((host, port), handler), handler.system
