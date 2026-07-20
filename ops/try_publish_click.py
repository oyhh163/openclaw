#!/usr/bin/env python3
import json
import sys

sys.path.insert(0, "/root/.openclaw/workspace")
sys.path.insert(0, "/root/.openclaw/workspace/skills/xiaohongshuskills/scripts")

from cdp_publish import XiaohongshuPublisher
from platforms.xiaohongshu.tasks.publish_note import build_test_bundle

SHADOW_WALK = r"""
(() => {
  function collect(root, out) {
    root.querySelectorAll('button, div, span').forEach(el => {
      const t = (el.textContent || '').replace(/\s+/g, ' ').trim();
      if (t === '发布' || t === '暂存离开' || t === '确认发布' || t === '立即发布') {
        const r = el.getBoundingClientRect();
        if (r.width >= 20 && r.height >= 10) {
          out.push({
            text: t,
            x: Math.round(r.x),
            y: Math.round(r.y),
            w: Math.round(r.width),
            h: Math.round(r.height),
            tag: el.tagName,
          });
        }
      }
    });
    root.querySelectorAll('*').forEach(el => {
      if (el.shadowRoot) collect(el.shadowRoot, out);
    });
  }
  const out = [];
  collect(document, out);
  return out;
})()
"""


def click_xy(pub: XiaohongshuPublisher, x: float, y: float) -> None:
    for et in ("mousePressed", "mouseReleased"):
        pub._send(
            "Input.dispatchMouseEvent",
            {"type": et, "x": x, "y": y, "button": "left", "clickCount": 1},
        )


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

btns = pub._evaluate(SHADOW_WALK)
print("BTNS", json.dumps(btns, ensure_ascii=False, indent=2))

publish_btn = next((b for b in btns if b["text"] == "发布"), None)
if publish_btn:
    cx = publish_btn["x"] + publish_btn["w"] / 2
    cy = publish_btn["y"] + publish_btn["h"] / 2
    print(f"click publish shadow {cx},{cy}")
    click_xy(pub, cx, cy)
else:
    host = pub._evaluate(
        """
(() => {
  const host = document.querySelector('xhs-publish-btn');
  if (!host) return null;
  const r = host.getBoundingClientRect();
  return {x: r.x + r.width - 70, y: r.y + r.height / 2};
})()
"""
    )
    print("fallback host click", host)
    if host:
        click_xy(pub, host["x"], host["y"])

pub._sleep(2, minimum_seconds=1)
confirm = pub._evaluate(SHADOW_WALK)
print("AFTER1", json.dumps(confirm, ensure_ascii=False, indent=2))
for btn in confirm:
    if btn["text"] in ("确认发布", "立即发布", "确定"):
        cx = btn["x"] + btn["w"] / 2
        cy = btn["y"] + btn["h"] / 2
        print(f"confirm click {btn['text']} {cx},{cy}")
        click_xy(pub, cx, cy)
        break

pub._sleep(6, minimum_seconds=4)
print("URL", pub._evaluate("location.href"))

pub._navigate("https://creator.xiaohongshu.com/new/note-manager")
pub._sleep(4, minimum_seconds=2)
body = pub._evaluate("(document.body && document.body.innerText) || ''")
found = "OpenClaw" in body and "发表连通" in body
print("NOTE_FOUND", found)
if found:
    idx = body.find("OpenClaw")
    print(body[max(0, idx - 50) : idx + 200])
pub.disconnect()
