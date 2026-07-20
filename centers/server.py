"""
四大中心 · 综合看板服务
=======================
启动后访问 http://localhost:8

898/看板.html

API 端点：
  /api/centers/project    → 项目中心
  /api/centers/config     → 配置中心
  /api/centers/account    → 账号中心
  /api/centers/task       → 任务中心（带明细）
  /api/centers/overview   → 全部汇总
  /api/centers/intent/*   → 意向客户获取中心
  POST /api/centers/content/generate → 高质量内容生成（抖音，同步；入参含外部 style_input）
  GET  /api/centers/content/media?path= → 内容产出图片（图文预览）
  GET  /api/centers/content/preview?content_id= → 图文 slides（图片+文案）
  POST /api/centers/content/run?platform= → 异步触发内容生产（旧版）
"""

import sys, os, json, re
from http.server import HTTPServer, SimpleHTTPRequestHandler
from datetime import datetime

# 确保从源码目录或部署 workspace 均可导入 centers
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)
sys.path.insert(0, os.path.expanduser("~/.openclaw/workspace"))
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

import openclaw_secrets  # noqa: F401 — 启动时加载 ~/.openclaw/secrets.env

from centers.config import CONFIG_HUB
from centers.accounts.center import AccountCenter, get_account_center
from centers.accounts.task_state import is_passive_poll_task
from centers.projects.center import PROJECT_CENTER
from centers.vocab import VocabCenter, _VOCAB_DIR
from centers.intent import get_intent_center
try:
    from centers.douyin_active_dm_api import ActiveDmPatchMixin
except ImportError as _active_dm_import_error:
    class ActiveDmPatchMixin:
        """Windows 本地看板降级：主动私信采集依赖 fcntl，仅服务端 Linux 可用。"""

        _active_dm_unavailable_reason = str(_active_dm_import_error)
from urllib.parse import unquote

try:
    from ops.paths import PATHS, WORKSPACE, industry, HUBS, LOBSTER, RULES, DATA
except ImportError:
    WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
    HUBS = os.path.join(WORKSPACE, "ops", "hubs")
    LOBSTER = os.path.join(WORKSPACE, "ops", "lobster")
    RULES = os.path.join(WORKSPACE, "ops", "rules")
    DATA = os.path.join(WORKSPACE, "ops", "data")

    def industry(*parts):
        return os.path.join(os.path.expanduser("~/Desktop/销售话术"), *parts)

    PATHS = {
        "arch": os.path.join(WORKSPACE, "arch.html"),
        "modules": os.path.join(WORKSPACE, "modules.html"),
        "lobster_tree": os.path.join(LOBSTER, "文件结构.html"),
        "rules_main": os.path.join(WORKSPACE, "文案编辑规则-v2.3.md"),
        "rules_ops": os.path.join(WORKSPACE, "运营规则手册.md"),
    }

# 静态文件根目录（看板页面所在）
_STATIC_DIR = os.path.dirname(os.path.abspath(__file__))

# 英文路径别名（避免部分环境中文 URL 404）
_CENTER_HTML_ALIASES = {
    "account-center.html": "账号中心.html",
    "search-task-center.html": "搜索任务中心.html",
    "batch-tasks.html": "批量任务.html",
    "batch-engagement.html": "批量任务.html",
    "dashboard.html": "看板.html",
    "intent-center.html": "意向客户获取中心.html",
    "risk-center.html": "风控中心.html",
    "content-production.html": "内容生产.html",
    "vocab-center.html": "词库中心.html",
    "intent-data-detail.html": "意向数据明细.html",
    "account-log.html": "账号日志.html",
    "desktop-app.html": "桌面客户端.html",
    "douyin-active-dm.html": "douyin-active-dm.html",
}

# 无需登录即可访问的路径（其余页面与 /api/centers/* 均需鉴权）
_PUBLIC_PATHS = frozenset({
    "/login.html",
})


