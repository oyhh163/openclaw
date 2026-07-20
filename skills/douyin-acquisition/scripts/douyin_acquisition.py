"""
抖音 · 中央空调视频采集与分析
===============================
当前 Skill 主入口。

功能：
  1. 搜索抖音中央空调相关视频
  2. 采集视频评论
  3. 意向用户标记（关键词 + 评分）
  4. 实时数据写入看板

使用：
  cd ~/.openclaw/workspace && python3 skills/douyin-acquisition/scripts/douyin_acquisition.py

参数：
  --rounds N    采集轮数（默认 1）
  --feeds N     每轮搜索视频数（默认 5）
  --comments N  每贴最大评论数（默认 200）
"""

import sys, os
sys.path.insert(0, os.path.expanduser("~/.openclaw/workspace"))

from platforms.douyin.tasks.acquisition import DouYinAcquisition


def run_analysis(keywords=None, max_rounds=1, max_feeds=5, max_comments=200):
    """
    主入口函数
    
    参数:
        keywords: 自定义关键词列表（可选，不传则用配置中的 search_keywords）
        max_rounds: 采集轮数
        max_feeds: 每轮搜索视频数
        max_comments: 每贴最大评论数
    """
    dy = DouYinAcquisition()
    
    if keywords:
        # 临时覆盖搜索关键词
        from platforms.douyin.config import CONFIG
        CONFIG.set("search_keywords", keywords)
    
    dy.run(max_rounds=max_rounds, max_feeds=max_feeds, max_comments=max_comments)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="抖音中央空调意向用户采集")
    parser.add_argument("--rounds", type=int, default=1, help="采集轮数")
    parser.add_argument("--feeds", type=int, default=5, help="每轮视频数")
    parser.add_argument("--comments", type=int, default=200, help="每贴评论数")
    args = parser.parse_args()

    run_analysis(max_rounds=args.rounds, max_feeds=args.feeds, max_comments=args.comments)
