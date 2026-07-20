#!/usr/bin/env python3
import sys
sys.path.insert(0, "/root/.openclaw/workspace/skills/xiaohongshuskills/scripts")
from cdp_publish import XiaohongshuPublisher

pub = XiaohongshuPublisher(port=9244, account_name="xiaohongshu_默认号")
pub.connect(reuse_existing_tab=True)
pub._navigate("https://creator.xiaohongshu.com/new/note-manager")
pub._sleep(4, minimum_seconds=2)
chunk = pub._evaluate(
    """
(() => {
  const body = document.body.innerText || '';
  const i = body.indexOf('[测试] OpenClaw');
  return i >= 0 ? body.slice(i, i + 400) : 'NOT FOUND';
})()
"""
)
print(chunk)
name = pub._evaluate(
    "document.querySelector('.name-box') && document.querySelector('.name-box').textContent || ''"
)
print("ACCOUNT:", name.strip())
pub.disconnect()
