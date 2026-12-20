# -*- coding: utf-8 -*-
"""账号与权限：两类用户（审核员 / 企业），演示用内置账号，接口预留外部认证扩展。"""

from .models import ROLE_AUDITOR, ROLE_ENTERPRISE, User

DEFAULT_USERS = {
    "auditor": User("auditor", ROLE_AUDITOR, "审核员"),
    "company": User("company", ROLE_ENTERPRISE, "企业用户"),
}


class AuthManager:
    """管理登录会话；会话用 dict 保存（session_id -> User），O(1) 查找。"""

    def __init__(self, users=None):
        self.users = dict(users or DEFAULT_USERS)
        self.sessions = {}

    def login(self, username, role=None):
        user = self.users.get(username)
        if user is None:
            # 演示环境允许同名自动注册，正式环境应改为查库
            if role not in (ROLE_AUDITOR, ROLE_ENTERPRISE):
                return None
            user = User(username, role)
            self.users[username] = user
        if role and user.role != role:
            return None
        token = f"sess-{username}-{len(self.sessions) + 1}"
        self.sessions[token] = user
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
