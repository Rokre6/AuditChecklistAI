# -*- coding: utf-8 -*-
"""账号服务：邮箱注册、密码哈希、验证码、找回账号与重置密码（零第三方依赖）。

设计要点：
  * 密码用标准库 `hashlib.pbkdf2_hmac` + 随机 salt + `hmac.compare_digest` 校验，
    绝不存明文；账号持久化到 JSON，可用 `AUDIT_USER_DB` 指定路径；
  * 验证码为 6 位数字（`secrets` 安全随机），10 分钟有效、最多 5 次尝试、
    60 秒发送间隔，按 (邮箱, 用途) 隔离；
  * 邮件通道可插拔：默认 `ConsoleMailTransport`（演示模式，把验证码回显给界面），
    配置 SMTP 环境变量后自动切到 `SmtpMailTransport` 真发邮件；
  * `AccountService` 为门面类，把「发码 → 校验 → 注册/找回/重置」串成完整流程。
"""

import hashlib
import hmac
import json
import os
import re
import secrets
import smtplib
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from email.message import EmailMessage

from .models import ROLE_AUDITOR

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
PBKDF2_ROUNDS = 120_000
CODE_TTL_SECONDS = 600
CODE_MAX_ATTEMPTS = 5
CODE_RESEND_SECONDS = 60
PURPOSES = ("register", "recover")
PURPOSE_LABEL = {"register": "注册账号", "recover": "找回账号 / 重置密码"}

DEMO_EMAIL = "auditor@demo.local"
DEMO_PASSWORD = "audit123"
DEMO_NAME = "审核员（演示账号）"


class AccountError(ValueError):
    """账号相关可预期的业务错误，由 Web 层转成 400 提示。"""


@dataclass
class Account:
    """一个审核员账号（系统唯一的账号类型）。"""
    email: str
    display_name: str = ""
    role: str = ROLE_AUDITOR
    salt: str = ""
    password_hash: str = ""
    created_at: str = ""
    last_login: str = ""

    def public_view(self):
        """对外视图：绝不包含 salt / password_hash。"""
        return {"email": self.email, "display_name": self.display_name,
                "role": self.role, "created_at": self.created_at,
                "last_login": self.last_login}

    def to_dict(self):
        return asdict(self)


def check_email(email):
    email = (email or "").strip().lower()
    if not EMAIL_RE.match(email):
        raise AccountError("邮箱格式不正确")
    return email


def check_password(password):
    password = password or ""
    if len(password) < 8:
        raise AccountError("密码至少 8 位")
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        raise AccountError("密码需同时包含字母和数字")
    return password


class AccountStore:
    """账号持久化：dict[email, Account] 内存索引 + JSON 落盘。"""

    def __init__(self, path="output/accounts.json", ensure_demo=True):
        self.path = path
        self.accounts = {}
        self._load()
        if ensure_demo and DEMO_EMAIL not in self.accounts:
            self.register(DEMO_EMAIL, DEMO_PASSWORD, DEMO_NAME, skip_checks=False)

    def _load(self):
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.accounts = {d["email"]: Account(**d) for d in data.get("accounts", [])}
        except (json.JSONDecodeError, KeyError, TypeError):
            self.accounts = {}

    def save(self):
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"accounts": [a.to_dict() for a in self.accounts.values()]},
                      f, ensure_ascii=False, indent=2)

    @staticmethod
    def _hash(password, salt_hex):
        return hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), PBKDF2_ROUNDS
        ).hex()

    def make_hash(self, password):
        salt = secrets.token_bytes(16).hex()
        return salt, self._hash(password, salt)

    def verify_password(self, account, password):
        if not account or not account.salt or not account.password_hash:
            return False
        return hmac.compare_digest(self._hash(password, account.salt), account.password_hash)

    def get(self, email):
        return self.accounts.get((email or "").strip().lower())

    def register(self, email, password, display_name="", skip_checks=False):
        email = check_email(email)
        if not skip_checks:
            check_password(password)
        if email in self.accounts:
            raise AccountError("该邮箱已注册，请直接登录或使用找回功能")
        salt, phash = self.make_hash(password)
        acc = Account(email=email, display_name=(display_name or email.split("@")[0]),
                      salt=salt, password_hash=phash,
                      created_at=datetime.now().isoformat(timespec="seconds"))
        self.accounts[email] = acc
        self.save()
        return acc

    def set_password(self, email, password):
        check_password(password)
        acc = self.get(email)
        if not acc:
            raise AccountError("账号不存在")
        acc.salt, acc.password_hash = self.make_hash(password)
        self.save()
        return acc

    def touch_login(self, email):
        acc = self.get(email)
        if acc:
            acc.last_login = datetime.now().isoformat(timespec="seconds")
            self.save()
        return acc


