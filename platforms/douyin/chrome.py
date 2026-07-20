"""
抖音 · Chrome 连接管理
======================
检测已打开的 Chrome 远程调试端口，创建临时标签页。

核心逻辑：
  1. 优先检测 platforms/douyin/config.json 中配置的端口
  2. 自动回退到常见端口 (9222, 18800)
  3. 通过 CDP 创建/关闭临时标签页
  4. 校验是否登录（检查 cookie）
"""

import os, json, time, requests
from urllib.parse import urljoin


class ChromeManager:
    """抖音 Chrome 连接管理"""

    def __init__(self):
        self._config_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "config.json"
        )
        self._ports = []
        self._labels = {}
        self._load_config()

    def _load_config(self):
        """从配置读取端口"""
        if os.path.exists(self._config_path):
            try:
                with open(self._config_path, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                self._ports = cfg.get("chrome", {}).get("ports", [])
                self._labels = cfg.get("chrome", {}).get("label", {})
            except Exception:
                pass
        if not self._ports:
            self._ports = [9222, 18800]

    def detect_port(self):
        """检测可用的 Chrome 端口"""
        for port in self._ports:
            try:
                r = requests.get(f"http://127.0.0.1:{port}/json/version", timeout=3)
                if r.status_code == 200:
                    label = self._labels.get(str(port), f"Port:{port}")
                    print(f"[douyin/chrome] ✅ 已检测到 Chrome ({label}): {port}")
                    return port
            except requests.ConnectionError:
                continue
        print("[douyin/chrome] ⚠️ 未检测到 Chrome 实例")
        return None

    def is_logged_in(self, port):
        """检查抖音是否已登录"""
        try:
            resp = requests.get(f"http://127.0.0.1:{port}/json", timeout=5)
            tabs = resp.json()
            for tab in tabs:
                url = tab.get("url", "")
                if "douyin.com" in url and "passport" not in url:
                    return True
            return False
        except Exception:
            return False

    def create_tab(self, port, url="https://www.douyin.com/"):
        """创建临时标签页（遵守 max_concurrent_tabs 限制）"""
        # 检查当前标签页数量是否超限
        tabs = self.get_tabs(port)
        all_pages = [t for t in tabs if t.get("type") == "page"]
        max_tabs = 4
        try:
            import json as _json
            cfg_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config.json")
            if os.path.exists(cfg_path):
                with open(cfg_path, "r", encoding="utf-8") as f:
                    cfg = _json.load(f)
                max_tabs = cfg.get("risk_control", {}).get("browser", {}).get("max_concurrent_tabs", 4)
        except: pass
        
        if len(all_pages) >= max_tabs:
            print(f"[douyin/chrome] ⚠️ 标签页已达上限({max_tabs})，复用已有标签页")
            # 复用第一个页面标签页
            if all_pages:
                return all_pages[0].get("id")
            return None
        
        try:
            r = requests.put(
                f"http://127.0.0.1:{port}/json/new?{url}",
                timeout=5
            )
            if r.status_code == 200:
                tab = r.json()
                print(f"[douyin/chrome] ✅ 创建标签页({len(all_pages)+1}/{max_tabs}): {tab.get('id','')[:8]}...")
                return tab.get("id")
        except Exception as e:
            print(f"[douyin/chrome] ⚠️ 创建标签页失败: {e}")
        return None

    def close_tab(self, port, tab_id):
        """关闭标签页"""
        try:
            requests.get(
                f"http://127.0.0.1:{port}/json/close/{tab_id}",
                timeout=3
            )
        except Exception:
            pass

    def get_tabs(self, port):
        """获取所有标签页"""
        try:
            r = requests.get(f"http://127.0.0.1:{port}/json", timeout=5)
            return r.json()
        except Exception:
            return []

    def cdp_send(self, port, tab_id, method, params=None):
        """发送 CDP 命令（WebSocket）"""
        import websocket
        if params is None:
            params = {}
        payload = {
            "id": int(time.time() * 1000) % 100000,
            "method": method,
            "params": params,
        }
        ws_url = f"ws://127.0.0.1:{port}/devtools/page/{tab_id}"
        try:
            ws = websocket.create_connection(ws_url, timeout=15, origin="http://127.0.0.1")
            ws.send(json.dumps(payload))
            result = json.loads(ws.recv())
            ws.close()
            return result
        except Exception as e:
            print(f"[douyin/chrome] ⚠️ CDP 失败 ({method}): {e}")
            return {"error": str(e)}
