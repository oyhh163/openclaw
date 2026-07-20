"""
抖音 · 补用户ID工具
====================
占位：通过 CDP 导航用户主页提取 douyin_id。

后续实现参考：
  - xhs_ops/fill_ac_red_ids.py
  - 提取路径: __INITIAL_STATE__ → user → profile → userId

使用：
    from platforms.douyin.tasks.fill_user_ids import run_fill
    run_fill(data_ref=data_dict, no_stdout_title=True, max_users=50)
"""

import sys, os, json, time, random
from datetime import datetime

sys.path.insert(0, os.path.expanduser("~/.openclaw/workspace"))
from platforms.douyin.config import CONFIG as DY_CONFIG
from platforms.douyin.chrome import ChromeManager

_CHROME = ChromeManager()


def run_fill(data_ref=None, no_stdout_title=False, max_users=50):
    """
    补充抖音用户 ID（占位）
    
    参数同 xhs_ops/fill_ac_red_ids.py 的 run_fill
    """
    if not no_stdout_title:
        print("\n" + "=" * 50)
        print("🎬 抖音 · 补用户ID")
        print("=" * 50)

    print("  ⏳ 待实现：抖音用户 ID 提取逻辑")
    print(f"  max_users={max_users}, data_ref={'有' if data_ref else '无'}")

    return {
        "status": "not_implemented",
        "message": "抖音补用户ID功能待开发",
        "filled": 0,
        "total": 0,
    }


if __name__ == "__main__":
    run_fill(max_users=10)
