#!/usr/bin/env python3
import json
import sys

sys.path.insert(0, "/root/.openclaw/workspace")
sys.path.insert(0, "/root/.openclaw/workspace/skills/xiaohongshuskills/scripts")

from cdp_publish import XiaohongshuPublisher

pub = XiaohongshuPublisher(port=9244, account_name="xiaohongshu_默认号")
pub.connect(reuse_existing_tab=True)
info = pub._evaluate(
    r"""
(() => {
  const host = document.querySelector("xhs-publish-btn");
  if (!host) return { err: "no host" };
  const r = host.getBoundingClientRect();
  const root = host.shadowRoot;
  const inner = [];
  if (root) {
    root.querySelectorAll("*").forEach(el => {
      const t = (el.textContent || "").replace(/\s+/g, " ").trim();
      const ir = el.getBoundingClientRect();
      inner.push({
        text: t.slice(0, 20),
        tag: el.tagName,
        cls: (el.className || "").toString().slice(0, 80),
        y: Math.round(ir.y),
        w: Math.round(ir.width),
      });
    });
  }
  return {
    host: { y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height), x: Math.round(r.x) },
    submitText: host.getAttribute("submit-text"),
    disabled: host.getAttribute("submit-disabled"),
    hasShadow: !!root,
    inner: inner.slice(0, 30),
  };
})()
"""
)
print(json.dumps(info, ensure_ascii=False, indent=2))
pub.disconnect()
