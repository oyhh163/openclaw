#!/usr/bin/env python3
"""
Patch script: Add comprehensive account logging to all actions.
Run on remote server: python3 patch_account_logs.py
"""

import re
import os
import json

SERVER_PY = "/root/.openclaw/workspace/centers/server.py"
CENTER_PY = "/root/.openclaw/workspace/centers/intent/center.py"
ACCOUNT_CENTER_PY = "/root/.openclaw/workspace/centers/accounts/center.py"
ACCOUNT_LOG_HTML = "/root/.openclaw/workspace/centers/账号日志.html"

def patch_server_py():
    """Patch server.py to add logging to auth operations."""
    print("Step 1: Patching server.py for auth logging...")
    with open(SERVER_PY, "r", encoding="utf-8") as f:
        content = f.read()

    # 1a. Add logging after successful login
    old = '                if token:\n                    result = {"success": True, "token": token}\n                else:\n                    status_code = 401\n                    result = {"success": False, "error": "用户名或密码错误"}'
    new = '''                if token:
                    result = {"success": True, "token": token}
                    # Log login
                    try:
                        self._ac.record_operation("_system", "user_login", count=1, details={
                            "username": username,
                            "status": "ok",
                            "ip": self.client_address[0] if self.client_address else "",
                        })
                    except Exception:
                        pass
                else:
                    status_code = 401
                    result = {"success": False, "error": "用户名或密码错误"}
                    # Log failed login
                    try:
                        self._ac.record_operation("_system", "user_login", count=1, details={
                            "username": username,
                            "status": "failed",
                            "error": "用户名或密码错误",
                            "ip": self.client_address[0] if self.client_address else "",
                        })
                    except Exception:
                        pass'''
    content = content.replace(old, new)

    # 1b. Add logging for logout
    old = '            elif path == "/api/auth/logout":\n                result = {"success": True}'
    new = '''            elif path == "/api/auth/logout":
                result = {"success": True}
                # Log logout
                try:
                    user = self._check_auth()
                    if user:
                        self._ac.record_operation("_system", "user_logout", count=1, details={
                            "username": user.get("username", ""),
                            "status": "ok",
                        })
                except Exception:
                    pass'''
    content = content.replace(old, new)

    # 1c. Add logging for password change
    old = '                    ok, msg = change_password(user["username"], old_password, new_password)\n                    if ok:\n                        result = {"success": True, "message": msg}\n                    else:\n                        status_code = 400\n                        result = {"success": False, "error": msg}'
    new = '''                    ok, msg = change_password(user["username"], old_password, new_password)
                    if ok:
                        result = {"success": True, "message": msg}
                        # Log password change
                        try:
                            self._ac.record_operation("_system", "password_change", count=1, details={
                                "username": user.get("username", ""),
                                "status": "ok",
                            })
                        except Exception:
                            pass
                    else:
                        status_code = 400
                        result = {"success": False, "error": msg}'''
    content = content.replace(old, new)

    with open(SERVER_PY, "w", encoding="utf-8") as f:
        f.write(content)
    print("  Done server.py patched for auth logging")


def patch_intent_center():
    """Patch intent/center.py to add logging to campaign operations."""
    print("Step 2: Patching intent/center.py for intent logging...")
    with open(CENTER_PY, "r", encoding="utf-8") as f:
        content = f.read()

    # Add logging import at the top
    if "from centers.accounts.center import get_account_center" not in content:
        old_import = "import uuid"
        new_import = "import uuid\nfrom centers.accounts.center import get_account_center"
        content = content.replace(old_import, new_import)

    # 2a. Add logging after add_campaign
    old = '        return {"success": True, "campaign": campaign}'
    new = '''        # Log campaign creation
        try:
            _ac = get_account_center()
            _ac.record_operation("_system", "campaign_create", count=1, details={
                "campaign_id": cid,
                "campaign_name": name,
                "owner_id": effective_owner_id,
                "vocab_id": vocab_id,
                "platforms": ",".join(platforms),
                "status": "ok",
            })
        except Exception:
            pass
        return {"success": True, "campaign": campaign}'''
    content = content.replace(old, new, 1)

    with open(CENTER_PY, "w", encoding="utf-8") as f:
        f.write(content)
    print("  Done intent/center.py patched for intent logging")


