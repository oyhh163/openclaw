#!/usr/bin/env python3
import json
import sys

sys.path.insert(0, "/root/.openclaw/workspace")
sys.path.insert(0, "/root/.openclaw/workspace/skills/xiaohongshuskills/scripts")

from cdp_publish import XiaohongshuPublisher, CDPError
from platforms.xiaohongshu.tasks.publish_note import build_test_bundle


def click_xy(pub, x, y):
    for et in ("mousePressed", "mouseReleased"):
        pub._send(
            "Input.dispatchMouseEvent",
            {"type": et, "x": float(x), "y": float(y), "button": "left", "clickCount": 1},
        )


def ax_publish_button(pub):
    pub._send("Accessibility.enable")
    tree = pub._send("Accessibility.getFullAXTree")
    for node in tree.get("nodes", []):
        name = (node.get("name", {}) or {}).get("value", "")
        role = (node.get("role", {}) or {}).get("value", "")
        if name == "发布" and role == "button":
            return node
    return None


def click_ax_button(pub, ax_node) -> bool:
    backend_id = ax_node.get("backendDOMNodeId")
    if not backend_id:
        return False
    resolved = pub._send("DOM.resolveNode", {"backendNodeId": backend_id})
    node_id = resolved.get("object", {}).get("nodeId")
    if not node_id:
        return False
    try:
        box = pub._send("DOM.getBoxModel", {"nodeId": node_id})
    except CDPError:
        return False
    content = box.get("model", {}).get("content") or []
    if len(content) < 8:
        return False
    xs, ys = content[0::2], content[1::2]
    cx, cy = sum(xs) / len(xs), sum(ys) / len(ys)
    print(f"[publish] click AX 发布 at ({cx:.0f}, {cy:.0f})")
    click_xy(pub, cx, cy)
    return True


def click_confirm_if_any(pub) -> None:
    pub._send("Accessibility.enable")
    tree = pub._send("Accessibility.getFullAXTree")
    for label in ("确认发布", "立即发布", "确定"):
        for node in tree.get("nodes", []):
            name = (node.get("name", {}) or {}).get("value", "")
            role = (node.get("role", {}) or {}).get("value", "")
            if name == label and role in ("button", "menuitem"):
                if click_ax_button(pub, node):
                    return


pub = XiaohongshuPublisher(port=9244, account_name="xiaohongshu_默认号")
pub.connect(reuse_existing_tab=True)
pub._send(
    "Emulation.setDeviceMetricsOverride",
    {"width": 1920, "height": 1080, "deviceScaleFactor": 1, "mobile": False},
)
bundle = build_test_bundle()
pub.publish(
    title=bundle["title"],
    content=bundle["content"],
    image_paths=bundle["image_paths"],
)

btn = ax_publish_button(pub)
print("BTN", json.dumps({k: btn.get(k) for k in ["backendDOMNodeId", "nodeId"]} if btn else {}, indent=2))
if not btn or not click_ax_button(pub, btn):
    raise SystemExit("failed to click publish")

pub._sleep(2, minimum_seconds=1)
click_confirm_if_any(pub)
pub._sleep(6, minimum_seconds=4)

url = pub._evaluate("location.href")
print("URL", url)

pub._navigate("https://creator.xiaohongshu.com/new/note-manager")
pub._sleep(4, minimum_seconds=2)
body = pub._evaluate("(document.body && document.body.innerText) || ''")
title = bundle["title"]
found = title[:20] in body or ("OpenClaw" in body and "发表连通" in body)
print("FOUND", found)
if found:
    i = body.find("OpenClaw")
    print(body[max(0, i - 30) : i + 180])

# check 审核中 tab
audit = "审核中" in body
print("HAS_AUDIT_TAB", audit)
pub.disconnect()
