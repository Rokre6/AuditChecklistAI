# -*- coding: utf-8 -*-
"""Web 应用 API 回归测试（含权限、状态机、ID 唯一性与路径穿越防护）。"""

import base64
import json
import os
import re
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_pdf_reader import CN_TEXT, _chinese_pdf, _image_only_pdf

from auditcheck.accounts import DEMO_EMAIL, DEMO_PASSWORD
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
        cls.tpl_b64 = cls.b64file(TPL)
        cls.a = cls.post("/api/login", {"email": DEMO_EMAIL, "password": DEMO_PASSWORD})[1]["token"]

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
    def b64file(path):
        with open(path, "rb") as f:
            return base64.b64encode(f.read()).decode()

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
        self.assertGreaterEqual(self.project(extra={"token": "invalid-token"})[0], 400)
        self.assertGreaterEqual(self.post("/api/projects", {"token": self.a, "name": "缺模板"})[0], 400)
        # 密码错误返回 401，且不再有角色参数
        st, r = self.post("/api/login", {"email": DEMO_EMAIL, "password": "wrong"})
        self.assertEqual(st, 401)
        self.assertIn("邮箱或密码不正确", r["error"])
        from auditcheck.models import ROLES
        self.assertEqual(ROLES, ("auditor",))   # 企业角色已删除
        st, mode = self.get("/api/auth/mode")
        self.assertEqual(st, 200)
        self.assertIn("demo_account", json.loads(mode))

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
        # 同名模板上传两次，必须落在各自项目的暂存区，互不覆盖
        _, j = self.project("模板隔离", {"template_name": "../../evil.docx"})
        pid = j["project_id"]
        stage1 = os.path.join(self.system.output_dir, "staging", pid, "step1")
        self.assertTrue(any(f.endswith("_evil.docx") for f in os.listdir(stage1)))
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
                                          {"token": self.a, "project_id": pid, "files": []})[0], 400)
        rows = [{"code": c.code, "enabled": True, "requirement": c.requirement}
                for c in self.system.get_project(pid).template.clauses]
        self.assertEqual(self.post("/api/step1/confirm",
                                   {"token": self.a, "project_id": pid, "adjustments": rows})[1]["enabled"], 20)
        self.assertEqual(self.post("/api/step2/submit", {"token": self.a, "project_id": pid})[0], 400)
        files = [{"name": fn, "base64": self.b64file(os.path.join(ROOT, "examples/docs", fn))}
                 for fn in sorted(os.listdir(os.path.join(ROOT, "examples/docs")))]
        self.assertEqual(self.post("/api/step2/evidence",
                                   {"token": self.a, "project_id": pid, "files": files})[1]["total"], 11)
        self.assertEqual(self.post("/api/step2/submit", {"token": self.a, "project_id": pid})[1]["state"], "submitted")
        self.assertGreaterEqual(self.post("/api/step2/submit", {"token": self.a, "project_id": pid})[0], 400)

    def test_08_generate_download_and_guard(self):
        _, j = self.project("完整流程")
        pid = j["project_id"]
        rows = [{"code": c.code, "enabled": True, "requirement": c.requirement}
                for c in self.system.get_project(pid).template.clauses]
        self.post("/api/step1/confirm", {"token": self.a, "project_id": pid, "adjustments": rows})
        files = [{"name": fn, "base64": self.b64file(os.path.join(ROOT, "examples/docs", fn))}
                 for fn in sorted(os.listdir(os.path.join(ROOT, "examples/docs")))]
        self.post("/api/step2/evidence", {"token": self.a, "project_id": pid, "files": files})
        self.post("/api/step2/submit", {"token": self.a, "project_id": pid})
        st, r = self.post("/api/step3/generate", {"token": self.a, "project_id": pid})
        self.assertEqual(st, 200)
        self.assertTrue(r["validation"]["passed"])
        self.assertGreaterEqual(self.post("/api/step3/generate", {"token": self.a, "project_id": pid})[0], 400)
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
        st, r = self.post("/api/step2/folder", {"token": self.a, "project_id": pid, "folder": folder})
        self.assertEqual(st, 200)
        self.assertEqual(r["added"], 11)
        self.assertEqual(r["systems"], 5)
        self.assertEqual(r["records"], 6)
        self.assertEqual(r["state"], "submitted")
        # 已自动提交，重复提交应被状态机拒绝
        self.assertGreaterEqual(self.post("/api/step2/submit", {"token": self.a, "project_id": pid})[0], 400)
        # 非法目录应明确报错
        self.assertGreaterEqual(self.post("/api/step2/folder",
                                          {"token": self.a, "project_id": pid, "folder": "不存在的目录"})[0], 400)


    def test_10_model_selection_api(self):
        """第三步可选模型：/api/models 目录、白名单、未配置密钥时自动降级。"""
        from auditcheck.llm import model_catalog
        st, raw = self.get("/api/models")
        self.assertEqual(st, 200)
        j = json.loads(raw)
        ids = [m["id"] for m in j["models"]]
        for mid in ("deepseek-v4.1-flash", "qwen3.8-flash", "glm-5.3"):
            self.assertIn(mid, ids)
        for old in ("Qwen-3.8-flash", "hy4-flash", "GLM-5.3-flash"):
            self.assertNotIn(old, ids)
        self.assertEqual([m["id"] for m in j["models"] if not m["offline"]],
                         j["recommended"])
        self.assertEqual(j["default"], "rule-based-offline")
        _, pj = self.project("模型选择")
        pid = pj["project_id"]
        rows = [{"code": c.code, "enabled": True, "requirement": c.requirement}
                for c in self.system.get_project(pid).template.clauses]
        self.post("/api/step1/confirm", {"token": self.a, "project_id": pid, "adjustments": rows})
        self.post("/api/step2/folder", {"token": self.a, "project_id": pid,
                                        "folder": os.path.join(ROOT, "examples", "docs")})
        self.assertGreaterEqual(self.post("/api/step3/generate",
                                          {"token": self.a, "project_id": pid, "model": "../../evil"})[0], 400)
        # 旧课程 ID 与百炼推荐名不一致，已从目录移除，同样被白名单拒绝
        self.assertGreaterEqual(self.post("/api/step3/generate",
                                          {"token": self.a, "project_id": pid,
                                           "model": "hy4-flash"})[0], 400)
        st, r = self.post("/api/step3/generate",
                          {"token": self.a, "project_id": pid, "model": "deepseek-v4.1-flash"})
        self.assertEqual(st, 200)
        self.assertEqual(r["model"], "deepseek-v4.1-flash")
        self.assertEqual(r["materials"]["count"], 11)
        if not model_catalog()["endpoint_configured"]:
            self.assertEqual(r["provider"], "rule-based-offline")
            self.assertGreater(len(r["degradations"]), 0)
        st, raw = self.get("/api/project?id=" + urllib.parse.quote(pid))
        st2 = json.loads(raw)
        self.assertEqual(st2["model"], "deepseek-v4.1-flash")
        self.assertEqual(len(st2["materials"]), 11)
        self.assertTrue(st2["evidence_fingerprint"])

    def test_11_generation_uses_selected_folder_materials(self):
        """核心回归：换成自定义体系文件夹后，检查表只能引用该文件夹里的材料原文。"""
        with tempfile.TemporaryDirectory() as folder:
            sys_doc = "ZZ-ITSS-9001 设备巡检管理制度.md"
            rec_doc = "设备巡检台账.md"
            with open(os.path.join(folder, sys_doc), "w", encoding="utf-8") as f:
                f.write("文件编号：ZZ-ITSS-9001  版本：V1.0\n"
                        "本制度规定设备巡检计划编制、巡检执行、缺陷闭环与巡检结果复核要求。\n"
                        "巡检完成率 99.1%（考核要求≥95%），缺陷闭环率 97.4%（考核要求≥90%）。\n"
                        "访谈对象：设备运维部经理周八。\n")
            with open(os.path.join(folder, rec_doc), "w", encoding="utf-8") as f:
                f.write("设备巡检台账（记录文件）\n"
                        "2026 年 5 月共执行巡检 62 次，形成巡检记录 62 份。\n"
                        "巡检问题整改完成率 98.2%（考核要求≥95%）。\n")
            _, pj = self.project("自定义体系文件夹")
            pid = pj["project_id"]
            rows = [{"code": c.code, "enabled": True, "requirement": c.requirement}
                    for c in self.system.get_project(pid).template.clauses]
            self.post("/api/step1/confirm", {"token": self.a, "project_id": pid, "adjustments": rows})
            st, r = self.post("/api/step2/folder",
                              {"token": self.a, "project_id": pid, "folder": folder})
            self.assertEqual(st, 200)
            self.assertEqual(r["added"], 2)
            self.assertEqual(r["systems"], 1)
            self.assertEqual(r["records"], 1)
            st, r = self.post("/api/step3/generate", {"token": self.a, "project_id": pid})
            self.assertEqual(st, 200)
            self.assertTrue(r["validation"]["passed"])
            self.assertEqual(r["materials"]["count"], 2)
            self.assertEqual(r["validation"]["stats"]["materials"], 2)
            self.assertGreater(r["validation"]["stats"]["material_grounding"], 0.5)
            st, raw = self.get("/api/download/json?id=" + urllib.parse.quote(pid))
            self.assertEqual(st, 200)
            data = json.loads(raw)
            text = "".join(it["files_text"] + "".join(it["descriptions"])
                           for it in data["items"])
            cites = set(re.findall(r"《[^》]+》", text))
            self.assertTrue(cites)
            self.assertTrue(cites.issubset({"《ZZ-ITSS-9001 设备巡检管理制度》", "《设备巡检台账》"}))
            self.assertNotIn("EBJ-ITSS", text)
            self.assertNotIn("未见指标未达成情况", text)
            self.assertIn("巡检", text)


    def test_12_account_flow(self):
        """邮箱注册 → 密码登录 → 验证码 → 找回账号 → 重置密码 → 退出登录 全链路。"""
        import uuid
        email = f"web{uuid.uuid4().hex[:8]}@example.com"
        st, mode = self.get("/api/auth/mode")
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(mode)["demo_account"]["email"], DEMO_EMAIL)
        # 非法输入
        self.assertGreaterEqual(self.post("/api/auth/send-code",
                                          {"email": "bad", "purpose": "register"})[0], 400)
        self.assertGreaterEqual(self.post("/api/auth/send-code",
                                          {"email": email, "purpose": "evil"})[0], 400)
        # 注册发码（演示模式回显验证码）
        st, r = self.post("/api/auth/send-code", {"email": email, "purpose": "register"})
        self.assertEqual(st, 200)
        code = r["dev_code"]
        self.assertRegex(code, r"^\d{6}$")
        self.assertGreaterEqual(self.post("/api/auth/register",
                                          {"email": email, "password": "Weak1",
                                           "display_name": "x", "code": code})[0], 400)
        self.assertGreaterEqual(self.post("/api/auth/register",
                                          {"email": email, "password": "Regpass123",
                                           "display_name": "x", "code": "000000"})[0], 400)
        st, r = self.post("/api/auth/register", {"email": email, "password": "Regpass123",
                                                  "display_name": "Web审核员", "code": code})
        self.assertEqual(st, 200)
        new_token = r["token"]
        self.assertEqual(r["email"], email)
        # 注册账号可直接登录并拥有三步全部权限
        st, r = self.post("/api/login", {"email": email, "password": "Regpass123"})
        self.assertEqual(st, 200)
        self.assertGreaterEqual(self.post("/api/projects", {"token": "bad", "name": "x"})[0], 400)
        # 找回账号 + 重置密码
        st, r = self.post("/api/auth/send-code", {"email": email, "purpose": "recover"})
        self.assertEqual(st, 200)
        code2 = r["dev_code"]
        self.assertGreaterEqual(self.post("/api/auth/recover",
                                          {"email": email, "code": "000000"})[0], 400)
        st, r = self.post("/api/auth/recover", {"email": email, "code": code2})
        self.assertEqual(st, 200)
        self.assertEqual(r["account"]["email"], email)
        self.assertTrue(r["can_reset"])
        self.assertNotIn("password_hash", r["account"])
        st, r = self.post("/api/auth/reset", {"email": email, "code": code2,
                                              "password": "Resetpass789"})
        self.assertEqual(st, 200)
        self.assertEqual(self.post("/api/login", {"email": email, "password": "Regpass123"})[0], 401)
        self.assertEqual(self.post("/api/login", {"email": email, "password": "Resetpass789"})[0], 200)
        # 退出登录后会话失效
        self.post("/api/auth/logout", {"token": new_token})
        self.assertGreaterEqual(self.post("/api/step2/evidence",
                                          {"token": new_token, "project_id": "x", "files": []})[0], 400)

    def test_13_pdf_standard_upload(self):
        """第一步可直接上传 PDF 标准，服务端零依赖抽取文本后进入正常三步流程。"""
        pdf = _chinese_pdf()
        st, r = self.post("/api/projects", {
            "token": self.a, "name": "PDF标准项目",
            "template_name": "t.docx", "template_b64": self.tpl_b64,
            "standard_pdf_b64": base64.b64encode(pdf).decode(),
            "standard_pdf_name": "信息技术服务标准.pdf",
        })
        self.assertEqual(st, 200)
        pid = r["project_id"]
        self.assertEqual(r["standard_chars"], len(CN_TEXT))
        self.assertEqual(self.system.get_project(pid).standard_text, CN_TEXT)
        # PDF 标准不影响空白检查表生成与后续三步
        self.assertGreater(r["total"], 0)
        self.assertEqual(self.post("/api/step1/confirm",
                                   {"token": self.a, "project_id": pid})[0], 200)
        st, r2 = self.post("/api/step2/folder", {"token": self.a, "project_id": pid,
                                                 "folder": os.path.join(ROOT, "examples", "docs")})
        self.assertEqual(st, 200)
        self.assertEqual(r2["state"], "submitted")
        st, r3 = self.post("/api/step3/generate",
                           {"token": self.a, "project_id": pid, "model": "rule-based-offline"})
        self.assertEqual(st, 200)
        self.assertEqual(r3["provider"], "rule-based-offline")

    def test_14_pdf_standard_rejections(self):
        """加密/扫描件/非法扩展名/伪造 PDF 均返回 400，不把乱码写入标准文本。"""
        base = {"token": self.a, "name": "PDF错误用例", "template_name": "t.docx",
                "template_b64": self.tpl_b64}
        st, r = self.post("/api/projects", dict(base,
                          standard_pdf_b64=base64.b64encode(_image_only_pdf()).decode(),
                          standard_pdf_name="scan.pdf"))
        self.assertEqual(st, 400)
        self.assertIn("PDF 解析失败", r["error"])
        st, r = self.post("/api/projects", dict(base,
                          standard_pdf_b64=base64.b64encode(b"not a pdf").decode(),
                          standard_pdf_name="fake.pdf"))
        self.assertEqual(st, 400)
        st, r = self.post("/api/projects", dict(base,
                          standard_pdf_b64=base64.b64encode(_chinese_pdf()).decode(),
                          standard_pdf_name="standard.txt"))
        self.assertEqual(st, 400)
        self.assertIn(".pdf", r["error"])

    def test_15_folder_import_with_pdf_evidence(self):
        """第二步体系文件夹含 PDF 材料时也能被服务端直接读取。"""
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "巡检记录.md"), "w", encoding="utf-8") as f:
                f.write("2026年3月完成设备巡检，结论合格，巡检人张三。")
            with open(os.path.join(tmp, "运维服务能力管理制度.pdf"), "wb") as f:
                f.write(_chinese_pdf())
            st, r = self.project("文件夹PDF材料")
            self.assertEqual(st, 200)
            pid = r["project_id"]
            self.post("/api/step1/confirm", {"token": self.a, "project_id": pid})
            st, r2 = self.post("/api/step2/folder",
                               {"token": self.a, "project_id": pid, "folder": tmp})
            self.assertEqual(st, 200)
            self.assertEqual(r2["added"], 2)
            self.assertTrue(any(d.text == CN_TEXT for d in self.system.get_project(pid).evidence))


    def _staging(self, step=None):
        q = "/api/staging?project_id=" + urllib.parse.quote(getattr(self, "pid", "") or "") + \
            "&token=" + urllib.parse.quote(self.a)
        if step:
            q += "&step=" + str(step)
        return self.get(q)

    def test_16_staging_files_per_step(self):
        """三步都有暂存文件：①标准+模板 ②体系材料 ③导出产物。"""
        st, r = self.project("暂存文件三步")
        self.assertEqual(st, 200)
        self.pid = r["project_id"]
        st, raw = self._staging(1)
        self.assertEqual(st, 200)
        files = json.loads(raw)["files"]
        self.assertEqual(len(files), 2)
        self.assertEqual({f["binding"] for f in files}, {"template", "standard"})
        self.assertTrue(all(f["exists"] for f in files))
        # 删除标准暂存文件会同步清空项目标准文本
        std = next(f for f in files if f["binding"] == "standard")
        st, r2 = self.post("/api/staging/delete",
                           {"token": self.a, "project_id": self.pid, "file_id": std["id"]})
        self.assertEqual(st, 200)
        self.assertEqual(r2["standard_chars"], 0)
        self.assertEqual(self.system.get_project(self.pid).standard_text, "")
        st, raw = self._staging(1)
        self.assertEqual(len(json.loads(raw)["files"]), 1)
        # 第二步与第三步
        self.post("/api/step1/confirm", {"token": self.a, "project_id": self.pid})
        self.post("/api/step2/folder", {"token": self.a, "project_id": self.pid,
                                        "folder": os.path.join(ROOT, "examples", "docs")})
        st, raw = self._staging(2)
        self.assertEqual(len(json.loads(raw)["files"]), 11)
        self.assertEqual(self.post("/api/step3/generate",
                                   {"token": self.a, "project_id": self.pid})[0], 200)
        st, raw = self._staging(3)
        self.assertEqual(len(json.loads(raw)["files"]), 4)

    def test_17_staging_delete_guard(self):
        """模板在空白表生成后锁定；标准文本随时可删；非法 file_id 被拒。"""
        _, r = self.project("暂存删除守卫")
        pid = r["project_id"]
        files = json.loads(self.get("/api/staging?project_id=" + urllib.parse.quote(pid) + "&step=1&token=" +
                                    urllib.parse.quote(self.a))[1])["files"]
        tpl = next(f for f in files if f["binding"] == "template")
        self.post("/api/step1/confirm", {"token": self.a, "project_id": pid})
        st, r2 = self.post("/api/staging/delete",
                           {"token": self.a, "project_id": pid, "file_id": tpl["id"]})
        self.assertEqual(st, 400)
        self.assertIn("锁定", r2["error"])
        self.assertGreaterEqual(self.post("/api/staging/delete",
                                          {"token": self.a, "project_id": pid,
                                           "file_id": "deadbeef"})[0], 400)
        std = next(f for f in files if f["binding"] == "standard")
        st, _ = self.post("/api/staging/delete",
                          {"token": self.a, "project_id": pid, "file_id": std["id"]})
        self.assertEqual(st, 200)
        # 无效 token 不能删
        self.assertGreaterEqual(self.post("/api/staging/delete",
                                          {"token": "bad", "project_id": pid,
                                           "file_id": tpl["id"]})[0], 400)

    def test_18_staging_step2_delete_rewinds_state(self):
        """已提交状态下删材料会回退到 confirmed 并要求重新提交；清空本步同理。"""
        _, r = self.project("暂存材料删除")
        pid = r["project_id"]
        self.post("/api/step1/confirm", {"token": self.a, "project_id": pid})
        self.post("/api/step2/folder", {"token": self.a, "project_id": pid,
                                        "folder": os.path.join(ROOT, "examples", "docs")})
        self.assertEqual(self.system.get_project(pid).state, "submitted")
        files = json.loads(self.get("/api/staging?project_id=" + urllib.parse.quote(pid) + "&step=2&token=" +
                                    urllib.parse.quote(self.a))[1])["files"]
        st, r2 = self.post("/api/staging/delete",
                           {"token": self.a, "project_id": pid, "file_id": files[0]["id"]})
        self.assertEqual(st, 200)
        self.assertEqual(r2["state"], "confirmed")
        self.assertEqual(r2["evidence"], 10)
        self.assertEqual(self.post("/api/step2/submit",
                                   {"token": self.a, "project_id": pid})[0], 200)
        st, r3 = self.post("/api/staging/clear", {"token": self.a, "project_id": pid, "step": 2})
        self.assertEqual(st, 200)
        self.assertEqual(r3["removed"], 10)
        self.assertEqual(r3["evidence"], 0)
        self.assertEqual(self.system.get_project(pid).state, "confirmed")
        self.assertGreaterEqual(self.post("/api/step3/generate",
                                          {"token": self.a, "project_id": pid})[0], 400)

    def test_19_staging_step3_delete_product(self):
        """第三步暂存文件是产物本身：删除后对应下载接口返回 404。"""
        _, r = self.project("暂存产物删除")
        pid = r["project_id"]
        self.post("/api/step1/confirm", {"token": self.a, "project_id": pid})
        self.post("/api/step2/folder", {"token": self.a, "project_id": pid,
                                        "folder": os.path.join(ROOT, "examples", "docs")})
        self.post("/api/step3/generate", {"token": self.a, "project_id": pid})
        files = json.loads(self.get("/api/staging?project_id=" + urllib.parse.quote(pid) + "&step=3&token=" +
                                    urllib.parse.quote(self.a))[1])["files"]
        js = next(f for f in files if f["binding"] == "result:json")
        self.assertEqual(self.get("/api/download/json?id=" + urllib.parse.quote(pid))[0], 200)
        self.assertEqual(self.post("/api/staging/delete",
                                   {"token": self.a, "project_id": pid, "file_id": js["id"]})[0], 200)
        self.assertEqual(self.get("/api/download/json?id=" + urllib.parse.quote(pid))[0], 404)


    def test_20_nested_folder_import_api(self):
        """真实归档结构：/api/step2/folder 必须递归读取子目录并识别制度文件。"""
        _, r = self.project("子目录归档导入")
        pid = r["project_id"]
        self.post("/api/step1/confirm", {"token": self.a, "project_id": pid})
        with tempfile.TemporaryDirectory() as folder:
            for rel, text in (
                ("3-能力管理/Aero-Top{ITSS-0301} 运维服务能力管理制度.md",
                 "文件编号：ITSS-0301\n本制度规定能力管理计划的编制与考核要求。\n"
                 "能力指标完成率 96.2%（考核要求≥95%）。\n访谈对象：能力管理部经理张三。\n"),
                ("3-能力管理/2026年度运维服务能力管理计划.md",
                 "2026年度运维服务能力管理计划明确人员、资源、技术、过程四要素目标。\n"),
                ("~$临时锁文件.md", "不应导入"),
            ):
                path = os.path.join(folder, rel)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
            st, j = self.post("/api/step2/folder",
                              {"token": self.a, "project_id": pid, "folder": folder})
            self.assertEqual(st, 200, j)
            self.assertEqual(j["added"], 2)
            self.assertEqual(j["systems"], 1)
            self.assertEqual(j["records"], 1)
            self.assertEqual(j["state"], "submitted")
            files = json.loads(self.get("/api/staging?project_id=" + urllib.parse.quote(pid) +
                                        "&step=2&token=" + urllib.parse.quote(self.a))[1])["files"]
            self.assertEqual(len(files), 2)
            st, j2 = self.post("/api/step3/generate", {"token": self.a, "project_id": pid})
            self.assertEqual(st, 200, j2)
            self.assertTrue(j2["validation"]["passed"], j2["validation"]["hard"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
