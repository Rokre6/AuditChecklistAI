# -*- coding: utf-8 -*-
"""账号功能单元测试：邮箱注册、密码哈希、验证码、找回账号、重置密码、会话。"""

import os
import sys
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from auditcheck.accounts import (AccountError, AccountService, AccountStore, CodeService,
                                 ConsoleMailTransport, DEMO_EMAIL, DEMO_PASSWORD,
                                 check_email, check_password)
from auditcheck.auth import AuthManager
from auditcheck.models import ROLE_AUDITOR


def new_email():
    return f"qa{uuid.uuid4().hex[:8]}@example.com"


class TestValidation(unittest.TestCase):
    def test_email_format(self):
        self.assertEqual(check_email(" Auditor@Example.COM "), "auditor@example.com")
        for bad in ("", "abc", "a@b", "a@b.c", "a b@c.com"):
            with self.assertRaises(AccountError):
                check_email(bad)

    def test_password_strength(self):
        self.assertEqual(check_password("audit123"), "audit123")
        for bad in ("", "abc123", "abcdefgh", "12345678"):
            with self.assertRaises(AccountError):
                check_password(bad)


class TestAccountStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "accounts.json")
        self.store = AccountStore(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_demo_account_and_hash(self):
        acc = self.store.get(DEMO_EMAIL)
        self.assertIsNotNone(acc)
        self.assertEqual(acc.role, ROLE_AUDITOR)
        self.assertNotEqual(acc.password_hash, DEMO_PASSWORD)   # 绝不存明文
        self.assertTrue(self.store.verify_password(acc, DEMO_PASSWORD))
        self.assertFalse(self.store.verify_password(acc, "wrong"))
        self.assertNotIn("password_hash", acc.public_view())
        self.assertNotIn("salt", acc.public_view())

    def test_register_and_duplicate(self):
        email = new_email()
        acc = self.store.register(email, "Newpass123", "张审核")
        self.assertEqual(acc.email, email)
        self.assertEqual(acc.display_name, "张审核")
        with self.assertRaises(AccountError):
            self.store.register(email, "Newpass123")

    def test_register_validates(self):
        with self.assertRaises(AccountError):
            self.store.register("not-an-email", "Newpass123")
        with self.assertRaises(AccountError):
            self.store.register(new_email(), "weak")

    def test_set_password_invalidates_old(self):
        email = new_email()
        self.store.register(email, "Oldpass123")
        self.store.set_password(email, "Brandnew456")
        acc = self.store.get(email)
        self.assertFalse(self.store.verify_password(acc, "Oldpass123"))
        self.assertTrue(self.store.verify_password(acc, "Brandnew456"))

    def test_persistence_roundtrip(self):
        email = new_email()
        self.store.register(email, "Persist123")
        fresh = AccountStore(self.path)
        self.assertTrue(fresh.verify_password(fresh.get(email), "Persist123"))


class TestCodeService(unittest.TestCase):
    def setUp(self):
        self.c = CodeService()
        self.email = new_email()

    def test_code_format_and_verify(self):
        code = self.c.issue(self.email, "register")
        self.assertRegex(code, r"^\d{6}$")
        self.assertTrue(self.c.verify(self.email, "register", code, consume=False))
        self.assertTrue(self.c.verify(self.email, "register", code))
        with self.assertRaises(AccountError):
            self.c.verify(self.email, "register", code)     # 一次性消费

    def test_wrong_code_and_attempts(self):
        code = self.c.issue(self.email, "register")
        for _ in range(5):
            with self.assertRaises(AccountError):
                self.c.verify(self.email, "register", "000000")
        with self.assertRaises(AccountError):
            self.c.verify(self.email, "register", code)     # 次数用尽后作废

    def test_expiry(self):
        code = self.c.issue(self.email, "register")
        rec = self.c._codes[(self.email, "register")]
        rec["expires_at"] = datetime.now() - timedelta(seconds=1)
        with self.assertRaises(AccountError):
            self.c.verify(self.email, "register", code)

    def test_resend_limit_and_unknown_purpose(self):
        self.c.issue(self.email, "register")
        with self.assertRaises(AccountError):
            self.c.issue(self.email, "register")
        with self.assertRaises(AccountError):
            self.c.issue(self.email, "evil")


class TestAccountService(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.svc = AccountService(AccountStore(os.path.join(self.tmp.name, "a.json")),
                                  CodeService(), ConsoleMailTransport())

    def tearDown(self):
        self.tmp.cleanup()

    def _issue(self, email, purpose):
        return self.svc.send_code(email, purpose)["dev_code"]

    def test_full_register_flow(self):
        email = new_email()
        code = self._issue(email, "register")
        acc = self.svc.register(email, "Regpass123", "李审核", code)
        self.assertEqual(acc.email, email)
        self.assertEqual(self.svc.authenticate(email, "Regpass123").email, email)
        with self.assertRaises(AccountError):
            self.svc.authenticate(email, "bad")

    def test_register_requires_valid_code(self):
        email = new_email()
        self._issue(email, "register")
        with self.assertRaises(AccountError):
            self.svc.register(email, "Regpass123", "李审核", "000000")
        with self.assertRaises(AccountError):
            self.svc.send_code(email, "register")   # 限流也生效

    def test_purpose_rules(self):
        with self.assertRaises(AccountError):
            self.svc.send_code(new_email(), "recover")       # 未注册不能找回
        with self.assertRaises(AccountError):
            self.svc.send_code(DEMO_EMAIL, "register")       # 已注册不能重复注册
        with self.assertRaises(AccountError):
            self.svc.send_code(DEMO_EMAIL, "evil")

    def test_recover_then_reset(self):
        code = self._issue(DEMO_EMAIL, "recover")
        info = self.svc.recover_account(DEMO_EMAIL, code)
        self.assertEqual(info["account"]["email"], DEMO_EMAIL)
        self.assertTrue(info["can_reset"])
        self.assertNotIn("password_hash", info["account"])
        # recover 不消费验证码，可继续重置密码
        self.svc.reset_password(DEMO_EMAIL, code, "Resetpass789")
        self.assertTrue(self.svc.store.verify_password(self.svc.store.get(DEMO_EMAIL), "Resetpass789"))
        with self.assertRaises(AccountError):
            self.svc.recover_account(DEMO_EMAIL, code)       # 已被消费

    def test_reset_rejects_weak_password(self):
        code = self._issue(DEMO_EMAIL, "recover")
        with self.assertRaises(AccountError):
            self.svc.reset_password(DEMO_EMAIL, code, "weak")


class TestAuthManager(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.auth = AuthManager(AccountService(AccountStore(os.path.join(self.tmp.name, "a.json")),
                                               CodeService(), ConsoleMailTransport()))

    def tearDown(self):
        self.tmp.cleanup()

    def test_login_logout_and_token(self):
        r = self.auth.login(DEMO_EMAIL, DEMO_PASSWORD)
        self.assertTrue(r["token"].startswith("sess-"))
        self.assertEqual(r["user"].role, ROLE_AUDITOR)
        self.assertIsNotNone(self.auth.require(r["token"], "upload_evidence"))
        r2 = self.auth.login(DEMO_EMAIL, DEMO_PASSWORD)
        self.assertNotEqual(r["token"], r2["token"])         # 安全随机，不复用
        self.auth.logout(r["token"])
        self.assertIsNone(self.auth.require(r["token"], "generate"))

    def test_wrong_password(self):
        with self.assertRaises(AccountError):
            self.auth.login(DEMO_EMAIL, "bad")


if __name__ == "__main__":
    unittest.main(verbosity=2)
