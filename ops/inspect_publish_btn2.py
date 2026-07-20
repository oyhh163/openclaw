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
  const out = [];
  document.querySelectorAll("[aria-label], [title], [data-tip], button, [role='button']").forEach(el => {
    const label = (el.getAttribute("aria-label") || el.getAttribute("title") || el.getAttribute("data-tip") || "").trim();
    const t = (el.textContent || "").replace(/\s+/g, " ").trim();
    if (!/发布|提交|发表|publish/i.test(label + t)) return;
    const r = el.getBoundingClientRect();
    out.push({
      label,
      text: t.slice(0, 30),
      tag: el.tagName,
      y: Math.round(r.y),
      x: Math.round(r.x),
      cls: (el.className || "").toString().slice(0, 80),
    });
  });
  const fixed = [];
  document.querySelectorAll("*").forEach(el => {
    const st = getComputedStyle(el);
    if (st.position !== "fixed" && st.position !== "sticky") return;
    const t = (el.textContent || "").replace(/\s+/g, " ").trim().slice(0, 40);
    const r = el.getBoundingClientRect();
    if (r.height < 20 || r.width < 40) return;
    fixed.push({ pos: st.position, text: t, y: Math.round(r.y), h: Math.round(r.height), cls: (el.className || "").slice(0, 60) });
  });
  return { labeled: out, fixed: fixed.slice(0, 25) };
})()
"""
)
print(json.dumps(info, ensure_ascii=False, indent=2))
pub.disconnect()