class CodeService:
    """验证码生命周期：签发、限流、过期、尝试次数、一次性消费。"""

    def __init__(self, ttl=CODE_TTL_SECONDS, max_attempts=CODE_MAX_ATTEMPTS):
        self.ttl = ttl
        self.max_attempts = max_attempts
        self._codes = {}          # (email, purpose) -> dict

    def issue(self, email, purpose):
        if purpose not in PURPOSES:
            raise AccountError(f"未知验证码用途：{purpose}")
        key = (email, purpose)
        now = datetime.now()
        old = self._codes.get(key)
        if old and (now - old["issued_at"]).total_seconds() < CODE_RESEND_SECONDS:
            raise AccountError("验证码发送过于频繁，请稍后再试")
        code = f"{secrets.randbelow(1_000_000):06d}"
        self._codes[key] = {"code": code, "issued_at": now,
                            "expires_at": now + timedelta(seconds=self.ttl), "attempts": 0}
        return code

    def verify(self, email, purpose, code, consume=True):
        key = (email, purpose)
        rec = self._codes.get(key)
        if not rec:
            raise AccountError("请先获取验证码")
        if datetime.now() > rec["expires_at"]:
            self._codes.pop(key, None)
            raise AccountError("验证码已过期，请重新获取")
        rec["attempts"] += 1
        if rec["attempts"] > self.max_attempts:
            self._codes.pop(key, None)
            raise AccountError("验证码尝试次数过多，请重新获取")
        if not hmac.compare_digest(str(code or "").strip(), rec["code"]):
            raise AccountError("验证码不正确")
        if consume:
            self._codes.pop(key, None)
        return True


class BaseMailTransport:
    """邮件通道策略基类。"""

    name = "base"

    def send(self, email, subject, body, code=""):
        raise NotImplementedError


class ConsoleMailTransport(BaseMailTransport):
    """演示模式：不真发邮件，把验证码回显给界面（便于无网络/无 SMTP 复现）。"""
    name = "console-demo"

    def send(self, email, subject, body, code=""):
        print(f"[邮件·演示模式] 收件人={email} 主题={subject} 验证码={code}")
        return {"delivered": False, "dev_code": code,
                "message": "演示模式未真实发送邮件，验证码已显示在页面上"}


class SmtpMailTransport(BaseMailTransport):
    """配置 SMTP 后真实发送邮件（标准库 smtplib）。"""
    name = "smtp"

    def __init__(self):
        self.host = os.getenv("AUDIT_SMTP_HOST", "")
        self.port = int(os.getenv("AUDIT_SMTP_PORT", "465"))
        self.user = os.getenv("AUDIT_SMTP_USER", "")
        self.password = os.getenv("AUDIT_SMTP_PASS", "")
        self.sender = os.getenv("AUDIT_SMTP_FROM", self.user)
        self.use_ssl = os.getenv("AUDIT_SMTP_SSL", "1") == "1"

    @property
    def configured(self):
        return bool(self.host and self.user and self.password)

    def send(self, email, subject, body, code=""):
        msg = EmailMessage()
        msg["From"] = self.sender
        msg["To"] = email
        msg["Subject"] = subject
        msg.set_content(body)
        if self.use_ssl:
            server = smtplib.SMTP_SSL(self.host, self.port, timeout=10)
        else:
            server = smtplib.SMTP(self.host, self.port, timeout=10)
            server.starttls()
        with server:
            server.login(self.user, self.password)
            server.send_message(msg)
        return {"delivered": True, "message": "验证码已发送到邮箱"}


def resolve_mail_transport():
    smtp = SmtpMailTransport()
    return smtp if smtp.configured else ConsoleMailTransport()


class AccountService:
    """账号功能门面：发码、注册、登录校验、找回账号、重置密码。"""

    def __init__(self, store=None, codes=None, mail=None):
        self.store = store or AccountStore()
        self.codes = codes or CodeService()
        self.mail = mail or resolve_mail_transport()

    @property
    def mode(self):
        return self.mail.name

    def send_code(self, email, purpose):
        email = check_email(email)
        if purpose not in PURPOSES:
            raise AccountError(f"未知验证码用途：{purpose}")
        exists = self.store.get(email) is not None
        if purpose == "register" and exists:
            raise AccountError("该邮箱已注册，请直接登录")
        if purpose == "recover" and not exists:
            raise AccountError("该邮箱尚未注册")
        code = self.codes.issue(email, purpose)
        label = PURPOSE_LABEL[purpose]
        result = self.mail.send(
            email, f"【审核检查表系统】{label}验证码",
            f"您正在进行「{label}」操作，验证码：{code}\n"
            f"验证码 {CODE_TTL_SECONDS // 60} 分钟内有效，请勿转发他人。",
            code=code,
        )
        return {"email": email, "purpose": purpose, "mode": self.mode, **result}

    def register(self, email, password, display_name, code):
        # 先做业务校验再消费验证码：弱密码/重复邮箱不应白白作废验证码
        email = check_email(email)
        check_password(password)
        if self.store.get(email):
            raise AccountError("该邮箱已注册，请直接登录")
        self.codes.verify(email, "register", code)
        return self.store.register(email, password, display_name)

    def authenticate(self, email, password):
        email = check_email(email)
        acc = self.store.get(email)
        if not acc or not self.store.verify_password(acc, password):
            raise AccountError("邮箱或密码不正确")
        return acc

    def recover_account(self, email, code):
        """找回账号：校验验证码（不消费，便于接着重置密码）并返回账号信息。"""
        email = check_email(email)
        self.codes.verify(email, "recover", code, consume=False)
        acc = self.store.get(email)
        if not acc:
            raise AccountError("账号不存在")
        return {"account": acc.public_view(), "can_reset": True}

    def reset_password(self, email, code, new_password):
        email = check_email(email)
        check_password(new_password)
        if not self.store.get(email):
            raise AccountError("账号不存在")
        self.codes.verify(email, "recover", code)
        return self.store.set_password(email, new_password)
