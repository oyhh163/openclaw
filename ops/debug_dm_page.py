#!/usr/bin/env python3
"""Dump 小红书 /im 页面结构，用于调试未读私信识别。"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.request

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
SCRIPTS = os.path.join(WORKSPACE, "skills", "xiaohongshuskills", "scripts")
for p in (WORKSPACE, SCRIPTS):
    if os.path.isdir(p) and p not in sys.path:
        sys.path.insert(0, p)

PORT = int(os.environ.get("OPENCLAW_CDP_PORT", "9237"))
IM_URL = "https://www.xiaohongshu.com/im"

DUMP_JS = r"""
(() => {
  const norm = (s) => (s || "").replace(/\s+/g, " ").trim();
  const out = {
    url: location.href,
    title: document.title,
    bodyLen: norm(document.body && document.body.innerText || "").length,
    bodyPreview: norm(document.body && document.body.innerText || "").slice(0, 1200),
    tabs: [],
    rows: [],
    redDots: [],
  };

  document.querySelectorAll("button, [role='tab'], a, span, div").forEach((el) => {
    if (!(el instanceof HTMLElement) || !el.offsetParent) return;
    const t = norm(el.innerText);
    if (!t || t.length > 16) return;
    if (/私信|消息|陌生人|朋友|全部|未读|聊天|通知/.test(t)) {
      out.tabs.push({ text: t, tag: el.tagName, cls: String(el.className || "").slice(0, 80) });
    }
  });

  const all = document.querySelectorAll("*");
  for (const el of all) {
    if (!(el instanceof HTMLElement) || !el.offsetParent) continue;
    const rect = el.getBoundingClientRect();
    if (rect.width < 4 || rect.width > 30 || rect.height < 4 || rect.height > 30) continue;
    const st = getComputedStyle(el);
    const bg = (st.backgroundColor || "").toLowerCase();
    const t = norm(el.innerText);
    if (
      /^[1-9]\d{0,2}$/.test(t) ||
      bg.includes("255, 36") ||
      bg.includes("255,36") ||
      bg.includes("254, 44") ||
      bg.includes("ff2442")
    ) {
      out.redDots.push({
        text: t,
        bg,
        cls: String(el.className || "").slice(0, 80),
        w: Math.round(rect.width),
        h: Math.round(rect.height),
      });
    }
  }

  const seen = new Set();
  document.querySelectorAll("div, li, [role='listitem']").forEach((el) => {
    if (!(el instanceof HTMLElement) || !el.offsetParent) return;
    const text = norm(el.innerText);
    if (!text || text.length < 8 || text.length > 180) return;
    if (el.querySelectorAll("div, li").length > 8) return;
    if (!/(刚刚|分钟|小时|昨天|\d{1,2}:\d{2}|月|日|未读|条消息|你好|测试|私信)/.test(text)) return;
    const key = text.slice(0, 100);
    if (seen.has(key)) return;
    seen.add(key);
    out.rows.push({
      text: text.slice(0, 160),
      cls: String(el.className || "").slice(0, 100),
      childCount: el.children.length,
    });
  });

  out.rows = out.rows.slice(0, 40);
  out.redDots = out.redDots.slice(0, 30);
  return out;
})()
"""


def main() -> int:
    from websockets.sync import client as ws_client

    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/json/new?about:blank", method="PUT")
    tab = json.loads(urllib.request.urlopen(req, timeout=10).read())
    ws = ws_client.connect(tab["webSocketDebuggerUrl"], open_timeout=15)
    mid = 0

    def send(method: str, params: dict | None = None) -> dict:
        nonlocal mid
        mid += 1
        ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        while True:
            data = json.loads(ws.recv())
            if data.get("id") == mid:
                return data

    send("Runtime.enable")
    send("Page.enable")
    send("Page.navigate", {"url": IM_URL})
    for i in range(25):
        time.sleep(1)
        probe = send(
            "Runtime.evaluate",
            {
                "expression": "((document.body&&document.body.innerText)||'').length + '|' + location.href",
                "returnByValue": True,
            },
        )
        val = str(probe.get("result", {}).get("result", {}).get("value", ""))
        print(f"wait {i+1}s: {val[:80]}", flush=True)
        parts = val.split("|")
        if len(parts) == 2 and "xiaohongshu.com/im" in parts[1] and int(parts[0] or 0) > 200:
            break

    res = send("Runtime.evaluate", {"expression": DUMP_JS, "returnByValue": True})
    val = res.get("result", {}).get("result", {}).get("value")
    print(json.dumps(val, ensure_ascii=False, indent=2))
    ws.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
