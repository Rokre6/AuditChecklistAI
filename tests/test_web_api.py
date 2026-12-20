# -*- coding: utf-8 -*-
"""Web 应用 API 回归测试（含权限、状态机、ID 唯一性与路径穿越防护）。"""

import base64
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from auditcheck.web import create_server
from auditcheck.workflow import AuditSystem
from auditcheck.web import _valid_pid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TPL = os.path.join(ROOT, "templates", "ITSS检查表(能力、质量、应急、交付、技术）.docx")


class TestWebAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        system = AuditSystem(storage_dir=os.path.join(cls.tmp.name, "projects"),
                             output_dir=os.path.join(cls.tmp.name, "output"))
        cls.system = system
        cls.srv, _ = create_server("127.0.0.1", 0, system)
        cls.port = cls.srv.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.thread.start()
        cls.tpl_b64 = base64.b64encode(open(TPL, "rb").read()).decode()
        cls.a = cls.post("/api/login", {"username": "auditor", "role": "auditor"})[1]["token"]
        cls.e = cls.post("/api/login", {"username": "company", "role": "enterprise"})[1]["token"]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.tmp.cleanup()

    @classmethod
    def post(cls, path, body):
        data = json.dumps(body).encode("utf-8")
        r = urllib.request.Request(cls.base + path, data=data,
                                   headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(r, timeout=30) as resp:
                return resp.status, cls.parse(resp)
        except urllib.error.HTTPError as ex:
            return ex.code, cls.parse(ex)

    @staticmethod
    def parse(resp):
        raw = resp.read()
        ct = resp.headers.get("Content-Type", "")
        return json.loads(raw) if "json" in ct else raw

    def project(self, name="测试项目", extra=None):
        body = {"token": self.a, "name": name, "standard_text": "标准",
                "template_name": "t.docx", "template_b64": self.tpl_b64}
        body.update(extra or {})
        return self.post("/api/projects", body)

    def test_01_index(self):
        with urllib.request.urlopen(self.base + "/") as r:
            page = r.read().decode("utf-8")
        self.assertEqual(r.status, 200)
        self.assertIn("管理体系审核检查表辅助生成系统", page)
        self.assertIn("confirmBlank", page)

    def test_02_permission(self):
        self.assertGreaterEqual(self.post("/api/projects", {"name": "x"})[0], 400)
        self.assertGreaterEqual(self.project(extra={"token": self.e})[0], 400)
        self.assertGreaterEqual(self.post("/api/projects", {"token": self.a, "name": "缺模板"})[0], 400)

    def test_03_unique_project_id(self):
        _, j1 = self.project("同名同秒")
        _, j2 = self.project("同名同秒")
        self.assertNotEqual(j1["project_id"], j2["project_id"])
        self.assertTrue(_valid_pid(j1["project_id"]))

    def test_04_xss_escaped(self):
        _, j = self.project("<img src=x onerror=alert(1)>\"quote")
        self.assertNotIn("<img src=x", j["blank_html"])
        self.assertNotIn("onerror=alert", j["blank_html"])

    def test_05_template_isolation(self):
        # 同名模板上传两次，必须落在各自项目目录，互不覆盖
        _, j = self.project("模板隔离", {"template_name": "../../evil.docx"})
        pid = j["project_id"]
        self.assertTrue(os.path.exists(os.path.join(self.system.output_dir, "uploads", pid, "evil.docx")))
        self.assertFalse(os.path.exists(os.path.join(ROOT, "evil.docx")))
        self.assertGreaterEqual(self.project("非法模板", {"template_name": "a.txt"})[0], 400)

    def get(self, path):
        try:
            with urllib.request.urlopen(self.base + path, timeout=30) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as ex:
            return ex.code, ex.read()

    def test_06_pid_whitelist(self):
        self.assertFalse(_valid_pid("../.."))
        self.assertFalse(_valid_pid("P123_abc/../../etc"))
        self.assertGreaterEqual(self.get("/api/project?id=" + urllib.parse.quote("../.."))[0], 400)
        self.assertGreaterEqual(self.get("/api/download/html?id=" + urllib.parse.quote("../.."))[0], 400)

    def test_07_state_machine_errors(self):
        _, j = self.project("状态机")
        pid = j["project_id"]
        self.assertGreaterEqual(self.post("/api/step2/evidence",
                                          {"token": self.e, "project_id": pid, "files": []})[0], 400)
        rows = [{"code": c.code, "enabled": True, "requirement": c.requirement}
                for c in self.system.get_project(pid).template.clauses]
        self.assertEqual(self.post("/api/step1/confirm",
                                   {"token": self.a, "project_id": pid, "adjustments": rows})[1]["enabled"], 20)
        self.assertEqual(self.post("/api/step2/submit", {"token": self.e, "project_id": pid})[0], 400)
        files = [{"name": fn, "base64": base64.b64encode(
            open(os.path.join(ROOT, "examples/docs", fn), "rb").read()).decode()}
                 for fn in sorted(os.listdir(os.path.join(ROOT, "examples/docs")))]
        self.assertEqual(self.post("/api/step2/evidence",
                                   {"token": self.e, "project_id": pid, "files": files})[1]["total"], 11)
        self.assertEqual(self.post("/api/step2/submit", {"token": self.e, "project_id": pid})[1]["state"], "submitted")
        self.assertGreaterEqual(self.post("/api/step2/submit", {"token": self.e, "project_id": pid})[0], 400)

    def test_08_generate_download_and_guard(self):
        _, j = self.project("完整流程")
        pid = j["project_id"]
        rows = [{"code": c.code, "enabled": True, "requirement": c.requirement}
                for c in self.system.get_project(pid).template.clauses]
        self.post("/api/step1/confirm", {"token": self.a, "project_id": pid, "adjustments": rows})
        files = [{"name": fn, "base64": base64.b64encode(
            open(os.path.join(ROOT, "examples/docs", fn), "rb").read()).decode()}
                 for fn in sorted(os.listdir(os.path.join(ROOT, "examples/docs")))]
        self.post("/api/step2/evidence", {"token": self.e, "project_id": pid, "files": files})
        self.post("/api/step2/submit", {"token": self.e, "project_id": pid})
        st, r = self.post("/api/step3/generate", {"token": self.e, "project_id": pid})
        self.assertEqual(st, 200)
        self.assertTrue(r["validation"]["passed"])
        self.assertGreaterEqual(self.post("/api/step3/generate", {"token": self.e, "project_id": pid})[0], 400)
        q = "?id=" + urllib.parse.quote(pid)
        for kind in ("html", "json", "report", "docx"):
            with urllib.request.urlopen(self.base + "/api/download/" + kind + q) as resp:
                self.assertEqual(resp.status, 200)
                self.assertGreater(len(resp.read()), 0)
        self.assertGreaterEqual(self.get("/api/download/nope" + q)[0], 400)
        st, raw = self.get("/api/project" + q)
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw)["state"], "completed")


    def test_09_folder_import(self):
        """企业选择本机体系文件夹：服务端直接读取并自动提交，无需逐个上传。"""
        _, j = self.project("文件夹导入")
        pid = j["project_id"]
        rows = [{"code": c.code, "enabled": True, "requirement": c.requirement}
                for c in self.system.get_project(pid).template.clauses]
        self.post("/api/step1/confirm", {"token": self.a, "project_id": pid, "adjustments": rows})
        folder = os.path.join(ROOT, "examples", "docs")
        st, r = self.post("/api/step2/folder", {"token": self.e, "project_id": pid, "folder": folder})
        self.assertEqual(st, 200)
        self.assertEqual(r["added"], 11)
        self.assertEqual(r["systems"], 5)
        self.assertEqual(r["records"], 6)
        self.assertEqual(r["state"], "submitted")
        # 已自动提交，重复提交应被状态机拒绝
        self.assertGreaterEqual(self.post("/api/step2/submit", {"token": self.e, "project_id": pid})[0], 400)
        # 非法目录应明确报错
        self.assertGreaterEqual(self.post("/api/step2/folder",
                                          {"token": self.e, "project_id": pid, "folder": "不存在的目录"})[0], 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)