def patch_account_center():
    """Add _system platform support and new operation type labels to AccountCenter."""
    print("Step 3: Patching accounts/center.py for system log types...")
    with open(ACCOUNT_CENTER_PY, "r", encoding="utf-8") as f:
        content = f.read()

    # Add new TASK_TYPE_LABELS for system-level operations
    old = '''    TASK_TYPE_LABELS = {
        "comment": "💬 评论",
        "reply": "↩️ 拉取通知",
        "reply_comment": "💬 回复评论",
        "reply_dm": "✉️ 回复私信",
        "search": "🔍 搜索",
        "like": "👍 点赞",
        "collect": "⭐ 收藏",
        "follow": "👤 关注",
        "page_view": "👁️ 浏览",
        "publish": "📝 发表",
    }'''
    new = '''    TASK_TYPE_LABELS = {
        "comment": "💬 评论",
        "reply": "↩️ 拉取通知",
        "reply_comment": "💬 回复评论",
        "reply_dm": "✉️ 回复私信",
        "search": "🔍 搜索",
        "like": "👍 点赞",
        "collect": "⭐ 收藏",
        "follow": "👤 关注",
        "page_view": "👁️ 浏览",
        "publish": "📝 发表",
        "user_login": "🔑 用户登录",
        "user_logout": "🚪 用户登出",
        "user_register": "📝 用户注册",
        "user_create": "👤 创建用户",
        "user_update": "✏️ 修改用户",
        "user_delete": "🗑️ 删除用户",
        "user_freeze": "❄️ 冻结用户",
        "user_unfreeze": "🔥 解冻用户",
        "password_change": "🔐 修改密码",
        "campaign_create": "🎯 创建意向项目",
        "campaign_update": "✏️ 修改意向项目",
        "campaign_delete": "🗑️ 删除意向项目",
        "vocab_generate": "📚 词库生成",
        "intent_scan": "🔍 意向扫描",
        "page_view_general": "👁️ 页面浏览",
        "content_generations": "📝 内容生成",
    }'''
    content = content.replace(old, new)

    # Ensure _system platform exists in ensure_platform
    old = '''    def ensure_platform(self, platform):
        """确保平台存在初始状态"""
        self.load_platform(platform)
        if platform not in self._states:
            self._states[platform] = {"accounts": {}}
        if "accounts" not in self._states[platform]:
            self._states[platform]["accounts"] = {}'''
    new = '''    def ensure_platform(self, platform):
        """确保平台存在初始状态"""
        if platform == "_system":
            if platform not in self._states:
                self._states[platform] = {"accounts": {}}
            if "accounts" not in self._states[platform]:
                self._states[platform]["accounts"] = {}
            return
        self.load_platform(platform)
        if platform not in self._states:
            self._states[platform] = {"accounts": {}}
        if "accounts" not in self._states[platform]:
            self._states[platform]["accounts"] = {}'''
    content = content.replace(old, new)

    with open(ACCOUNT_CENTER_PY, "w", encoding="utf-8") as f:
        f.write(content)
    print("  Done accounts/center.py patched for system log types")


def patch_frontend():
    """Patch the account log HTML to add new operation type filters."""
    print("Step 4: Patching 账号日志.html for new operation types...")
    with open(ACCOUNT_LOG_HTML, "r", encoding="utf-8") as f:
        content = f.read()

    # Add new option values to the filter dropdown
    old = '      <option value="content_generations">📝 内容生成</option>\n    </select>'
    new = '''      <option value="content_generations">📝 内容生成</option>
      <option value="user_login">🔑 用户登录</option>
      <option value="user_logout">🚪 用户登出</option>
      <option value="user_create">👤 创建用户</option>
      <option value="user_update">✏️ 修改用户</option>
      <option value="user_delete">🗑️ 删除用户</option>
      <option value="user_freeze">❄️ 冻结用户</option>
      <option value="user_unfreeze">🔥 解冻用户</option>
      <option value="password_change">🔐 修改密码</option>
      <option value="campaign_create">🎯 创建意向项目</option>
      <option value="campaign_update">✏️ 修改意向项目</option>
      <option value="campaign_delete">🗑️ 删除意向项目</option>
      <option value="vocab_generate">📚 词库生成</option>
      <option value="intent_scan">🔍 意向扫描</option>
      <option value="page_view_general">👁️ 页面浏览</option>
    </select>'''
    content = content.replace(old, new)

    # Add new TYPE_LABELS in JavaScript
    old = """  content_generations:'📝 内容生成',
  task:'⚡ 任务', publish:'📝 发表', reply_comment:'💬 回复评论', reply_dm:'✉️ 回复私信',
};"""
    new = """  content_generations:'📝 内容生成',
  task:'⚡ 任务', publish:'📝 发表', reply_comment:'💬 回复评论', reply_dm:'✉️ 回复私信',
  user_login:'🔑 用户登录', user_logout:'🚪 用户登出',
  user_create:'👤 创建用户', user_update:'✏️ 修改用户', user_delete:'🗑️ 删除用户',
  user_freeze:'❄️ 冻结用户', user_unfreeze:'🔥 解冻用户', password_change:'🔐 修改密码',
  campaign_create:'🎯 创建意向项目', campaign_update:'✏️ 修改意向项目', campaign_delete:'🗑️ 删除意向项目',
  vocab_generate:'📚 词库生成', intent_scan:'🔍 意向扫描', page_view_general:'👁️ 页面浏览',
};"""
    content = content.replace(old, new)

    # Add new TYPE_CLASSES in JavaScript
    old = """  content_generations:'type-content_generations',
};"""
    new = """  content_generations:'type-content_generations',
  user_login:'type-comment', user_logout:'type-reply',
  user_create:'type-follow', user_update:'type-search', user_delete:'type-risk_trigger',
  user_freeze:'type-risk_trigger', user_unfreeze:'type-cooldown_cleared', password_change:'type-collect',
  campaign_create:'type-follow', campaign_update:'type-search', campaign_delete:'type-risk_trigger',
  vocab_generate:'type-content_generations', intent_scan:'type-search', page_view_general:'type-page_view',
};"""
    content = content.replace(old, new)

    with open(ACCOUNT_LOG_HTML, "w", encoding="utf-8") as f:
        f.write(content)
    print("  Done 账号日志.html patched for new operation types")


if __name__ == "__main__":
    print("=" * 60)
    print("  Account Logging Patch")
    print("=" * 60)
    patch_server_py()
    patch_intent_center()
    patch_account_center()
    patch_frontend()
    print("=" * 60)
    print("  Patch completed!")
    print("=" * 60)
