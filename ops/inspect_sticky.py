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
  const sticky = [];
  document.querySelectorAll("*").forEach(el => {
    const st = getComputedStyle(el);
    if (st.position !== "sticky" && st.position !== "fixed") return;
    const r = el.getBoundingClientRect();
    if (r.height < 30) return;
    sticky.push({
      pos: st.position,
      tag: el.tagName,
      cls: (el.className || "").toString().slice(0, 100),
      y: Math.round(r.y),
      h: Math.round(r.height),
      html: el.outerHTML.slice(0, 800),
      text: (el.textContent || "").replace(/\s+/g, " ").trim().slice(0, 100),
    });
  });
  return sticky;
})()
"""
)
print(json.dumps(info, ensure_ascii=False, indent=2))
pub.disconnect()
