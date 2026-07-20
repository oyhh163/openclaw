#!/usr/bin/env python3
import json
import sys

sys.path.insert(0, "/root/.openclaw/workspace")
sys.path.insert(0, "/root/.openclaw/workspace/skills/xiaohongshuskills/scripts")

from cdp_publish import XiaohongshuPublisher

pub = XiaohongshuPublisher(port=9244, account_name="xiaohongshu_默认号")
pub.connect(reuse_existing_tab=True)
sc = pub._evaluate(
    '(() => { const el = document.querySelector(".scroll-container"); '
    'if (el) el.scrollTop = el.scrollHeight; return !!el; })()'
)
pub._sleep(1, minimum_seconds=0.5)
info = pub._evaluate(
    r"""
(() => {
  const sc = document.querySelector(".scroll-container");
  const out = [];
  if (sc) {
    sc.querySelectorAll("button, [role='button'], .d-button, div, span").forEach(el => {
      const t = (el.textContent || "").replace(/\s+/g, " ").trim();
      if (!t || t.length > 15) return;
      const r = el.getBoundingClientRect();
      if (r.width < 20 || r.height < 10) return;
      out.push({
        text: t,
        tag: el.tagName,
        y: Math.round(r.y),
        cls: (el.className || "").toString().slice(0, 80),
      });
    });
  }
  const all = [];
  document.querySelectorAll("*").forEach(el => {
    const t = (el.textContent || "").replace(/\s+/g, " ").trim();
    if (t === "发布" || t === "立即发布") {
      const r = el.getBoundingClientRect();
      all.push({ text: t, tag: el.tagName, y: Math.round(r.y), cls: (el.className || "").slice(0, 80) });
    }
  });
  return { scrolled: !!sc, buttons: out.sort((a, b) => b.y - a.y).slice(0, 40), publishExact: all };
})()
"""
)
print(json.dumps(info, ensure_ascii=False, indent=2))
pub.disconnect()
