# -*- coding: utf-8 -*-
"""认证与会话：邮箱 + 密码登录，安全随机 token 会话（dict 保存，O(1) 查找）。

账号的注册、密码哈希、验证码、找回与重置由 `AccountService` 提供；
本类只负责「校验凭据 → 签发会话 → 权限守卫」，职责分离。
"""

import secrets

from .accounts import AccountService
from .models import ROLE_AUDITOR, User


class AuthManager:
    def __init__(self, accounts: AccountService = None):
        self.accounts = accounts or AccountService()
        self.sessions = {}

    def login(self, email, password):
        acc = self.accounts.authenticate(email, password)
        user = User(acc.email, ROLE_AUDITOR, acc.display_name)
        token = "sess-" + secrets.token_urlsafe(24)
        self.sessions[token] = user
        self.accounts.store.touch_login(acc.email)
        return {"token": token, "user": user}

    def current(self, token):
        return self.sessions.get(token)

    def require(self, token, action):
        """返回有权限的 User，无权限或会话失效返回 None。"""
        user = self.current(token)
        if user and user.can(action):
            return user
        return None

    def logout(self, token):
        return self.sessions.pop(token, None)