class DashboardHandler(ActiveDmPatchMixin, SimpleHTTPRequestHandler):

    def __init__(self, *args, **kwargs):
        self._ac = get_account_center()
        self._vc = VocabCenter()
        super().__init__(*args, directory=_STATIC_DIR, **kwargs)

    def _try_serve_center_html(self, raw_path: str, clean_path: str, *, head_only: bool = False) -> bool:
        """提供 centers 目录下的 HTML（兼容中文路径、URL 编码与英文别名）。"""
        for path_try in (clean_path, unquote(raw_path, encoding="utf-8", errors="replace"), raw_path):
            if not path_try:
                continue
            basename = os.path.basename(path_try.rstrip("/"))
            if not basename.endswith(".html") or ".." in basename:
                continue
            alias_target = _CENTER_HTML_ALIASES.get(basename.lower())
            if alias_target:
                local_html = os.path.join(_STATIC_DIR, alias_target)
                if os.path.isfile(local_html):
                    return self._serve_html_file(local_html, head_only=head_only)
            local_html = os.path.join(_STATIC_DIR, basename)
            if os.path.isfile(local_html):
                return self._serve_html_file(local_html, head_only=head_only)
        return False

    def _inject_auth_toolbar(self, html: str, filename: str) -> str:
        if filename in ("login.html", "user-manager.html") or 'id="authToolbar"' in html:
            return html
        style_block = """
<style id="authToolbarStyle">
  body { padding-top: 44px !important; }
  #authToolbar {
    position: fixed; top: 0; left: 0; right: 0; z-index: 10000;
    height: 40px; display: flex; align-items: center; justify-content: flex-end;
    gap: 12px; padding: 0 16px;
    background: rgba(255,255,255,.98);
    border-bottom: 1px solid #e4e7ed;
    box-shadow: 0 1px 4px rgba(0,0,0,.06);
    font-size: 12px;
  }
  #authToolbar #authUserLabel { color: #555; font-weight: 500; }
  #authToolbar #authUsersLink { color: #1565c0; text-decoration: none; }
  #authToolbar #authUsersLink:hover { text-decoration: underline; }
  #authToolbar #authLogoutBtn {
    border: none; background: #1a1a2e; color: #fff; border-radius: 6px;
    padding: 5px 12px; cursor: pointer; font-size: 12px;
  }
  #authToolbar #authChangePwdBtn {
    border: 1px solid #d9d9d9; background: #fff; color: #333; border-radius: 6px;
    padding: 5px 12px; cursor: pointer; font-size: 12px;
  }
</style>
"""
        toolbar_block = """
<script src="/api/auth/sdk.js"></script>
<div id="authToolbar">
  <span id="authUserLabel">—</span>
  <a id="authUsersLink" href="/user-manager.html" style="display:none">用户管理</a>
  <button type="button" id="authChangePwdBtn">修改密码</button>
  <button type="button" id="authLogoutBtn">退出</button>
</div>
<script>
(function(){
  function syncAuthUi(user){
    var label = document.getElementById('authUserLabel');
    var adminLink = document.getElementById('authUsersLink');
    if (!label) return;
    if (user) {
      label.textContent = (user.display_name || user.username || '已登录');
      if (adminLink && user.role === 'admin') adminLink.style.display = 'inline';
    } else {
      label.textContent = '未登录';
    }
  }
  var btn = document.getElementById('authLogoutBtn');
  if (btn) btn.onclick = function(){ if (window.Auth) Auth.logout(); };
  var pwdBtn = document.getElementById('authChangePwdBtn');
  if (pwdBtn) pwdBtn.onclick = function(){ if (window.Auth) Auth.showChangePasswordDialog(); };
  if (!window.Auth) return;
  var cached = Auth.currentUser();
  if (cached) syncAuthUi(cached);
  Auth.checkSession().then(syncAuthUi);
})();
</script>
"""
        if "/api/auth/sdk.js" not in html and "</head>" in html:
            html = html.replace("</head>", style_block + "\n</head>", 1)
        elif "</head>" in html:
            html = html.replace("</head>", style_block + "\n</head>", 1)
        body_match = re.search(r"(<body[^>]*>)", html, flags=re.IGNORECASE)
        if body_match:
            insert_at = body_match.end()
            html = html[:insert_at] + toolbar_block + html[insert_at:]
        elif "</body>" in html:
            html = html.replace("</body>", toolbar_block + "\n</body>", 1)
        else:
            html = style_block + toolbar_block + html
        return html

    def _serve_html_file(self, path, *, head_only: bool = False):
        if not path or not os.path.isfile(path):
            return False
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        if head_only:
            self.end_headers()
            return True
        self.end_headers()
        with open(path, "r", encoding="utf-8") as f:
            content = f.read()
        content = self._inject_auth_toolbar(content, os.path.basename(path))
        self.wfile.write(content.encode())
        return True

    @staticmethod
    def _clean_path(path: str) -> str:
        return unquote((path or "").split("?", 1)[0], encoding="utf-8", errors="replace")

    def _check_auth(self):
        from centers.auth.http import check_auth
        return check_auth(self)

    def _send_unauthorized(self, path_part: str) -> None:
        if path_part.startswith("/api/"):
            from centers.auth.http import send_json
            send_json(self, {"success": False, "error": "未登录"}, 401)
            return
        from urllib.parse import quote
        redirect = quote(self.path or "/dashboard.html", safe="/:?&=")
        self.send_response(302)
        self.send_header("Location", f"/login.html?redirect={redirect}")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()

    def _require_auth(self) -> bool:
        path_part = self._clean_path(self.path)
        if path_part in _PUBLIC_PATHS:
            return True
        if path_part.startswith("/api/auth/"):
            return True
        if path_part in ("/", ""):
            return True
        if path_part.startswith("/download/") or path_part.startswith("/installer/"):
            return True
        if path_part in ("/desktop-app.html", "/centers/桌面客户端.html", "/桌面客户端.html"):
            return True
        if path_part.startswith("/api/centers/local/"):
            return True
        user = self._check_auth()
        if user:
            self._auth_user = user
            return True
        self._send_unauthorized(path_part)
        return False

    def _auth_owner_id(self):
        """普通用户返回 username；管理员（非切换身份）返回 None 表示可见全部。"""
        from centers.auth.users import ROLE_ADMIN

        user = getattr(self, "_auth_user", None)
        if not user:
            return None
        if user.get("role") == ROLE_ADMIN and not user.get("impersonating"):
            return None
        return user.get("username")

    def _auth_record_owner(self):
        return self._auth_owner_id() or "admin"

    def _client_ip(self) -> str:
        xf = (self.headers.get("X-Forwarded-For") or "").strip()
        if xf:
            return xf.split(",")[0].strip()
        try:
            return str(self.client_address[0] or "")
        except Exception:
            return ""

    @staticmethod
    def _read_json_body(handler) -> dict:
        content_length = int(handler.headers.get("Content-Length", 0))
        try:
            post_body = handler.rfile.read(content_length).decode("utf-8") if content_length else "{}"
            payload = json.loads(post_body) if post_body else {}
            return payload if isinstance(payload, dict) else {}
        except Exception:
            return {}

    def _auth_owned(self, record: dict) -> bool:
        owner = self._auth_owner_id()
        if owner is None:
            return True
        if not isinstance(record, dict):
            return False
        rec_owner = record.get("owner") or record.get("owner_id") or ""
        return bool(rec_owner) and rec_owner == owner

    def _auth_filter_projects(self, data: dict) -> dict:
        owner = self._auth_owner_id()
        if owner is None:
            return data
        projects = [p for p in data.get("projects", []) if self._auth_owned(p)]
        out = dict(data)
        out["projects"] = projects
        out["count"] = len(projects)
        return out

    def _auth_filter_account_data(self, data: dict) -> dict:
        owner = self._auth_owner_id()
        if owner is None:
            return data
        result = {}
        for key, val in data.items():
            if key == "time":
                result[key] = val
                continue
            if not isinstance(val, dict):
                continue
            accounts = val.get("accounts") or {}
            filtered = {aid: acc for aid, acc in accounts.items() if self._auth_owned(acc)}
            block = dict(val)
            block["accounts"] = filtered
            block["_account_count"] = len(filtered)
            if "_healthy_count" in block:
                block["_healthy_count"] = sum(
                    1 for a in filtered.values() if a.get("health") == "healthy"
                )
            if "_cooling_count" in block:
                block["_cooling_count"] = sum(
                    1
                    for a in filtered.values()
                    if a.get("health") in ("cooling", "blocked", "banned")
                )
            result[key] = block
        return result

    def _auth_filter_vocab_names(self, names):
        if self._auth_owner_id() is None:
            return names
        return [n for n in names if self._auth_vocab_accessible(n)]

    def _auth_vocab_accessible(self, name: str) -> bool:
        try:
            v = self._vc.load(name)
        except FileNotFoundError:
            return False
        return self._auth_owned(v)

    def _auth_require_campaign(self, ic, campaign_id):
        camp = ic.get_campaign(campaign_id)
        if not camp:
            return None, {"success": False, "error": f"活动不存在: {campaign_id}"}
        if not self._auth_owned(camp):
            return None, {"success": False, "error": "无权访问该活动"}
        return camp, None

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, OPTIONS, HEAD")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.end_headers()

    def _serve_file_tree_json(self):
        from ops.file_tree import build_full_snapshot

        payload = build_full_snapshot()
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _serve_login_qr(self):
        from urllib.parse import parse_qs, unquote

        qs = parse_qs(self.path.split("?", 1)[1]) if "?" in self.path else {}
        fname = (qs.get("file") or [None])[0]
        if fname:
            fname = unquote(fname)
        if not fname or ".." in fname or "/" in fname or "\\" in fname:
            self.send_response(400)
            self.end_headers()
            return
        qr_dir = os.path.join(os.path.dirname(__file__), "tasks", "qr_cache")
        fpath = os.path.join(qr_dir, fname)
        if not os.path.isfile(fpath):
            self.send_response(404)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(f"not found: {fname}".encode())
            return
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        with open(fpath, "rb") as f:
            self.wfile.write(f.read())

    def do_POST(self):
        path = self.path
        clean = self._clean_path(path)
        if clean.startswith("/api/auth/"):
            from centers.auth.http import handle_auth_post
            handle_auth_post(self, path)
            return
        if not self._require_auth():
            return
        if path.startswith("/api/centers/"):
            endpoint = path[len("/api/centers/"):]
            # task-package、local/* 等只在 _handle_api_sub 中实现
            if "/" in endpoint or "?" in endpoint or endpoint in ("task-package",):
                self._handle_api_sub(endpoint)
            else:
                self._handle_api(endpoint)
            return
        self.send_response(404)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(b'{"success":false,"error":"not found"}')

    def _redirect_center_page(self, target: str) -> bool:
        self.send_response(302)
        self.send_header("Location", target)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        return True

    def do_HEAD(self):
        """浏览器下载 DMG 前会先发 HEAD，需与 GET 走路由一致。"""
        self._dispatch_request(head_only=True)

    def do_GET(self):
        self._dispatch_request(head_only=False)

    def _dispatch_request(self, *, head_only: bool) -> None:
        if not head_only and self.path.split("?")[0] == "/":
            self.send_response(302)
            self.send_header("Location", "/dashboard.html")
            self.end_headers()
            return

        raw_path = self.path.split("?")[0]
        clean = self._clean_path(self.path)

        _cn_redirects = {
            "/账号中心.html": "/account-center.html",
            "/搜索任务中心.html": "/search-task-center.html",
            "/批量任务.html": "/batch-tasks.html",
            "/批量互动.html": "/batch-tasks.html",
            "/看板.html": "/dashboard.html",
            "/意向客户获取中心.html": "/intent-center.html",
            "/风控中心.html": "/risk-center.html",
            "/内容生产.html": "/content-production.html",
            "/词库中心.html": "/vocab-center.html",
            "/意向数据明细.html": "/intent-data-detail.html",
            "/账号日志.html": "/account-log.html",
        }
        if clean in _cn_redirects:
            self._redirect_center_page(_cn_redirects[clean])
            return
        if raw_path in _cn_redirects:
            self._redirect_center_page(_cn_redirects[raw_path])
            return

        if not self._require_auth():
            return

        if self._try_serve_center_html(raw_path, clean, head_only=head_only):
            return
        if clean.startswith("/api/auth/"):
            from centers.auth.http import handle_auth_get
            if handle_auth_get(self, self.path, head_only=head_only):
                return
        if not head_only and clean == "/api/centers/account/qr":
            self._serve_login_qr()
            return

        if self.path.startswith("/api/centers/"):
            _endpoint = self.path[len("/api/centers/"):]
            _endpoint_path = self._clean_path("/" + _endpoint.split("?")[0]).lstrip("/")
            if _endpoint_path in ("content/media", "content/file"):
                from urllib.parse import parse_qs

                from centers.content_preview import is_image_path, resolve_content_output_path

                qs = parse_qs(_endpoint.split("?", 1)[1]) if "?" in _endpoint else {}
                file_path = (qs.get("path") or [None])[0]
                if file_path:
                    ok, abs_path = resolve_content_output_path(file_path)
                    if ok and is_image_path(abs_path):
                        self._serve_content_media(self.path, head_only=head_only)
                        return
                if _endpoint_path == "content/media":
                    self._serve_content_media(self.path, head_only=head_only)
                    return
            if not head_only:
                if "/" in _endpoint or "?" in _endpoint:
                    self._handle_api_sub(_endpoint)
                else:
                    self._handle_api(_endpoint)
            return

        if clean.startswith("/download/"):
            self._serve_download_file(clean, head_only=head_only)
            return
        if clean.startswith("/installer/"):
            self._serve_installer_file(clean, head_only=head_only)
            return

        if head_only:
            super().do_HEAD()
            return

        if clean == "/api/openclaw/file-tree":
            self._serve_file_tree_json()
            return

        # 系统架构 / 运营模块集成页
        if clean == "/arch.html" and self._serve_html_file(PATHS.get("arch", os.path.join(HUBS, "arch.html"))):
            return
        if clean == "/modules.html" and self._serve_html_file(PATHS.get("modules", os.path.join(HUBS, "modules.html"))):
            return

        # 龙虾 · 文件结构（运营模块中心 Tab）
        if clean == "/龙虾/文件结构.html" and self._serve_html_file(PATHS.get("lobster_tree", os.path.join(LOBSTER, "文件结构.html"))):
            return

        # 空调详细看板
        if clean == "/中央空调/看板.html" and self._serve_html_file(industry("中央空调", "看板.html")):
            return

        # 社保详细看板
        if clean == "/社保/看板.html" and self._serve_html_file(industry("社保", "看板.html")):
            return

        # 企业服务详细看板
        if clean == "/企业/看板.html" and self._serve_html_file(industry("企业社保", "看板.html")):
            return

        # 龙虾看板（保留旧入口）
        if clean == "/龙虾/看板.html" and self._serve_html_file(industry("龙虾", "看板.html")):
            return

        # 内容生产页面
        if clean == "/内容生产.html":
            cp_path = os.path.join(os.path.dirname(__file__), "内容生产.html")
            if os.path.exists(cp_path):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                with open(cp_path, "r", encoding="utf-8") as f:
                    self.wfile.write(f.read().encode())
                return

        # 企业服务实时数据
        if clean.startswith("/企业/"):
            qy_path = industry("企业社保", "实时数据_企业.json")
            if os.path.exists(qy_path):
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                with open(qy_path, "r", encoding="utf-8") as f:
                    self.wfile.write(f.read().encode())
                return

        # 实时数据.json / 实时数据_北京.json 重定向到实际位置
        if "实时数据" in clean and clean.endswith(".json"):
            # 社保实时数据
            if clean.startswith("/社保/"):
                # 北京社保数据
                if "_北京" in clean:
                    sb_path = industry("社保", "实时数据_北京.json")
                else:
                    sb_path = industry("社保", "实时数据.json")
                if os.path.exists(sb_path):
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.end_headers()
                    with open(sb_path, "r", encoding="utf-8") as f:
                        self.wfile.write(f.read().encode())
                    return
            # 龙虾实时数据
            if clean.startswith("/龙虾/"):
                lb_path = industry("龙虾", "实时数据.json")
                if not os.path.exists(lb_path):
                    lb_path = os.path.join(DATA, "实时数据_龙虾.json")
                    if not os.path.exists(lb_path):
                        lb_path = os.path.join(WORKSPACE, "实时数据_龙虾.json")
                if os.path.exists(lb_path):
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.end_headers()
                    with open(lb_path, "r", encoding="utf-8") as f:
                        self.wfile.write(f.read().encode())
                    return
            # 抖音实时数据
            if clean.startswith("/douyin/"):
                # 优先 workspace 内路径（sandbox 可写）
                dy_path = os.path.join(DATA, "实时数据_douyin.json")
                if not os.path.exists(dy_path):
                    dy_path = os.path.join(WORKSPACE, "实时数据_douyin.json")
                if not os.path.exists(dy_path):
                    dy_path = industry("douyin", "实时数据.json")
                if os.path.exists(dy_path):
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.end_headers()
                    with open(dy_path, "r", encoding="utf-8") as f:
                        self.wfile.write(f.read().encode())
                    return
            # 小红书/空调实时数据
            realtime_path = industry("中央空调", "实时数据.json")
            if os.path.exists(realtime_path):
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                with open(realtime_path, "r", encoding="utf-8") as f:
                    self.wfile.write(f.read().encode())
                return

        # 静态文件（从看板目录提供）
        super().do_GET()

    def _handle_api(self, endpoint):
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()

        data = {}
        try:
            if endpoint == "project":
                data = self._auth_filter_projects(PROJECT_CENTER.to_dict())
            elif endpoint == "config":
                data = self._get_config()
            elif endpoint == "account":
                data = self._get_account()
            elif endpoint == "task":
                data = self._get_task_detail()
            elif endpoint == "operation/stats":
                data = self._get_operation_stats()
            elif endpoint == "operation/log":
                # POST: 记录操作
                pass
            elif endpoint == "vocab":
                data = self._get_vocab()
            elif endpoint == "content":
                data = self._get_content()
            elif endpoint.startswith("content/"):
                # content/log, content/run 等子路径
                self._handle_api_sub(endpoint)
                return
            elif endpoint == "overview":
                data = {
                    "project": self._auth_filter_projects(PROJECT_CENTER.to_dict()),
                    "config": self._get_config(),
                    "account": self._get_account(),
                    "task": self._get_task_detail(),
                    "vocab": self._get_vocab(),
                    "overall": self._get_overall(),
                }
            else:
                data = {"error": f"未知端点: {endpoint}"}
        except Exception as e:
            data = {"error": str(e)}
        self.wfile.write(json.dumps(data, ensure_ascii=False).encode())

    def _handle_api_sub(self, endpoint):
        """处理带子路径的 API 调用，如 content/run?platform=xiaohongshu"""
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        data = {"success": False, "error": "未知操作"}
        try:
            from urllib.parse import parse_qs
            import urllib.parse
            path_part = endpoint.split("?")[0]
            qs = parse_qs(endpoint.split("?")[1]) if "?" in endpoint else {}
            platform = (qs.get("platform") or [None])[0]

            if path_part == "local/status":
                from centers.tasks.local_engine import read_heartbeat, count_local_tasks
                from centers.tasks.executor_registry import list_leases

                data = {
                    "runner": read_heartbeat(),
                    "local_tasks": count_local_tasks(self._ac),
                    "executor_leases": list_leases(active_only=True),
                }
            elif path_part == "local/heartbeat":
                payload = self._read_json_body(self)

                import time as _time
                from centers.tasks.local_engine import write_heartbeat
                from centers.tasks.executor_registry import renew_node

                node_id = str(payload.get("node_id") or "").strip()
                client_ip = self._client_ip()
                write_heartbeat(
                    mode=payload.get("mode", "desktop"),
                    pid=payload.get("launcher_pid") or payload.get("pid", 0),
                    poll_stats={
                        "version": payload.get("version", ""),
                        "cdp_port": payload.get("cdp_port", 0),
                        "desktop_app": True,
                        "node_id": node_id,
                        "client_ip": client_ip,
                        "host_label": payload.get("host_label") or "",
                        "chrome_pid": payload.get("chrome_pid") or 0,
                    },
                )
                lease_info: dict = {}
                if node_id:
                    lease_info = renew_node(
                        node_id=node_id,
                        client_ip=client_ip,
                        host_label=str(payload.get("host_label") or ""),
                        launcher_pid=int(payload.get("launcher_pid") or payload.get("pid") or 0),
                        chrome_pid=int(payload.get("chrome_pid") or 0),
                        cdp_port=int(payload.get("cdp_port") or 0),
                        tasks=payload.get("tasks") if isinstance(payload.get("tasks"), list) else None,
                    )
                data = {"success": True, "received_at": _time.time(), "lease": lease_info}
            elif path_part == "local/task-claim":
                payload = self._read_json_body(self)
                from centers.tasks.executor_registry import claim_task

                data = claim_task(
                    platform=str(payload.get("platform") or "").strip(),
                    account_id=str(payload.get("account_id") or "").strip(),
                    task_id=str(payload.get("task_id") or "").strip(),
                    node_id=str(payload.get("node_id") or "").strip(),
                    client_ip=self._client_ip(),
                    host_label=str(payload.get("host_label") or ""),
                    campaign_id=str(payload.get("campaign_id") or "").strip(),
                    launcher_pid=int(payload.get("launcher_pid") or 0),
                    chrome_pid=int(payload.get("chrome_pid") or 0),
                    cdp_port=int(payload.get("cdp_port") or 0),
                )
            elif path_part == "local/task-release":
                payload = self._read_json_body(self)
                from centers.tasks.executor_registry import release_task

                data = release_task(
                    node_id=str(payload.get("node_id") or "").strip(),
                    platform=str(payload.get("platform") or "").strip(),
                    account_id=str(payload.get("account_id") or "").strip(),
                    task_id=str(payload.get("task_id") or "").strip(),
                    release_all=bool(payload.get("release_all")),
                )
            elif path_part == "local/leases":
                from centers.tasks.executor_registry import list_leases

                active_only = (qs.get("active") or ["1"])[0] not in ("0", "false", "no")
                data = {"success": True, "leases": list_leases(active_only=active_only)}
            elif path_part == "local/current-task":
                preferred = (qs.get("campaign_id") or [""])[0] or ""
                data = self._get_local_current_task(preferred)
            elif path_part.startswith("douyin/active-dm/"):
                from centers.douyin_active_dm_api import dispatch_active_dm
                data = dispatch_active_dm(self, self.command, path_part, qs)
            elif path_part == "task-package":
                # 返回完整任务包：skill + 词库 + 执行配置
                content_length = int(self.headers.get("Content-Length", 0))
                try:
                    post_body = self.rfile.read(content_length).decode("utf-8") if content_length else "{}"
                    payload = json.loads(post_body) if post_body else {}
                except Exception:
                    payload = {}

                platform = payload.get("platform", "")
                account_id = payload.get("account_id", "")
                task_id = payload.get("task_id", "")

                if not platform or not task_id:
                    data = {"success": False, "error": "需要 platform 和 task_id"}
                else:
                    data = self._build_task_package(platform, account_id, task_id)
            elif path_part.startswith("account/"):
                from centers.tasks.runner import get_task_runner

                sub_path = path_part[len("account/"):]
                content_length = int(self.headers.get("Content-Length", 0))
                try:
                    post_body = self.rfile.read(content_length).decode("utf-8") if content_length else "{}"
                    payload = json.loads(post_body) if post_body else {}
                except Exception:
                    payload = {}

                plat_arg = payload.get("platform", "") or platform or ""
                acc_id_arg = payload.get("account_id", "") or (qs.get("account_id") or [None])[0] or ""
                task_id_arg = payload.get("task_id", "") or (qs.get("task_id") or [None])[0] or ""
                runner = get_task_runner(self._ac)

                if sub_path == "list":
                    data = self._ac.list_accounts(plat_arg) if plat_arg else self._ac.to_dict()
                elif sub_path == "add" and plat_arg:
                    owner = (payload.get("owner") or payload.get("owner_id") or "").strip()
                    if not owner and getattr(self, "_auth_user", None):
                        owner = self._auth_record_owner()
                    new_id = self._ac.add_account(plat_arg, {
                        "nickname": payload.get("nickname", "新号"),
                        "account_id": payload.get("account_id", ""),
                        "desc": payload.get("desc", ""),
                        "account_info": payload.get("account_info", {}),
                        "owner": owner,
                    })
                    data = {"success": True, "account_id": new_id}
                elif sub_path == "remove" and plat_arg and acc_id_arg:
                    self._ac.remove_account(plat_arg, acc_id_arg)
                    data = {"success": True}
                elif sub_path == "toggle" and plat_arg and acc_id_arg:
                    self._ac.toggle_account(plat_arg, acc_id_arg, payload.get("enabled", True))
                    data = {"success": True}
                elif sub_path == "cooldown/clear" and plat_arg and acc_id_arg:
                    self._ac.clear_cooldown(plat_arg, acc_id_arg)
                    data = {"success": True}
                elif sub_path == "update" and plat_arg and acc_id_arg:
                    self._ac.update_account(plat_arg, acc_id_arg, payload.get("updates", {}))
                    data = {"success": True}
                elif sub_path == "task/list" and plat_arg:
                    data = self._ac.list_tasks(plat_arg, acc_id_arg or None)
                elif sub_path == "task/add" and plat_arg:
                    target_account_id = acc_id_arg or payload.get("account_id", "")
                    target_account = self._ac.get_account(plat_arg, target_account_id) or {}
                    if not self._auth_owned(target_account):
                        raise PermissionError("无权为该账号创建任务")
                    task_config = dict(payload.get("config", {}))
                    task_config["owner_id"] = self._auth_record_owner()
                    tid = self._ac.add_task(plat_arg, acc_id_arg or payload.get("account_id", ""), {
                        "type": payload.get("type", "comment"),
                        "enabled": payload.get("enabled", False),
                        "run_state": payload.get("run_state", "idle"),
                        "run_mode": payload.get("run_mode", "manual"),
                        "schedule": payload.get("schedule", {"every": 3600}),
                        "config": task_config,
                    })
                    data = {"success": True, "task_id": tid}
                    hook_info = self._ac.get_task_hook_info(
                        plat_arg, acc_id_arg or payload.get("account_id", ""), tid
                    )
                    if hook_info:
                        data["hook"] = hook_info
                    if payload.get("enabled"):
                        runner.on_toggle(plat_arg, acc_id_arg or payload.get("account_id", ""), tid, True)
                elif sub_path == "task/remove" and plat_arg and task_id_arg:
                    aid = acc_id_arg or payload.get("account_id", "")
                    if not aid:
                        data = {"success": False, "removed": False, "error": "缺少 account_id"}
                    else:
                        cleanup = runner.dispose_task_resources(
                            plat_arg, aid, task_id_arg
                        )
                        removed = self._ac.remove_task(plat_arg, aid, task_id_arg)
                        runner.force_clear_task(plat_arg, aid, task_id_arg)
                        runner.sync_account_center(self._ac)
                        data = {
                            "success": True,
                            "removed": removed,
                            "error": None,
                            "cleanup": cleanup,
                        }
                elif sub_path == "task/toggle" and plat_arg and task_id_arg:
                    enabled = payload.get("enabled", True)
                    aid = acc_id_arg or payload.get("account_id", "")
                    self._ac.toggle_task(plat_arg, aid, task_id_arg, enabled)
                    started, reason = runner.on_toggle(plat_arg, aid, task_id_arg, enabled)
                    acc = self._ac.get_account(plat_arg, aid) or {}
                    task = (acc.get("tasks") or {}).get(task_id_arg) or {}
                    data = {
                        "success": True,
                        "started": started,
                        "reason": reason,
                        "enabled": bool(task.get("enabled", enabled)),
                        "run_state": task.get("run_state", "idle"),
                        "running": runner.status(),
                    }
                elif sub_path == "task/run-state" and plat_arg and task_id_arg:
                    aid = acc_id_arg or payload.get("account_id", "")
                    run_state = payload.get("run_state", "idle")
                    started, reason = runner.on_run_state(
                        plat_arg, aid, task_id_arg, run_state
                    )
                    acc = self._ac.get_account(plat_arg, aid) or {}
                    task = (acc.get("tasks") or {}).get(task_id_arg) or {}
                    data = {
                        "success": started,
                        "started": started,
                        "reason": reason,
                        "run_state": task.get("run_state", run_state),
                        "running": runner.status(),
                    }
                elif sub_path == "task/run" and plat_arg and task_id_arg:
                    aid = acc_id_arg or payload.get("account_id", "")
                    acc = self._ac.get_account(plat_arg, aid)
                    task = (acc.get("tasks") or {}).get(task_id_arg) if acc else None
                    if task:
                        started, reason = runner.try_run(plat_arg, aid, task_id_arg, task)
                    else:
                        started, reason = False, "任务不存在"
                    data = {
                        "success": started,
                        "started": started,
                        "reason": reason,
                        "running": runner.status(),
                    }
                elif sub_path == "task/hook/info" and plat_arg and task_id_arg:
                    aid = acc_id_arg or payload.get("account_id", "")
                    info = self._ac.get_task_hook_info(plat_arg, aid, task_id_arg)
                    if not info:
                        data = {"success": False, "error": "任务不存在"}
                    else:
                        data = {"success": True, **info}
                elif sub_path == "task/hook":
                    hook_id = payload.get("hook_id", "")
                    plat = payload.get("platform", "") or plat_arg
                    aid = payload.get("account_id", "") or acc_id_arg
                    tid = payload.get("task_id", "") or task_id_arg
                    hook_payload = payload.get("payload")
                    if hook_payload is None:
                        hook_payload = {
                            k: payload[k]
                            for k in payload
                            if k
                            not in (
                                "platform",
                                "account_id",
                                "task_id",
                                "hook_id",
                                "payload",
                            )
                        }
                    started, reason = runner.trigger_task_hook(
                        plat or None,
                        aid or None,
                        tid or None,
                        hook_id=hook_id or None,
                        payload=hook_payload if isinstance(hook_payload, dict) else {},
                    )
                    data = {
                        "success": started,
                        "started": started,
                        "reason": reason,
                        "running": runner.status(),
                    }
                elif sub_path == "task/stop" and plat_arg and task_id_arg:
                    aid = acc_id_arg or payload.get("account_id", "")
                    stopped = runner.stop_task(plat_arg, aid, task_id_arg)
                    acc = self._ac.get_account(plat_arg, aid) or {}
                    task = (acc.get("tasks") or {}).get(task_id_arg) or {}
                    if task and is_passive_poll_task(task.get("type", "")):
                        self._ac.set_task_run_state(plat_arg, aid, task_id_arg, "paused")
                    data = {"success": stopped, "running": runner.status()}
                elif sub_path == "task/status":
                    data = runner.status()
                elif sub_path == "task/logs":
                    from centers.tasks.task_log import query as query_task_logs

                    limit_raw = (qs.get("limit") or payload.get("limit") or ["80"])[0]
                    since_raw = (qs.get("since") or payload.get("since") or [None])[0]
                    try:
                        log_limit = int(limit_raw)
                    except (TypeError, ValueError):
                        log_limit = 80
                    data = query_task_logs(
                        platform=plat_arg or platform,
                        account_id=acc_id_arg or None,
                        task_id=task_id_arg or None,
                        limit=log_limit,
                        since=since_raw,
                    )
                elif sub_path == "task/frequency" and plat_arg and task_id_arg:
                    self._ac.update_task_frequency(
                        plat_arg, acc_id_arg or payload.get("account_id", ""), task_id_arg, payload.get("schedule", {})
                    )
                    data = {"success": True}
                elif sub_path == "task/execution_count" and plat_arg and task_id_arg:
                    aid = acc_id_arg or payload.get("account_id", "")
                    count = payload.get("execution_count")
                    try:
                        count = int(count)
                    except (TypeError, ValueError):
                        count = None
                    if not count or count < 1:
                        data = {"success": False, "error": "execution_count 须为正整数"}
                    else:
                        self._ac.update_task_config(
                            plat_arg, aid, task_id_arg, {"execution_count": count}
                        )
                        data = {"success": True, "execution_count": count}
                elif sub_path == "task/log":
                    from centers.tasks.task_log import append as append_task_log

                    append_task_log(
                        payload.get("platform", plat_arg or ""),
                        payload.get("account_id", acc_id_arg or ""),
                        payload.get("task_id", task_id_arg or ""),
                        payload.get("level", "info"),
                        payload.get("phase", "info"),
                        payload.get("message", ""),
                        payload.get("extra"),
                    )
                    data = {"success": True}
                elif sub_path == "task/mark" and plat_arg and task_id_arg:
                    aid = acc_id_arg or payload.get("account_id", "")
                    success = bool(payload.get("success", False))
                    self._ac.mark_task_run(plat_arg, aid, task_id_arg, success=success)
                    details = payload.get("details") or {}
                    if details:
                        acc = self._ac.get_account(plat_arg, aid) or {}
                        task = (acc.get("tasks") or {}).get(task_id_arg) or {}
                        self._ac.record_operation(
                            plat_arg,
                            task.get("type", "comment"),
                            account_id=aid,
                            details=details,
                        )
                    data = {"success": True}
                elif sub_path == "qr/history":
                    from centers.tasks.qr_history import list_shots
                    from skills.account_ops.browser_session import resolve_account_key

                    limit_raw = (qs.get("limit") or payload.get("limit") or ["30"])[0]
                    try:
                        hist_limit = int(limit_raw)
                    except (TypeError, ValueError):
                        hist_limit = 30
                    hist_ctx = {
                        "platform": plat_arg,
                        "account_id": acc_id_arg,
                        "task_id": task_id_arg or "",
                        "account_nickname": (self._ac.get_account(plat_arg, acc_id_arg) or {}).get("nickname") or acc_id_arg,
                        "config": {"task_id": task_id_arg or ""},
                    }
                    account_key = resolve_account_key(hist_ctx)
                    data = list_shots(
                        platform=plat_arg,
                        account_id=acc_id_arg,
                        account_key=account_key,
                        task_id=task_id_arg or None,
                        limit=hist_limit,
                    )
                elif sub_path == "task/request-login" and plat_arg and acc_id_arg:
                    aid = acc_id_arg or payload.get("account_id", "")
                    acc = self._ac.get_account(plat_arg, aid) or {}
                    task_id_for_log = task_id_arg or payload.get("task_id", "login")
                    task_rec = (acc.get("tasks") or {}).get(task_id_for_log) or {}
                    task_cfg = dict(task_rec.get("config") or {})
                    task_cfg.setdefault("runtime", "server")
                    task_cfg.setdefault("task_id", task_id_for_log)
                    ctx = {
                        "platform": plat_arg,
                        "account_id": aid,
                        "task_id": task_id_for_log,
                        "task_type": task_rec.get("type", ""),
                        "account_nickname": acc.get("nickname") or aid,
                        "config": task_cfg,
                    }
                    from skills.account_ops.browser_session import resolve_account_key
                    from skills.account_ops.login_qr import capture_and_log_login_qr

                    account_key = resolve_account_key(ctx)
                    result = capture_and_log_login_qr(ctx, account_key, ctx["account_nickname"])
                    data = {"success": bool(result.get("success")), **result}
                    if (
                        task_rec.get("enabled")
                        and task_id_for_log
                        and task_id_for_log != "login"
                        and (result.get("already_logged_in") or result.get("success"))
                    ):
                        started, reason = runner.try_run(plat_arg, aid, task_id_for_log, task_rec)
                        data["task_triggered"] = started
                        data["task_trigger_reason"] = reason
                        if started:
                            from centers.tasks import task_log

                            task_log.append(
                                plat_arg,
                                aid,
                                task_id_for_log,
                                "info",
                                "start",
                                "登录就绪，已自动触发任务执行",
                            )
                        elif reason:
                            from centers.tasks import task_log

                            task_log.append(
                                plat_arg,
                                aid,
                                task_id_for_log,
                                "warn",
                                "skip",
                                f"登录就绪，但未能自动执行任务：{reason}",
                            )
                else:
                    data = {"success": False, "error": f"未知账号操作: {sub_path}"}
            elif path_part.startswith("batch/"):
                from centers.batch_engagement.api import handle_batch_api

                sub = path_part[len("batch/"):]
                content_length = int(self.headers.get("Content-Length", 0))
                try:
                    post_body = self.rfile.read(content_length).decode("utf-8") if content_length else "{}"
                    batch_payload = json.loads(post_body) if post_body else {}
                except Exception:
                    batch_payload = {}
                if not batch_payload and qs:
                    for k, v in qs.items():
                        batch_payload[k] = v[0] if len(v) == 1 else v
                data = handle_batch_api(sub, batch_payload, self._ac)
            elif path_part == "vocab":
                data = self._get_vocab()
            elif path_part == "vocab/generate":
                data = self._handle_vocab_generate(qs)
            elif path_part == "vocab/save":
                data = self._handle_vocab_save(qs)
            elif path_part == "content/log":
                data = self._get_content_log()
            elif path_part == "content/link":
                from centers.content_publish_link import get_link_for_content, get_link_for_publish

                content_length = int(self.headers.get("Content-Length", 0))
                payload = {}
                if content_length > 0:
                    try:
                        post_body = self.rfile.read(content_length).decode("utf-8")
                        payload = json.loads(post_body) if post_body else {}
                    except Exception:
                        payload = {}
                content_gen_id = (
                    payload.get("content_gen_id")
                    or (qs.get("content_gen_id") or [None])[0]
                )
                plat = payload.get("platform") or platform or (qs.get("platform") or [None])[0]
                acc_id = payload.get("account_id") or (qs.get("account_id") or [None])[0]
                task_id = payload.get("task_id") or (qs.get("task_id") or [None])[0]
                if content_gen_id:
                    link = get_link_for_content(content_gen_id)
                    data = {"success": True, "link": link} if link else {"success": False, "error": "未找到关联"}
                elif plat and acc_id and task_id:
                    link = get_link_for_publish(plat, acc_id, task_id)
                    data = {"success": True, "link": link} if link else {"success": False, "error": "未找到关联"}
                else:
                    data = {"success": False, "error": "需要 content_gen_id 或 platform+account_id+task_id"}
            elif path_part == "content/link/list":
                from centers.content_publish_link import list_links_by_content_id

                data = {"success": True, "by_content_id": list_links_by_content_id()}
            elif path_part == "content/generate":
                payload = self._read_json_body(self)
                for key in ("platform", "vocab_id", "project_path", "output_base", "max_rewrites"):
                    if key not in payload and qs.get(key):
                        payload[key] = (qs.get(key) or [None])[0]
                if platform and "platform" not in payload:
                    payload["platform"] = platform
                from centers.content_generate_api import generate_content

                data = generate_content(payload)
                if data.get("success"):
                    plat = str(data.get("platform") or "douyin")
                    self._record_operation(
                        plat,
                        "content_generations",
                        {
                            "content_id": data.get("content_id"),
                            "task_id": data.get("content_id"),
                        },
                    )
            elif path_part == "content/run" and platform:
                result = self._run_content_gen(platform)
                self._log_content_run(platform, result)
                self._record_operation(platform, "content_generations", {"task_id": result.get("task_id")})
                # 后台线程追踪完成状态
                import threading
                def _wait_and_update(srv_self, plat, tid):
                    try:
                        task_id = tid
                        import time
                        # 直接等足够的时间让脚本完成
                        from centers.content_paths import content_output_base
                        output_dir = content_output_base()
                        max_wait = 120
                        for _ in range(max_wait):
                            time.sleep(1)
                            # 检查最新日期目录有没有产出文件（等所有5个文件都生成完）
                            if os.path.isdir(output_dir):
                                dates = sorted([d for d in os.listdir(output_dir) if d.count('-')==2 and os.path.isdir(os.path.join(output_dir, d))], reverse=True)
                                if dates:
                                    today_dir = os.path.join(output_dir, dates[0])
                                    files_in_dir = [f for f in os.listdir(today_dir) if os.path.isfile(os.path.join(today_dir, f))]
                                    # 至少要有主文件（friend circle等）和通用素材
                                    if len(files_in_dir) >= 2:
                                        # 且日志文件已稳定10秒
                                        break
                        # 最终扫描
                        files = []
                        if os.path.isdir(output_dir):
                            dates = sorted([d for d in os.listdir(output_dir) if d.count('-')==2 and os.path.isdir(os.path.join(output_dir, d))], reverse=True)
                            if dates:
                                today_dir = os.path.join(output_dir, dates[0])
                                for fname in sorted(os.listdir(today_dir)):
                                    fpath = os.path.join(today_dir, fname)
                                    if os.path.isfile(fpath):
                                        files.append(fpath)
                        records = srv_self._load_content_log()
                        for r in records:
                            if r.get("id") == task_id:
                                r["status"] = "completed"
                                r["output_files"] = files
                                r["summary"] = f"完成于 {time.strftime('%Y-%m-%d %H:%M:%S')}，共{len(files)}个文件"
                                break
                        srv_self._save_content_log(records)
                    except Exception as e:
                        print(f"[content/run] 后台更新失败: {e}")
                threading.Thread(target=_wait_and_update, args=(self, platform, result.get("task_id","")), daemon=True).start()
                data = {"success": True, **result}
            elif path_part == "content/preview":
                from centers.content_preview import load_preview_for_content_id

                content_id = (qs.get("content_id") or [None])[0]
                variant_id = (qs.get("variant_id") or [None])[0]
                if content_id:
                    data = load_preview_for_content_id(
                        content_id,
                        variant_id=variant_id,
                    )
                else:
                    data = {"success": False, "error": "缺少 content_id 参数"}
            elif path_part == "content/file":
                file_path = (qs.get("path") or [None])[0]
                if file_path:
                    from centers.content_preview import resolve_content_output_path

                    ok, abs_path = resolve_content_output_path(file_path)
                    if ok:
                        with open(abs_path, 'r', encoding='utf-8') as f:
                            content = f.read()
                        data = {"success": True, "content": content, "path": abs_path, "size": os.path.getsize(abs_path)}
                    else:
                        data = {"success": False, "error": f"文件路径不在允许范围内 {abs_path}"}
                else:
                    data = {"success": False, "error": "缺少 path 参数"}
            elif path_part == "content/rules":
                # GET: 读取规则文件
                rules_path = PATHS.get("rules_main", os.path.join(RULES, "文案编辑规则-v2.3.md"))
                if not os.path.isfile(rules_path):
                    rules_path = os.path.join(WORKSPACE, "文案编辑规则-v2.3.md")
                rules_extras_path = PATHS.get("rules_ops", os.path.join(RULES, "运营规则手册.md"))
                if not os.path.isfile(rules_extras_path):
                    rules_extras_path = os.path.join(WORKSPACE, "运营规则手册.md")
                content = ""
                if os.path.isfile(rules_path):
                    with open(rules_path, 'r', encoding='utf-8') as f:
                        content = f.read()
                extras = ""
                if os.path.isfile(rules_extras_path):
                    with open(rules_extras_path, 'r', encoding='utf-8') as f:
                        extras = f.read()
                data = {"success": True, "rules": content, "extras": extras, "path": rules_path}
            elif path_part == "content/rules/save":
                # POST: 保存规则文件
                content_length = int(self.headers.get('Content-Length', 0))
                if content_length > 0:
                    post_body = self.rfile.read(content_length).decode('utf-8')
                    payload = json.loads(post_body)
                    content = payload.get("content", "")
                    filepath = payload.get("path", "")
                    if not filepath:
                        filepath = PATHS.get("rules_main", os.path.join(RULES, "文案编辑规则-v2.3.md"))
                    # 安全检查：只允许保存到 workspace 下
                    allowed_dir = os.path.expanduser("~/.openclaw/workspace")
                    abs_fp = os.path.abspath(filepath)
                    if abs_fp.startswith(os.path.abspath(allowed_dir) + "/"):
                        with open(abs_fp, 'w', encoding='utf-8') as f:
                            f.write(content)
                        data = {"success": True, "path": abs_fp}
                    else:
                        data = {"success": False, "error": f"保存路径不在允许范围内"}
                else:
                    data = {"success": False, "error": "缺少请求体"}
            elif path_part == "operation/log":
                content_length = int(self.headers.get("Content-Length", 0))
                if content_length > 0:
                    post_body = self.rfile.read(content_length).decode("utf-8")
                    payload = json.loads(post_body)
                    plat = payload.get("platform", "")
                    op_type = payload.get("type", "")
                    extra = payload.get("extra", {}) or {}
                    account_id = payload.get("account_id", "")
                    self._ac.reload_from_disk()
                    if plat and account_id:
                        self._ac.record_operation(
                            plat,
                            op_type or "other",
                            account_id=account_id,
                            details=extra if isinstance(extra, dict) else {"raw": extra},
                        )
                    elif plat:
                        self._record_operation(plat, op_type, extra)
                    data = {"success": True}
                else:
                    data = {"success": False, "error": "缺少请求体"}
            elif path_part == "operation/logs/export":
                self._ac.reload_from_disk()
                data = {
                    "success": True,
                    **self._query_operations_log_from_qs(qs, page_size=10000),
                }
            elif path_part == "operation/logs":
                self._ac.reload_from_disk()
                data = self._query_operations_log_from_qs(qs)
            elif path_part == "account/list":
                self._ac.reload_from_disk()
                data = self._ac.to_dict()
            elif path_part == "operation/stats":
                data = self._get_operation_stats()
            elif path_part == "cooldown/rules":
                rules_path = os.path.join(os.path.dirname(__file__), "..", "xhs_ops", "cooldown_rules.json")
                if os.path.isfile(rules_path):
                    with open(rules_path, 'r', encoding='utf-8') as f:
                        raw = json.load(f)
                    # 支持 ?platform=xiaohongshu 过滤（v2.0 多平台格式）
                    if platform and "platforms" in raw:
                        plat_rules = raw["platforms"].get(platform, {})
                        if plat_rules:
                            data = {
                                "_format_version": raw.get("_format_version", "2.0"),
                                "_platform": platform,
                                "_label": plat_rules.get("label", platform),
                                "rules": plat_rules.get("rules", {}),
                                "rate_limit": plat_rules.get("rate_limit", raw.get("rate_limit", {})),
                                "time_windows": plat_rules.get("time_windows", {}),
                                "_all_platforms": list(raw.get("platforms", {}).keys()),
                            }
                        else:
                            data = {"error": f"平台 {platform} 在 cooldown_rules.json 中未找到", "available": list(raw.get("platforms", {}).keys())}
                    else:
                        # 不传 platform 则返回完整结构（兼容旧前端）
                        data = raw
                else:
                    data = {"error": "cooldown_rules.json not found"}
            elif path_part == "risk/overview":
                account_data = self._get_account()
                ops_data = self._get_operation_stats()
                data = {
                    "account": account_data,
                    "ops": ops_data,
                    "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                }
            elif path_part.startswith("intent/"):
                data = self._handle_intent_api(path_part, qs, platform)
        except Exception as e:
            data = {"success": False, "error": str(e)}
        self.wfile.write(json.dumps(data, ensure_ascii=False).encode())

    def _handle_intent_api(self, path_part, qs, platform):
        """意向客户获取中心 API"""
        ic = get_intent_center(vocab_center=self._vc)
        owner_id = self._auth_owner_id()
        content_length = int(self.headers.get("Content-Length", 0))
        post_body = ""
        payload = {}
        if content_length > 0:
            post_body = self.rfile.read(content_length).decode("utf-8")
            try:
                payload = json.loads(post_body) if post_body else {}
            except Exception:
                payload = {}

        sub = path_part[len("intent/"):]
        campaign_id = (qs.get("id") or qs.get("campaign_id") or [None])[0]
        if not campaign_id and payload.get("campaign_id"):
            campaign_id = payload.get("campaign_id")
        import_id = (qs.get("import_id") or [None])[0] or payload.get("import_id")

        if sub == "overview":
            return ic.overview(owner_id=owner_id)
        if sub == "campaigns":
            return {"campaigns": ic.list_campaigns(owner_id=owner_id)}
        if sub == "campaign" and campaign_id:
            camp, err = self._auth_require_campaign(ic, campaign_id)
            if err:
                return err
            return ic.campaign_with_stats(camp)
        if sub == "campaign/add":
            return ic.add_campaign(payload, owner_id=self._auth_record_owner())
        if sub == "campaign/update" and campaign_id:
            camp, err = self._auth_require_campaign(ic, campaign_id)
            if err:
                return err
            return ic.update_campaign(campaign_id, payload)
        if sub.startswith("data/"):
            rest = sub[len("data/") :].replace(".json", "")
            parts = [p for p in rest.split("/") if p]
            cid = parts[0] if parts else rest
            _, err = self._auth_require_campaign(ic, cid)
            if err:
                return err
            source_id = (qs.get("source") or [""])[0]
            if not source_id and len(parts) > 1:
                source_id = parts[1]
            return ic.get_realtime_data(cid, source_id)
        if sub == "imports":
            if campaign_id:
                _, err = self._auth_require_campaign(ic, campaign_id)
                if err:
                    return err
            return {"imports": ic.list_imports(campaign_id or "")}
        if sub == "import/template":
            from centers.intent.csv_import import csv_template_header

            return {"success": True, "csv": csv_template_header()}
        if sub == "import" and self.command == "POST":
            cid = campaign_id or payload.get("campaign_id")
            if not cid:
                return {"success": False, "error": "缺少 campaign_id"}
            _, err = self._auth_require_campaign(ic, cid)
            if err:
                return err
            return ic.save_import(cid, payload)
        if sub == "import" and import_id:
            return ic.get_import(import_id)
        if sub == "vocab/optimize":
            if not import_id:
                return {"success": False, "error": "缺少 import_id"}
            apply = payload.get("apply") or (qs.get("apply") or ["0"])[0] in ("1", "true", "yes")
            return ic.optimize_vocab(import_id, apply=apply)
        if sub == "vocab/list":
            names = self._auth_filter_vocab_names(self._vc.list())
            summary = self._vc.to_dict()
            if owner_id:
                summary = {k: v for k, v in summary.items() if k in names}
            return {"list": names, "summary": summary}
        if sub == "campaign/create-from-vocab":
            payload = dict(payload)
            payload["owner_id"] = self._auth_record_owner()
            return ic.create_from_vocab(payload)
        if sub == "feedback" and self.command == "GET":
            cid = campaign_id or payload.get("campaign_id") or (qs.get("campaign_id") or [None])[0]
            if not cid:
                return {"success": False, "error": "缺少 campaign_id"}
            _, err = self._auth_require_campaign(ic, cid)
            if err:
                return err
            source_id = (qs.get("source") or [payload.get("source_id") or "main"])[0]
            tier = (qs.get("tier") or [payload.get("tier") or ""])[0]
            return ic.get_feedback_bundle(cid, source_id, tier)
        if sub == "feedback/update" and self.command == "POST":
            cid = payload.get("campaign_id")
            if cid:
                _, err = self._auth_require_campaign(ic, cid)
                if err:
                    return err
            return ic.update_record_feedback(payload)
        if sub == "feedback/submit-samples" and self.command == "POST":
            cid = campaign_id or payload.get("campaign_id")
            if not cid:
                return {"success": False, "error": "缺少 campaign_id"}
            _, err = self._auth_require_campaign(ic, cid)
            if err:
                return err
            source_id = payload.get("source_id") or payload.get("source") or "main"
            return ic.submit_feedback_samples(cid, source_id, payload)
        if sub == "campaign/start" and self.command == "POST":
            cid = campaign_id or payload.get("campaign_id")
            if not cid:
                return {"success": False, "error": "缺少 campaign_id"}
            _, err = self._auth_require_campaign(ic, cid)
            if err:
                return err
            source_id = payload.get("source_id") or payload.get("source") or "main"
            return ic.start_campaign_acquisition(cid, source_id, payload)
        if sub == "campaign/pause" and self.command == "POST":
            cid = campaign_id or payload.get("campaign_id")
            if not cid:
                return {"success": False, "error": "缺少 campaign_id"}
            _, err = self._auth_require_campaign(ic, cid)
            if err:
                return err
            source_id = payload.get("source_id") or payload.get("source") or "main"
            return ic.pause_campaign_acquisition(cid, source_id, payload)
        if sub == "campaign/sync-data" and self.command == "POST":
            return self._sync_intent_data(payload)
        if sub == "campaign/sync-lead" and self.command == "POST":
            return self._sync_intent_lead(payload)
        if sub == "campaign/sync-progress" and self.command == "POST":
            return self._sync_intent_progress(payload)
        return {"success": False, "error": f"未知意向中心操作: {sub}"}

    def _sync_intent_data(self, payload: dict) -> dict:
        """本地 Mac 采集完成后回写实时数据到服务器。"""
        import json as _json
        campaign_id = payload.get("campaign_id") or ""
        source_id = payload.get("source_id") or "main"
        realtime = payload.get("realtime")  # 实时数据 dict
        if not campaign_id:
            return {"success": False, "error": "缺少 campaign_id"}
        if not isinstance(realtime, dict):
            return {"success": False, "error": "缺少 realtime 数据"}
        from centers.intent.center import IntentCenter, _load_json_file, _resolve_data_path
        ic = IntentCenter()
        # 把完整的实时数据写入 DB，并保留 JSON 快照兼容旧页面
        camp, err = self._auth_require_campaign(ic, campaign_id)
        if err:
            return err
        from centers.intent import db as _db
        try:
            _db.init_db()
            _db.sync_realtime_snapshot(campaign_id, source_id, realtime)
        except Exception as e:
            print(f"[sync_intent_data] DB 写入失败: {e}")
        sources = ic._campaign_sources(camp)
        if source_id and source_id != "main":
            sources = [s for s in sources if str(s.get("id") or "main") == source_id]
        for src in sources:
            path = _resolve_data_path(src.get("data_url", ""), campaign_id)
            if not path:
                continue
            import os as _os
            _os.makedirs(_os.path.dirname(path), exist_ok=True)
            existing = _load_json_file(path) or {}
            merged = dict(realtime)
            if str(existing.get("status") or "").lower() == "paused":
                merged["status"] = "paused"
            elif not merged.get("status"):
                merged["status"] = "running"
            with open(path, "w", encoding="utf-8") as f:
                _json.dump(merged, f, ensure_ascii=False, indent=2)
        return {"success": True, "campaign_id": campaign_id, "source_id": source_id}

    def _sync_intent_lead(self, payload: dict) -> dict:
        """本地 Mac 逐条上传意向用户到服务器 DB。"""
        campaign_id = payload.get("campaign_id") or ""
        source_id = payload.get("source_id") or "main"
        level = str(payload.get("level") or "").strip()
        lead = payload.get("lead")
        if not campaign_id:
            return {"success": False, "error": "缺少 campaign_id"}
        if level not in ("high", "medium", "low", "possible", "scanned"):
            return {"success": False, "error": f"无效 level: {level}"}
        if not isinstance(lead, dict):
            return {"success": False, "error": "缺少 lead 数据"}
        from centers.intent.center import IntentCenter
        ic = IntentCenter()
        _, err = self._auth_require_campaign(ic, campaign_id)
        if err:
            return err
        from centers.intent import db as _db
        try:
            _db.init_db()
            _db.upsert_lead(campaign_id, source_id, level, lead)
        except Exception as e:
            return {"success": False, "error": f"DB 写入失败: {e}"}
        return {"success": True, "campaign_id": campaign_id, "source_id": source_id, "level": level}

    def _sync_intent_progress(self, payload: dict) -> dict:
        """同步采集进度（不含 leads 全量）。"""
        campaign_id = payload.get("campaign_id") or ""
        source_id = payload.get("source_id") or "main"
        if not campaign_id:
            return {"success": False, "error": "缺少 campaign_id"}
        from centers.intent.center import IntentCenter
        ic = IntentCenter()
        _, err = self._auth_require_campaign(ic, campaign_id)
        if err:
            return err
        progress = payload.get("progress") if isinstance(payload.get("progress"), dict) else {}
        status = str(payload.get("status") or "running")
        from centers.intent import db as _db
        from datetime import datetime
        try:
            _db.init_db()
            _db.upsert_run(
                campaign_id,
                source_id,
                status=status,
                high_target=int(progress.get("highTarget") or 100),
                high_count=int(progress.get("highCount") or 0),
                medium_count=int(progress.get("mediumCount") or 0),
                low_count=int(progress.get("lowCount") or 0),
                possible_count=int(progress.get("possibleCount") or 0),
                feeds_scanned=int(progress.get("feedsScanned") or 0),
                total_comments=int(progress.get("totalComments") or 0),
                round=int(progress.get("round") or 0),
                current_post=str(progress.get("currentPost") or ""),
                update_time=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            )
        except Exception as e:
            return {"success": False, "error": f"DB 写入失败: {e}"}
        return {"success": True, "campaign_id": campaign_id, "source_id": source_id}

    def _get_vocab(self):
        """词库中心"""
        import os
        from urllib.parse import parse_qs
        qs = parse_qs(self.path.split("?")[1]) if "?" in self.path else {}
        name = (qs.get("name") or [None])[0]
        if name:
            try:
                if not self._auth_vocab_accessible(name):
                    return {"success": False, "error": "无权访问该词库"}
                v = self._vc.load(name)
                # 如果请求 stats=1，附加关键词统计分析
                if qs.get("stats") or qs.get("stat"):
                    # 词库→实时数据文件映射
                    vocab_data_map = {
                        "central_ac": industry("中央空调", "实时数据.json"),
                        "social_security": industry("社保", "实时数据.json"),
                        "enterprise": industry("企业社保", "实时数据_企业.json"),
                        "lobster": industry("龙虾", "实时数据.json"),
                    }
                    realtime_path = vocab_data_map.get(name, "")
                    if realtime_path and os.path.isfile(realtime_path):
                        stats = self._vc.keyword_stats(name, realtime_path)
                        v["keyword_stats"] = stats
                    else:
                        v["keyword_stats"] = {}
                return v
            except FileNotFoundError:
                return {"error": f"词库不存在: {name}", "available": self._auth_filter_vocab_names(self._vc.list())}
        names = self._auth_filter_vocab_names(self._vc.list())
        summary = self._vc.to_dict()
        if self._auth_owner_id():
            summary = {k: v for k, v in summary.items() if k in names}
        return {"list": names, "summary": summary}

    def _read_post_json(self):
        content_length = int(self.headers.get("Content-Length", 0))
        if content_length <= 0:
            return {}
        try:
            post_body = self.rfile.read(content_length).decode("utf-8")
            return json.loads(post_body) if post_body else {}
        except Exception:
            return {}

    def _handle_vocab_generate(self, qs):
        """POST /api/centers/vocab/generate — AI 根据业务描述生成词库"""
        payload = self._read_post_json()
        if not payload and qs:
            for k, v in qs.items():
                payload[k] = v[0] if len(v) == 1 else v
        try:
            from centers.vocab.generator import generate_vocab_from_description, slugify_vocab_id

            desc = (payload.get("business_description") or payload.get("description") or "").strip()
            business = (payload.get("business") or "").strip()
            vocab_id = (payload.get("vocab_id") or "").strip()
            extra = (payload.get("extra_hints") or "").strip()
            preview_only = payload.get("preview") in (True, "true", "1", 1) or (
                (qs.get("preview") or ["0"])[0] in ("1", "true", "yes")
            )

            result = generate_vocab_from_description(
                desc,
                business=business,
                vocab_id=vocab_id or slugify_vocab_id(desc[:24]),
                extra_hints=extra,
            )
            vid = result["vocab_id"]
            vocab = result["vocab"]
            vocab.setdefault("owner", self._auth_record_owner())

            if preview_only:
                return {
                    "success": True,
                    "preview": True,
                    "vocab_id": vid,
                    "vocab": vocab,
                    "summary": self._vocab_summary_one(vid, vocab),
                }

            overwrite = payload.get("overwrite") in (True, "true", "1", 1)
            # 如果 ID 已存在且未显式设置 overwrite，自动覆盖（防止生成后丢失）
            if not overwrite and os.path.isfile(os.path.join(_VOCAB_DIR, f"{vid}.json")):
                overwrite = True
            saved = self._vc.save(vid, vocab, overwrite=overwrite)
            out = {
                "success": True,
                "preview": False,
                "vocab_id": vid,
                "vocab": vocab,
                "summary": self._vocab_summary_one(vid, vocab),
                **saved,
            }

            if payload.get("create_campaign") in (True, "true", "1", 1):
                from centers.intent.center import get_intent_center

                ic = get_intent_center(self._vc)
                camp = ic.create_from_vocab(
                    {
                        "vocab_id": vid,
                        "name": payload.get("campaign_name") or "",
                        "description": payload.get("campaign_description") or desc,
                        "high_target": payload.get("high_target") or 100,
                        "platforms": payload.get("platforms") or ["xiaohongshu"],
                        "owner_id": self._auth_record_owner(),
                    }
                )
                out["campaign"] = camp.get("campaign")
            return out
        except Exception as e:
            return {"success": False, "error": str(e)}

    def _handle_vocab_save(self, qs):
        """POST /api/centers/vocab/save — 保存词库 JSON"""
        payload = self._read_post_json()
        try:
            from centers.vocab.generator import normalize_vocab

            vid = (payload.get("vocab_id") or payload.get("name") or "").strip()
            vocab = payload.get("vocab")
            if not vid or not isinstance(vocab, dict):
                return {"success": False, "error": "需要 vocab_id 与 vocab 对象"}
            normalized = normalize_vocab(vocab, vocab_id=vid)
            vocab_path = os.path.join(_VOCAB_DIR, f"{vid}.json")
            if os.path.isfile(vocab_path) and not self._auth_vocab_accessible(vid):
                return {"success": False, "error": "无权修改该词库"}
            normalized.setdefault("owner", self._auth_record_owner())
            overwrite = payload.get("overwrite") in (True, "true", "1", 1)
            # 如果 ID 已存在且未显式设置 overwrite，自动覆盖（防止保存后丢失）
            if not overwrite and os.path.isfile(os.path.join(_VOCAB_DIR, f"{vid}.json")):
                overwrite = True
            saved = self._vc.save(vid, normalized, overwrite=overwrite)
            out = {"success": True, "vocab_id": vid, "summary": self._vocab_summary_one(vid, normalized), **saved}
            if payload.get("create_campaign") in (True, "true", "1", 1):
                from centers.intent.center import get_intent_center

                ic = get_intent_center(self._vc)
                camp = ic.create_from_vocab(
                    {
                        "vocab_id": vid,
                        "name": payload.get("campaign_name") or "",
                        "high_target": payload.get("high_target") or 100,
                        "platforms": payload.get("platforms") or ["xiaohongshu"],
                        "owner_id": self._auth_record_owner(),
                    }
                )
                out["campaign"] = camp.get("campaign")
            return out
        except Exception as e:
            return {"success": False, "error": str(e)}

    def _vocab_summary_one(self, vid: str, vocab: dict) -> dict:
        kws = vocab.get("keywords") or {}
        return {
            "id": vid,
            "name": vocab.get("name", vid),
            "description": vocab.get("description", ""),
            "business": vocab.get("business", ""),
            "search_keywords_count": len(vocab.get("search_keywords") or []),
            "keywords_count": {
                "high": len((kws.get("high") or {})),
                "medium": len((kws.get("medium") or {})),
                "low": len((kws.get("low") or {})),
                "ban": len(kws.get("ban") or []),
            },
        }

    def _run_content_gen(self, platform):
        """执行内容生产任务，返回结果"""
        import subprocess, os, tempfile
        workspace = os.path.expanduser("~/.openclaw/workspace")
        # 按平台选择执行脚本
        scripts = {
            "xiaohongshu":  "python3 platforms/xiaohongshu/tasks/content_gen.py",
            "douyin":       "python3 platforms/douyin/tasks/content_gen.py",
            "pengyouquan":  "python3 platforms/pengyouquan/tasks/content_gen.py",
            "gongzhonghao": "python3 platforms/gongzhonghao/tasks/content_gen.py",
        }
        script = scripts.get(platform)
        if not script:
            return {"task_id": None, "error": f"未知平台: {platform}"}
        # 异步触发（不等待完成）
        log_path = industry(platform, "content_gen_last.log")
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        subprocess.Popen(
            f"cd {workspace} && {script} > {log_path} 2>&1 &".format(script=script, log=log_path),
            shell=True
        )
        task_id = datetime.now().strftime("%Y%m%d%H%M%S")
        return {"task_id": f"{platform}_{task_id}", "script": script}

    def _get_operation_stats(self):
        """获取各平台操作统计数据"""
        stats_path = os.path.join(os.path.dirname(__file__), "operation_stats.json")
        if os.path.isfile(stats_path):
            with open(stats_path, 'r', encoding='utf-8') as f:
                stats = json.load(f)
            owner = self._auth_owner_id()
            file_owner = stats.get("owner")
            if owner and file_owner and file_owner != owner:
                return {"owner": owner, "filtered": True, "platforms": {}, "total": {}}
            return stats
        # 默认初始化
        stats = {
            "platforms": {},
            "total": {
                "search_times": 0,
                "page_views": 0,
                "comments_posted": 0,
                "content_generations": 0,
                "risk_triggers": 0
            },
            "last_update": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }
        return stats

    def _query_operations_log_from_qs(self, qs, page_size=None):
        """从 query string 解析参数并查询各账号 operations_log。"""

        def _first(key, default=None):
            vals = qs.get(key)
            return vals[0] if vals else default

        try:
            page = max(1, int(_first("page", 1) or 1))
        except (TypeError, ValueError):
            page = 1
        if page_size is None:
            try:
                page_size = max(1, min(500, int(_first("page_size", 50) or 50)))
            except (TypeError, ValueError):
                page_size = 50
        else:
            page_size = max(1, min(10000, int(page_size)))

        date_to = _first("date_to")
        if date_to and len(date_to) <= 10:
            date_to = date_to + "T23:59:59"

        return self._ac.query_operations_log(
            platform=_first("platform"),
            account_id=_first("account_id"),
            op_type=_first("type"),
            date_from=_first("date_from"),
            date_to=date_to,
            keyword=_first("keyword"),
            page=page,
            page_size=page_size,
        )

    def _record_operation(self, platform, op_type, extra=None):
        """记录平台操作，自动更新 operation_stats.json"""
        import time
        stats_path = os.path.join(os.path.dirname(__file__), "operation_stats.json")
        stats = self._get_operation_stats()
        if "platforms" not in stats or platform not in stats["platforms"]:
            return
        p = stats["platforms"][platform]
        if op_type in p:
            p[op_type] = p.get(op_type, 0) + 1
        # 总计数
        if "total" not in stats:
            stats["total"] = {}
        stats["total"][op_type] = stats["total"].get(op_type, 0) + 1
        # 日志
        if "operations_log" in p:
            if not isinstance(p["operations_log"], list):
                p["operations_log"] = []
            p["operations_log"].append({
                "type": op_type,
                "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "extra": extra or {}
            })
            # 只保留最近500条
            if len(p["operations_log"]) > 500:
                p["operations_log"] = p["operations_log"][-500:]
        stats["last_update"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(stats_path, 'w', encoding='utf-8') as f:
            json.dump(stats, f, ensure_ascii=False, indent=2)
        return stats
    
    def _record_risk(self, platform, code, extra=None):
        """记录风控事件"""
        stats_path = os.path.join(os.path.dirname(__file__), "operation_stats.json")
        stats = self._get_operation_stats()
        if "platforms" not in stats or platform not in stats["platforms"]:
            return
        p = stats["platforms"][platform]
        p["risk_triggers"] = p.get("risk_triggers", 0) + 1
        p["last_risk_time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        p["last_risk_code"] = str(code)
        if "total" not in stats:
            stats["total"] = {}
        stats["total"]["risk_triggers"] = stats["total"].get("risk_triggers", 0) + 1
        if isinstance(p.get("operations_log"), list):
            p["operations_log"].append({
                "type": "risk_trigger",
                "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "extra": {"code": str(code), **(extra or {})}
            })
            if len(p["operations_log"]) > 500:
                p["operations_log"] = p["operations_log"][-500:]
        stats["last_update"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(stats_path, 'w', encoding='utf-8') as f:
            json.dump(stats, f, ensure_ascii=False, indent=2)
    
    def _get_config(self):
        """配置中心数据"""
        platforms = {}
        for p in CONFIG_HUB.platforms():
            try:
                cfg = CONFIG_HUB.register(p)
                d = {
                    "chrome_ports": cfg.get("chrome.ports"),
                    "export_base": cfg.get("paths.export_base"),
                    "data_files": cfg.data_file("realtime_json"),
                    "acquisition": cfg.get("acquisition"),
                    "keywords_count": cfg.keywords_count() if hasattr(cfg, 'keywords_count') else {"high":0,"medium":0,"low":0},
                    "search_keywords_count": cfg.search_keywords_count() if hasattr(cfg, 'search_keywords_count') else len(cfg.get("search_keywords", [])),
                }
                platforms[p] = d
            except Exception as e:
                platforms[p] = {"error": str(e)}

        return {
            "platforms": platforms,
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

    def _get_account(self):
        """账号中心数据（多账号）"""
        try:
            self._ac.reload_from_disk()
            data = self._auth_filter_account_data(self._ac.to_dict())
            data["time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            return data
        except Exception as e:
            return {"error": str(e), "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}

    def _get_task_detail(self):
        """任务中心 — 全平台任务清单（技术明细）"""
        # 从项目中收集所有关联的子任务 ID
        all_project_tasks = {}  # task_id -> list of project names
        for proj in PROJECT_CENTER.list_projects():
            for st in proj.get("sub_tasks", []):
                tid = st.get("id")
                if tid:
                    all_project_tasks.setdefault(tid, [])
                    all_project_tasks[tid].append(proj.get("name", "?"))

        # 从配置中心和账号中心读取每个任务的技术细节
        task_registry = []

        for p in CONFIG_HUB.platforms():
            # 确保账号中心已加载该平台
            if p not in self._ac._rules:
                try:
                    self._ac.load_platform(p)
                except:
                    pass
            cfg = CONFIG_HUB.register(p) if hasattr(CONFIG_HUB, 'register') else None
            rules = self._ac._rules.get(p, {})

            # ── 根据平台动态生成任务 ──
            if p == 'xiaohongshu':
                task_registry.extend(self._xhs_tasks(p, cfg, rules, all_project_tasks))
            elif p == 'douyin':
                task_registry.extend(self._dy_tasks(p, cfg, rules, all_project_tasks))
            else:
                task_registry.extend(self._generic_tasks(p, cfg, rules, all_project_tasks))

        return {
            "tasks": task_registry,
            "count": len(task_registry),
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

    # ══════════════════════════════════════════
    #  平台任务注册
    # ══════════════════════════════════════════

    def _xhs_tasks(self, p, cfg, rules, all_project_tasks):
        """小红书平台任务清单"""
        tasks = []
        acq = cfg.get("acquisition", {})

        tid = "acquisition"
        tasks.append({
            "id": tid, "name": "意向用户采集", "platform": p,
            "type": "自动执行", "weight": "重量级",
            "enabled": acq.get("enabled", False),
            "script": "platforms/xiaohongshu/tasks/acquisition.py",
            "entry": "run_analysis()",
            "in_projects": all_project_tasks.get(tid, []),
            "last_run": "—", "last_result": "—",
            "config": {
                "🎯 高意向目标": f'{acq.get("target_high","?")}条',
                "📄 每轮帖子": f'{acq.get("max_feeds_per_round","?")}篇',
                "🔄 滚动轮数": f'{acq.get("max_scroll_rounds","?")}轮',
                "⏱️ 时间限制": f'{acq.get("time_limit_days","?")}天',
                "🔧 子任务": "fill_red_ids（补小红书号）",
            },
            "limits": {
                "⏳ 翻页间隔": f'{rules.get("browser",{}).get("page_load_interval","?")}秒',
                "🚫 同标签导航上限": f'{rules.get("browser",{}).get("navigation_rules",{}).get("spa_same_tab_limit","?")}次',
                "💬 评论间隔": f'{rules.get("comment",{}).get("min_interval","?")}秒',
            },
            "dependencies": [], "triggers": ["fill_red_ids"],
        })

        tid2 = "fill_red_ids"
        fill = cfg.get("fill_red_ids", {})
        tasks.append({
            "id": tid2, "name": "补小红书号(red_id)", "platform": p,
            "type": "子任务", "weight": "轻量级",
            "enabled": fill.get("enabled", True),
            "script": "xhs_ops/fill_ac_red_ids.py",
            "entry": "run_fill(data_ref, no_stdout_title, max_users)",
            "in_projects": all_project_tasks.get(tid2, []),
            "last_run": "—", "last_result": "—",
            "config": {
                "📦 每批条数": f'{fill.get("max_per_run","?")}条',
                "🛑 休息": f'每{fill.get("batch_size","?")}条休{fill.get("rest_seconds",[5,10])[0]}~{fill.get("rest_seconds",[5,10])[1]}秒',
                "🔌 Chrome端口": f'优先{(cfg.get("chrome.ports") or ["?"])[0]}',
            },
            "limits": {},
            "dependencies": ["acquisition"], "triggers": [],
        })

        tid3 = "comment_ops"
        cr = rules.get("comment", {})
        ir = rules.get("interaction", {})
        tasks.append({
            "id": tid3, "name": "评论引流", "platform": p,
            "type": "自动执行", "weight": "常规级",
            "enabled": False,
            "script": "xhs_ops/xhs_operator.py",
            "entry": "CDP 评论到 feed",
            "in_projects": all_project_tasks.get(tid3, []),
            "last_run": "—", "last_result": "—",
            "config": {
                "💬 每日上限": f'≤{cr.get("max_per_day","?")}条',
                "⏱️ 间隔": f'{cr.get("min_interval","?")}秒',
                "🆕 新号上限": f'{cr.get("new_account_limit","?")}条',
                "🔍 搜索关键词": f'{len(cfg.get("search_keywords",[]))}个',
            },
            "limits": {
                "👍 点赞日上限": f'{ir.get("like_max_per_day","?")}次',
                "👍 点赞间隔": f'{ir.get("like_interval",[10,30])[0]}~{ir.get("like_interval",[10,30])[1]}秒',
                "⭐ 收藏日上限": f'{ir.get("collect_max_per_day","?")}次',
                "📄 浏览页时上限": f'{ir.get("page_view_max_per_hour","?")}页',
            },
            "dependencies": [], "triggers": ["fill_author_ids"],
        })

        tid4 = "fill_author_ids"
        tasks.append({
            "id": tid4, "name": "补作者信息(author_id)", "platform": p,
            "type": "子任务", "weight": "轻量级",
            "enabled": False,
            "script": "xhs_ops/fill_author_ids.py",
            "entry": "CDP 导航帖子页 → __INITIAL_STATE__",
            "in_projects": all_project_tasks.get(tid4, []),
            "last_run": "—", "last_result": "—",
            "config": {
                "📦 每批条数": "3条",
                "🛑 休息间隔": "每3条休息10~15秒",
                "🕐 定时": "02:00 每天",
            },
            "limits": {},
            "dependencies": ["comment_ops"], "triggers": [],
        })
        return tasks

    def _dy_tasks(self, p, cfg, rules, all_project_tasks):
        """抖音平台任务清单"""
        tasks = []
        acq = cfg.get("acquisition", {})

        tid = "dy_acquisition"
        rc = cfg.get("risk_control", {})
        comment_cfg = rc.get("comment", {})
        api_cfg = rc.get("api", {})
        tasks.append({
            "id": tid, "name": "视频采集", "platform": p,
            "type": "自动执行", "weight": "重量级",
            "enabled": acq.get("enabled", False),
            "script": "platforms/douyin/tasks/acquisition.py",
            "entry": "DouYinAcquisition().run()",
            "in_projects": all_project_tasks.get(tid, []),
            "last_run": "—", "last_result": "—",
            "config": {
                "🎯 高意向目标": f'{acq.get("target_high","?")}条',
                "📄 每轮视频": f'{acq.get("max_feeds_per_round","?")}条',
                "⏱️ 时间限制": f'{acq.get("time_limit_days","?")}天',
                "🔑 搜索关键词": f'{cfg.search_keywords_count()}个',
                "🗂 关键词库": f'高{cfg.keywords_count()["high"]}/中{cfg.keywords_count()["medium"]}/低{cfg.keywords_count()["low"]}',
            },
            "limits": {
                "⏳ 翻页间隔": f'{rc.get("browser",{}).get("page_load_interval_seconds","?")}秒',
                "💬 评论日限": f'{comment_cfg.get("max_per_day","?")}条',
                "💬 评论间隔": f'{comment_cfg.get("min_interval_seconds","?")}秒',
                "📡 API QPS": f'{api_cfg.get("qps","?")}',
                "📡 API 日限": f'{api_cfg.get("per_day","?")}次',
            },
            "dependencies": [], "triggers": ["dy_fill_user"],
        })

        tid2 = "dy_fill_user"
        tasks.append({
            "id": tid2, "name": "补用户ID", "platform": p,
            "type": "子任务", "weight": "轻量级",
            "enabled": cfg.get("fill_user_ids", {}).get("enabled", True),
            "script": "platforms/douyin/tasks/fill_user_ids.py",
            "entry": "CDP 导航用户主页 → __INITIAL_STATE__",
            "in_projects": all_project_tasks.get(tid2, []),
            "last_run": "—", "last_result": "—",
            "config": {
                "📦 每批条数": f'{cfg.get("fill_user_ids",{}).get("max_per_run","?")}条',
                "🛑 休息": f'每{cfg.get("fill_user_ids",{}).get("batch_size","?")}条休{cfg.get("fill_user_ids",{}).get("rest_seconds",[5,10])[0]}~{cfg.get("fill_user_ids",{}).get("rest_seconds",[5,10])[1]}秒',
                "🔌 Chrome端口": f'优先{(cfg.get("chrome.ports") or ["?"])[0]}',
            },
            "limits": {},
            "dependencies": ["dy_acquisition"], "triggers": [],
        })
        return tasks

    def _generic_tasks(self, p, cfg, rules, all_project_tasks):
        """通用平台任务（日后扩展）"""
        return [{
            "id": "generic_" + p, "name": "数据采集", "platform": p,
            "type": "自动执行", "weight": "常规级",
            "enabled": False,
            "script": f"platforms/{p}/tasks/acquisition.py",
            "entry": "待实现",
            "in_projects": [],
            "last_run": "—", "last_result": "—",
            "config": {"⚠️": "该平台尚未实现具体任务"},
            "limits": {},
            "dependencies": [], "triggers": [],
        }]


    def _get_overall(self):
        """全局概览"""
        return {
            "platforms": CONFIG_HUB.platforms(),
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

    def _get_content(self):
        """内容产生中心 - 按平台汇总内容产出"""
        records = self._load_content_log()
        result = {}
        # 收集各平台统计
        for r in records:
            pl = r.get("platform", "unknown")
            if pl not in result:
                result[pl] = {"content_count": 0, "total_tasks": 0, "last_content": "", "enabled_tasks": [], "planned": ""}
            result[pl]["total_tasks"] += 1
            if r.get("status") == "completed":
                result[pl]["content_count"] += 1
            # 更新最后产出时间
            t = r.get("trigger_time", "")
            if t and (not result[pl]["last_content"] or t > result[pl]["last_content"]):
                result[pl]["last_content"] = t
            # 收集产出文件数
            files = r.get("output_files", [])
            if files:
                # 最近一次完成任务的产出
                pass
        # 补上配置中心中注册但尚无记录的平台
        for pl in CONFIG_HUB.platforms():
            if pl not in result:
                result[pl] = {"content_count": 0, "total_tasks": 0, "enabled_tasks": [], "last_content": "", "planned": ""}
        return {"platforms": result}

    CONTENT_LOG_FILE = os.environ.get(
        "OPENCLAW_CONTENT_LOG",
        os.path.join(_STATIC_DIR, "content_log.json"),
    )

    def _load_content_log(self):
        """加载内容生产历史记录"""
        try:
            if os.path.exists(self.CONTENT_LOG_FILE):
                with open(self.CONTENT_LOG_FILE, 'r', encoding='utf-8') as f:
                    return json.load(f)
        except:
            pass
        return []

    def _save_content_log(self, records):
        """保存内容生产记录"""
        try:
            with open(self.CONTENT_LOG_FILE, 'w', encoding='utf-8') as f:
                json.dump(records, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[content_log] 保存失败: {e}")

    def _log_content_run(self, platform, result):
        """记录一次内容生产启动"""
        import time
        records = self._load_content_log()
        entry = {
            "id": result.get("task_id", f"{platform}_{int(time.time())}"),
            "platform": platform,
            "trigger_time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "status": "running",  # running / completed / failed
            "script": result.get("script", ""),
            "output_files": [],
            "summary": "",
        }
        records.insert(0, entry)
        self._save_content_log(records)

    def _get_content_log(self):
        """返回所有历史记录（含从输出文件目录扫描的补充信息）"""
        from centers.content_paths import _normalize_date, content_output_base
        from centers.content_publish_link import list_links_by_content_id

        from centers.content_preview import enrich_content_log_record

        records = self._load_content_log()
        by_content_id = list_links_by_content_id()
        # 补充扫描目标目录，检查哪些记录已有输出文件
        base_dir = content_output_base()
        for rec in records:
            enrich_content_log_record(rec, base=base_dir)
            cid = rec.get("id")
            if cid and cid in by_content_id:
                rec["publish_tasks"] = by_content_id[cid].get("publish_tasks") or []
                if by_content_id[cid].get("source_md"):
                    rec["source_md"] = by_content_id[cid]["source_md"]
            # 尝试从任务ID解析日期 (platform_YYYYMMDD...)
            tid = rec.get("id", "")
            parts = tid.split("_")
            date_str = None
            if len(parts) >= 2 and len(parts[1]) >= 8:
                date_str = parts[1][:8]
            date_dir = _normalize_date(date_str) if date_str else None
            if date_dir:
                dir_path = os.path.join(base_dir, date_dir)
                if os.path.isdir(dir_path):
                    files = []
                    total_bytes = 0
                    for fn in os.listdir(dir_path):
                        fp = os.path.join(dir_path, fn)
                        if os.path.isfile(fp):
                            sz = os.path.getsize(fp)
                            files.append({"name": fn, "size": sz})
                            total_bytes += sz
                    if files:
                        rec["output_dir"] = dir_path
                        rec["output_files"] = files
                        rec["total_bytes"] = total_bytes
                        rec["status"] = "completed"
        return {"records": records, "total": len(records)}

    def _get_local_current_task(self, preferred_campaign_id: str = "") -> dict:
        """按登录用户匹配本地采集任务（不受账号 owner 标签过滤影响）。"""
        from centers.auth.http import check_auth

        user = check_auth(self)
        if not user:
            return {"has_task": False, "message": "未登录，无法查询任务"}

        owner_id = self._auth_owner_id()
        preferred = (preferred_campaign_id or "").strip()

        ic = get_intent_center(vocab_center=self._vc)
        allowed_cids = None
        if owner_id:
            allowed_cids = {
                c.get("id") for c in ic.list_campaigns(owner_id=owner_id) if c.get("id")
            }

        self._ac.reload_from_disk()
        snapshot = self._ac.to_dict()
        candidates: list[tuple[int, str, str, str, dict]] = []

        for platform, block in snapshot.items():
            if platform in ("time",) or not isinstance(block, dict):
                continue
            for account_id, acc in (block.get("accounts") or {}).items():
                if acc.get("status") != "active":
                    continue
                for task_id, task in (acc.get("tasks") or {}).items():
                    cfg = task.get("config") or {}
                    if cfg.get("runtime") != "local":
                        continue
                    cid = (cfg.get("campaign_id") or cfg.get("intent_campaign_id") or "").strip()
                    if allowed_cids is not None:
                        if cid and cid not in allowed_cids:
                            camp = ic.get_campaign(cid)
                            if not camp or camp.get("owner_id") != owner_id:
                                continue
                        elif not cid:
                            continue
                    score = 0
                    if preferred and cid == preferred:
                        score = 5
                    elif task.get("run_state") == "running":
                        score = 3
                    elif task.get("run_state") == "paused":
                        score = 2
                    elif task.get("enabled"):
                        score = 1
                    candidates.append((score, platform, account_id, task_id, task))

        if not candidates:
            return {
                "has_task": False,
                "message": "暂无本地采集任务，请先在网页看板点击「下载本地控制器」或「启动意向」",
            }

        candidates.sort(key=lambda x: -x[0])
        _, platform, account_id, task_id, task = candidates[0]
        cfg = task.get("config") or {}

        package = self._build_task_package(platform, account_id, task_id)
        if package.get("success") is False:
            return {"has_task": False, "error": package.get("error") or "任务包构建失败"}

        vocab = package.get("vocab") or {}
        campaign = package.get("campaign") or {}
        campaign_id = cfg.get("campaign_id") or cfg.get("intent_campaign_id") or campaign.get("id") or ""
        source_id = cfg.get("source_id") or platform
        keywords = vocab.get("search_keywords") or []

        progress: dict = {}
        if campaign_id:
            try:
                camp_full = ic.get_campaign(campaign_id)
                if camp_full:
                    camp_stats = ic.campaign_with_stats(camp_full)
                    for s in camp_stats.get("sources_stats") or []:
                        sid = str(s.get("source_id") or s.get("platform") or "")
                        if sid == source_id or not progress:
                            progress = {
                                "status": s.get("status") or "unknown",
                                "high": int(s.get("high") or 0),
                                "medium": int(s.get("medium") or 0),
                                "low": int(s.get("low") or 0),
                                "high_target": int(s.get("high_target") or 100),
                                "progress_pct": int(s.get("progress_pct") or 0),
                                "feeds_scanned": int(s.get("feeds_scanned") or 0),
                                "total_comments": int(s.get("total_comments") or 0),
                                "update_time": s.get("update_time") or "",
                                "source": "server",
                            }
            except Exception:
                pass

        run_state = task.get("run_state") or "idle"
        state_label = {"running": "采集中", "paused": "已暂停", "idle": "待命"}.get(
            run_state, run_state
        )

        return {
            "has_task": True,
            "platform": platform,
            "account_id": account_id,
            "task_id": task_id,
            "task_type": task.get("type") or "",
            "task_name": cfg.get("name") or task.get("type") or task_id,
            "run_state": run_state,
            "run_state_label": state_label,
            "project_id": cfg.get("project_id") or "",
            "project_name": cfg.get("project_name") or campaign.get("name") or "",
            "campaign_id": campaign_id,
            "campaign_name": campaign.get("name") or cfg.get("project_name") or "",
            "source_id": source_id,
            "intent_detail_url": (
                f"/centers/意向数据明细.html?campaign_id={campaign_id}&source={source_id}"
                if campaign_id
                else ""
            ),
            "vocab_id": vocab.get("id") or cfg.get("vocab_id") or "",
            "vocab_name": vocab.get("name") or cfg.get("vocab_id") or "",
            "keyword_count": len(keywords),
            "keywords_preview": keywords[:8],
            "progress": progress,
        }

    def _build_task_package(self, platform: str, account_id: str, task_id: str) -> dict:
        """构建完整任务包：skill + 词库 + 执行配置，供桌面客户端使用"""
        import os
        import yaml

        # 1. 获取任务配置
        acc = self._ac.get_account(platform, account_id) or {}
        task = (acc.get("tasks") or {}).get(task_id) or {}
        if not task:
            return {"success": False, "error": f"任务不存在: {platform}/{account_id}/{task_id}"}

        config = dict(task.get("config") or {})
        task_type = task.get("type", "search")
        skill_id = config.get("skill_id") or ""

        # 2. 获取 skill 指令（本地采集强制读取标准 Skill 包）
        skill_info: dict = {}
        skills_bundle: dict = {}
        try:
            from skills.library.loader import is_local_collection_task, prepare_local_acquisition

            if is_local_collection_task(task_type, config):
                prep = prepare_local_acquisition(platform, task_type, config)
                if not prep.get("ok"):
                    return {
                        "success": False,
                        "error": prep.get("error") or "本地采集 Skill 未就绪",
                    }
                config = prep.get("config") or config
                bundle = prep.get("skills") or {}
                shared = bundle.get("shared") or {}
                plat_skill = bundle.get("platform") or {}
                skill_info = plat_skill
                skills_bundle = {
                    "shared": {
                        "id": shared.get("id"),
                        "name": shared.get("name"),
                        "path": shared.get("path"),
                        "content": shared.get("content"),
                    },
                    "platform": {
                        "id": plat_skill.get("id"),
                        "name": plat_skill.get("name"),
                        "path": plat_skill.get("path"),
                        "content": plat_skill.get("content"),
                    },
                    "paths": bundle.get("paths") or [],
                }
            else:
                import yaml

                registry_path = os.path.join(
                    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "skills", "library", "registry.yaml"
                )
                if os.path.isfile(registry_path):
                    with open(registry_path, encoding="utf-8") as f:
                        registry = yaml.safe_load(f) or {}
                    plat_skills = (registry.get("platforms") or {}).get(platform, {}).get("skills") or []
                    for s in plat_skills:
                        if skill_id and s.get("id") == skill_id:
                            match = True
                        elif s.get("task_type") == task_type or task_type in (s.get("task_types") or []):
                            match = True
                        else:
                            match = False
                        if match:
                            skill_path = s.get("path", "")
                            if skill_path:
                                full_skill_path = os.path.join(
                                    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                    skill_path
                                )
                                if os.path.isfile(full_skill_path):
                                    with open(full_skill_path, encoding="utf-8") as f:
                                        skill_content = f.read()
                                    skill_info = {
                                        "id": s.get("id"),
                                        "name": s.get("name"),
                                        "path": skill_path,
                                        "content": skill_content,
                                    }
                            break
        except Exception as e:
            if (
                str(config.get("runtime") or "").lower() == "local"
                and str(task_type or "").lower() in ("acquisition", "search")
            ):
                return {"success": False, "error": f"Skill 加载失败: {e}"}

        # 3. 获取词库数据（任务 config 无 vocab_id 时从关联活动补全）
        vocab_data = {}
        campaign_id = config.get("campaign_id") or config.get("intent_campaign_id") or ""
        vocab_id = (config.get("vocab_id") or "").strip()
        if not vocab_id and campaign_id:
            try:
                from centers.intent.center import IntentCenter
                camp = IntentCenter().get_campaign(campaign_id) or {}
                vocab_id = (camp.get("vocab_id") or "").strip()
                if vocab_id:
                    config = dict(config)
                    config["vocab_id"] = vocab_id
            except Exception:
                pass
        if vocab_id:
            try:
                from centers.vocab import VocabCenter
                vc = VocabCenter()
                vocab_raw = vc.load(vocab_id)
                vocab_data = {
                    "id": vocab_id,
                    "name": vocab_raw.get("name", vocab_id),
                    "search_keywords": vc.search_keywords(vocab_id),
                    "keywords": vc.keywords(vocab_id),
                    "ban_keywords": vc.ban_keywords(vocab_id),
                    "title_filters": vc.title_filters(vocab_id),
                }
            except Exception:
                pass

        # 4. 获取活动配置（如果有关联活动）
        campaign_data = {}
        if campaign_id:
            try:
                from centers.intent.center import IntentCenter
                ic = IntentCenter()
                camp = ic.get_campaign(campaign_id)
                if camp:
                    campaign_data = {
                        "id": campaign_id,
                        "name": camp.get("name", ""),
                        "description": camp.get("description", ""),
                        "vocab_id": camp.get("vocab_id") or "",
                        "platforms": (camp.get("config") or {}).get("platforms", []),
                    }
            except Exception:
                pass

        # 5. 构建任务路由信息
        from centers.tasks.center import _TASK_ROUTING
        routing = (_TASK_ROUTING.get(platform) or {}).get(task_type) or {}

        return {
            "success": True,
            "task": {
                "platform": platform,
                "account_id": account_id,
                "task_id": task_id,
                "type": task_type,
                "run_state": task.get("run_state", "idle"),
                "config": config,
            },
            "skill": skill_info,
            "skills": skills_bundle,
            "vocab": vocab_data,
            "campaign": campaign_data,
            "routing": {
                "module": routing.get("module", ""),
                "entry": routing.get("entry", ""),
                "skill": routing.get("skill", ""),
            },
            "server_url": self._server_url(),
        }

    def _server_url(self) -> str:
        """获取服务器外部访问地址"""
        host = self.headers.get("Host", "localhost:8898")
        return f"http://{host}"

    def _serve_download_file(self, path: str, *, head_only: bool = False) -> None:
        """短链下载：/download/OpenClaw.dmg → installer/mac/OpenClaw.dmg"""
        name = os.path.basename(self._clean_path(path))
        mapping = {
            "OpenClaw.dmg": "mac/OpenClaw.dmg",
            "OpenClaw-Windows.zip": "windows/OpenClaw-Windows.zip",
            "launcher.py": "mac/launcher.py",
            "launcher-windows.py": "windows/launcher.py",
        }
        rel = mapping.get(name)
        if not rel:
            self.send_error(404, "File not found")
            return
        self._serve_installer_file(f"/installer/{rel}", head_only=head_only)

    def _serve_content_media(self, path: str, *, head_only: bool = False) -> None:
        """提供内容产出目录下的图片文件（供图文预览 inline 展示）。"""
        import mimetypes
        from urllib.parse import parse_qs

        qs = parse_qs(path.split("?", 1)[1]) if "?" in path else {}
        file_path = (qs.get("path") or [None])[0]
        if not file_path:
            self.send_error(400, "missing path")
            return

        from centers.content_preview import is_image_path, resolve_content_output_path

        ok, abs_path = resolve_content_output_path(file_path)
        if not ok or not is_image_path(abs_path):
            self.send_error(404, "File not found")
            return

        mime_type, _ = mimetypes.guess_type(abs_path)
        if not mime_type:
            mime_type = "application/octet-stream"

        try:
            size = os.path.getsize(abs_path)
            self.send_response(200)
            self.send_header("Content-Type", mime_type)
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", "private, max-age=300")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            if head_only:
                return
            with open(abs_path, "rb") as f:
                while True:
                    chunk = f.read(1024 * 1024)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
        except OSError:
            self.send_error(500, "Failed to read file")

    def _serve_installer_file(self, path: str, *, head_only: bool = False) -> None:
        """提供安装包文件下载"""
        import mimetypes

        clean = self._clean_path(path)
        if ".." in clean:
            self.send_error(403, "Forbidden")
            return

        installer_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "installer",
        )
        if not clean.startswith("/installer/"):
            self.send_error(404, "File not found")
            return
        rel_path = clean[len("/installer/") :]
        file_path = os.path.join(installer_dir, rel_path)

        if not os.path.isfile(file_path):
            self.send_error(404, "File not found")
            return

        mime_type, _ = mimetypes.guess_type(file_path)
        if not mime_type:
            mime_type = "application/octet-stream"

        try:
            size = os.path.getsize(file_path)
            self.send_response(200)
            self.send_header("Content-Type", mime_type)
            self.send_header("Content-Length", str(size))
            self.send_header(
                "Content-Disposition",
                f'attachment; filename="{os.path.basename(file_path)}"',
            )
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            if head_only:
                return
            with open(file_path, "rb") as f:
                while True:
                    chunk = f.read(1024 * 1024)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            self.send_error(500, "Internal Server Error")


def run_server(port=8898):
    import os as _os
    from socketserver import ThreadingMixIn

    class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
        daemon_threads = True

    _os.environ.setdefault("OPENCLAW_NODE", "server")
    _os.environ.setdefault("OPENCLAW_CDP_PORT", "9222")
    from centers.tasks.runner import get_task_runner

    get_task_runner(get_account_center())
    try:
        from centers.tasks.task_log import compact_log_file

        rec = compact_log_file()
        if rec.get("before_bytes", 0) > rec.get("after_bytes", 0):
            print(
                f"[server] 任务日志已压缩 {rec['before_bytes']} -> {rec['after_bytes']} bytes",
                flush=True,
            )
    except Exception as e:
        print(f"[server] task log compact: {e}", flush=True)
    try:
        from skills.account_ops.browser_registry import reconcile_browsers

        rec = reconcile_browsers(log_orphans=True)
        if rec.get("closed_orphan_count"):
            print(
                f"[server] 启动时已关闭 {rec['closed_orphan_count']} 个多余 Chrome，"
                f"当前运行任务 {rec['running_tasks']} 个",
                flush=True,
            )
    except Exception as e:
        print(f"[server] browser reconcile on start: {e}", flush=True)
    # [openclaw-admin] patch_routes (do not delete, auto-injected by /usr/local/share/openclaw-admin/inject.sh)
    try:
        import sys as _admin_sys
        if "/usr/local/share/openclaw-admin" not in _admin_sys.path:
            _admin_sys.path.insert(0, "/usr/local/share/openclaw-admin")
        import server_inject as _admin_sri
        _admin_sri.patch_routes(DashboardHandler)
    except Exception as _admin_err:
        print(f"[openclaw-admin] inject failed: {_admin_err}", flush=True)
    server = ThreadingHTTPServer(("0.0.0.0", port), DashboardHandler)
    print(f"\n🌐 龙虾看板")
    print(f"   http://localhost:{port}/看板.html")
    print(f"   http://localhost:{port}/modules.html")
    print(f"   http://localhost:{port}/arch.html")
    print(f"   http://localhost:{port}/龙虾/文件结构.html")
    print(f"   http://localhost:{port}/内容生产.html")
    print(f"   http://localhost:{port}/账号中心.html")
    print(f"   http://localhost:{port}/中央空调/看板.html")
    print(f"   /api/openclaw/file-tree")
    print(f"\n   API 端点:")
    print(f"   /api/centers/overview")
    print(f"   /api/centers/config")
    print(f"   /api/centers/account")
    print(f"   /api/centers/content/log")
    print(f"   /api/centers/account/task/toggle  (启动/停止 → Skill)")
    print(f"   /api/centers/account/task/hook     (Skill 钩子触发)")
    print(f"   /api/centers/account/task/hook/info")
    print(f"   /api/centers/account/task/status")
    print(f"   /api/centers/account/task/logs")
    print()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n👋 服务已停止")


if __name__ == "__main__":
    run_server()
