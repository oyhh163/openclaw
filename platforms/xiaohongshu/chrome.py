"""
小红书平台 · Chrome 连接管理
=============================
统一管理 Chrome CDP 连接：端口检测、标签页创建/关闭、登录状态验证。
"""

import sys, os, json, time, random, urllib.request

# ---------- 默认端口 ----------
DEFAULT_PORTS = [18800, 9222]

# ---------- 延迟工具 ----------

def human_delay(a=2, b=5):
    time.sleep(random.uniform(a, b))

def short_delay():
    time.sleep(random.uniform(0.8, 2.0))

# ---------- 标签页管理 ----------

def get_tab_list(port):
    try:
        existing = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=5).read())
        return [p for p in existing if p.get("type") == "page" and "sw.js" not in p.get("url", "")]
    except Exception:
        return []

def create_temp_tab(port, url="about:blank"):
    req = urllib.request.Request(f"http://127.0.0.1:{port}/json/new", method="PUT")
    data = json.dumps({"url": url}).encode()
    resp = json.loads(urllib.request.urlopen(req, data=data, timeout=10).read())
    return resp["id"], resp

def close_tab_by_id(tab_id, port):
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/json/close/{tab_id}", method="PUT")
        urllib.request.urlopen(req, timeout=5)
        return True
    except:
        return False

def clean_extra_tabs(port, max_tabs=5):
    """清理多余标签页"""
    try:
        tabs = get_tab_list(port)
        if len(tabs) > max_tabs:
            for t in tabs[max_tabs:]:
                tid = t.get("id", "")
                if tid:
                    close_tab_by_id(tid, port)
            return len(tabs) - max_tabs
    except:
        pass
    return 0

# ---------- 端口检测 ----------

def detect_port(preferred_ports=None):
    """自动检测可用的 Chrome CDP 端口"""
    if preferred_ports is None:
        ports = DEFAULT_PORTS
    else:
        ports = preferred_ports
    for port in ports:
        if get_tab_list(port):
            return port
    return None

# ---------- 登录状态检查 ----------

def check_login(port):
    """检查指定端口的 Chrome 是否已登录小红书"""
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "skills", "xiaohongshuskills", "scripts"))
        from websockets.sync import client as ws_client
        
        tabs = get_tab_list(port)
        if not tabs:
            return False
        
        for tab in tabs:
            try:
                ws = ws_client.connect(f"ws://127.0.0.1:{port}/devtools/page/{tab['id']}", timeout=10)
                msg_id = [0]
                def ws_cmd(m, p=None):
                    msg_id[0] += 1
                    ws.send(json.dumps({"id": msg_id[0], "method": m, "params": p or {}}))
                    while True:
                        r = json.loads(ws.recv(timeout=10))
                        if "id" in r and r["id"] == msg_id[0]:
                            return r.get("result", {})
                ws_cmd("Page.enable")
                r = ws_cmd("Runtime.evaluate", {"expression": "document.cookie", "returnByValue": True})
                cookie = (r.get("result") or {}).get("value", "")
                ws.close()
                if isinstance(cookie, str) and "a1=" in cookie:
                    return True
            except:
                continue
        return False
    except ImportError:
        return False

# ---------- WebSocket 工具 ----------

def connect_ws(port, tab_info=None):
    """连接到一个标签页的 WebSocket，返回 ws 和 msg_id 包装"""
    if tab_info is None:
        _, tab_info = create_temp_tab(port)
    ws_url = tab_info.get("webSocketDebuggerUrl", 
                          f"ws://127.0.0.1:{port}/devtools/page/{tab_info['id']}")
    
    from websockets.sync import client as ws_client
    ws = ws_client.connect(ws_url, timeout=20)
    msg_id = [0]
    
    def ws_cmd(method, params=None):
        msg_id[0] += 1
        m_id = msg_id[0]
        ws.send(json.dumps({"id": m_id, "method": method, "params": params or {}}))
        while True:
            r = json.loads(ws.recv(timeout=20))
            if "id" in r and r["id"] == m_id:
                return r.get("result", {})
    
    ws_cmd("Page.enable")
    return ws, ws_cmd, msg_id
