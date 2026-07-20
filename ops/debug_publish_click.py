#!/usr/bin/env python3
"""Debug xhs-publish-btn via CDP DOM pierce and attempt real publish."""
import base64
import json
import pathlib
import sys

sys.path.insert(0, "/root/.openclaw/workspace")
sys.path.insert(0, "/root/.openclaw/workspace/skills/xiaohongshuskills/scripts")

from cdp_publish import XiaohongshuPublisher
from platforms.xiaohongshu.tasks.publish_note import build_test_bundle


def pierce_find_publish(pub: XiaohongshuPublisher) -> dict:
    doc = pub._send("DOM.getDocument", {"depth": -1, "pierce": True})
    root_id = doc["root"]["nodeId"]

    def qsel(selector: str) -> int | None:
        r = pub._send("DOM.querySelector", {"nodeId": root_id, "selector": selector})
        return r.get("nodeId")

    host_id = qsel("xhs-publish-btn")
    if not host_id:
        return {"error": "no xhs-publish-btn"}

    pub._send("DOM.requestChildNodes", {"nodeId": host_id, "depth": -1, "pierce": True})
    desc = pub._send("DOM.describeNode", {"nodeId": host_id, "depth": -1, "pierce": True})

    hits = []

    def walk(node: dict) -> None:
        name = node.get("nodeName", "")
        val = node.get("nodeValue") or ""
        attrs = node.get("attributes") or []
        attr = {attrs[i]: attrs[i + 1] for i in range(0, len(attrs), 2)}
        text = attr.get("submit-text") or attr.get("title") or val
        if name == "#text" and val.strip() == "发布":
            hits.append({"kind": "text", "nodeId": node.get("nodeId")})
        if "发布" in str(text) or attr.get("submit-text") == "发布":
            hits.append({"kind": "node", "name": name, "nodeId": node.get("nodeId"), "attrs": attr})
        for ch in node.get("children") or []:
            walk(ch)
        if node.get("shadowRoots"):
            for sr in node["shadowRoots"]:
                walk(sr)
        if node.get("contentDocument"):
            walk(node["contentDocument"])

    walk(desc["node"])

    # also search all buttons with pierce querySelectorAll via runtime
    runtime_hits = pub._evaluate(
        r"""
(() => {
  function collect(root, out) {
    root.querySelectorAll('button, [role="button"], div, span').forEach(el => {
      const t = (el.textContent || '').replace(/\s+/g, ' ').trim();
      if (t === '发布' || t === '暂存离开') {
        const r = el.getBoundingClientRect();
        out.push({text:t, x:Math.round(r.x), y:Math.round(r.y), w:Math.round(r.width), h:Math.round(r.height), tag:el.tagName});
      }
    });
    root.querySelectorAll('*').forEach(el => { if (el.shadowRoot) collect(el.shadowRoot, out); });
  }
  const out = [];
  collect(document, out);
  return out;
})()
"""
    )

    box = pub._send("DOM.getBoxModel", {"nodeId": host_id})
    content = box.get("model", {}).get("content") or []
    host_rect = None
    if len(content) >= 8:
        xs = content[0::2]
        ys = content[1::2]
        host_rect = {
            "x": min(xs),
            "y": min(ys),
            "width": max(xs) - min(xs),
            "height": max(ys) - min(ys),
        }

    return {
        "host_id": host_id,
        "host_rect": host_rect,
        "pierce_hits": hits[:20],
        "runtime_hits": runtime_hits,
    }


def click_node_center(pub: XiaohongshuPublisher, node_id: int) -> None:
    box = pub._send("DOM.getBoxModel", {"nodeId": node_id})
    content = box.get("model", {}).get("content") or []
    xs = content[0::2]
    ys = content[1::2]
    cx = sum(xs) / len(xs)
    cy = sum(ys) / len(ys)
    for et in ("mousePressed", "mouseReleased"):
        pub._send(
            "Input.dispatchMouseEvent",
            {"type": et, "x": cx, "y": cy, "button": "left", "clickCount": 1},
        )


pub = XiaohongshuPublisher(port=9244, account_name="xiaohongshu_默认号")
pub.connect(reuse_existing_tab=True)
pub._send(
    "Emulation.setDeviceMetricsOverride",
    {"width": 1920, "height": 1080, "deviceScaleFactor": 1, "mobile": False},
)
b = build_test_bundle()
pub.publish(title=b["title"], content=b["content"], image_paths=b["image_paths"])

info = pierce_find_publish(pub)
print("PIERCE", json.dumps(info, ensure_ascii=False, indent=2))

clicked = False
for hit in info.get("runtime_hits") or []:
    if hit.get("text") == "发布":
        cx = hit["x"] + hit["w"] / 2
        cy = hit["y"] + hit["h"] / 2
        print(f"click runtime 发布 at {cx},{cy}")
        for et in ("mousePressed", "mouseReleased"):
            pub._send(
                "Input.dispatchMouseEvent",
                {"type": et, "x": cx, "y": cy, "button": "left", "clickCount": 1},
            )
        clicked = True
        break

if not clicked and info.get("host_rect"):
    hr = info["host_rect"]
    cx = hr["x"] + hr["width"] - 70
    cy = hr["y"] + hr["height"] / 2
    print(f"click host right at {cx},{cy}")
    for et in ("mousePressed", "mouseReleased"):
        pub._send(
            "Input.dispatchMouseEvent",
            {"type": et, "x": cx, "y": cy, "button": "left", "clickCount": 1},
        )

pub._sleep(3, minimum_seconds=2)

# maybe confirm dialog
confirm = pub._evaluate(
    r"""
(() => {
  function collect(root, out) {
    root.querySelectorAll('button, [role="button"], div, span').forEach(el => {
      const t = (el.textContent || '').replace(/\s+/g, ' ').trim();
      if (/确认发布|立即发布|确定|发布/.test(t) && t.length <= 8) {
        const r = el.getBoundingClientRect();
        if (r.width > 20 && r.height > 10) out.push({text:t, x:Math.round(r.x), y:Math.round(r.y), w:Math.round(r.width), h:Math.round(r.height)});
      }
    });
    root.querySelectorAll('*').forEach(el => { if (el.shadowRoot) collect(el.shadowRoot, out); });
  }
  const out = [];
  collect(document, out);
  return out;
})()
"""
)
print("CONFIRM", json.dumps(confirm, ensure_ascii=False, indent=2))
for hit in confirm or []:
    if hit.get("text") in ("确认发布", "立即发布", "确定", "发布"):
        cx = hit["x"] + hit["w"] / 2
        cy = hit["y"] + hit["h"] / 2
        print(f"click confirm {hit['text']} at {cx},{cy}")
        for et in ("mousePressed", "mouseReleased"):
            pub._send(
                "Input.dispatchMouseEvent",
                {"type": et, "x": cx, "y": cy, "button": "left", "clickCount": 1},
            )
        break

pub._sleep(5, minimum_seconds=3)
after = pub._evaluate(
    "() => ({url: location.href, body: (document.body.innerText||'').slice(0,500)})"
)
print("AFTER", json.dumps(after, ensure_ascii=False, indent=2))

path = pathlib.Path("/root/.openclaw/workspace/centers/tasks/qr_cache/after_publish2.png")
shot = pub._send("Page.captureScreenshot", {"format": "png"})
path.write_bytes(base64.b64decode(shot["data"]))
print("shot", path)
pub.disconnect()
