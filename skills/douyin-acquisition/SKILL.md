---
name: DouYinAcquisitionSkill
description: |
  抖音视频采集与意向用户挖掘工具。
  支持：搜索视频、采集评论、意向分析、本地实时数据看板。
  业务场景：中央空调、家居装修等高客单价低频消费品。
metadata:
  trigger: 抖音搜索采集 / 抖音意向用户挖掘
  platform: douyin
---
# 抖音采集 Skill

## 概述
本 Skill 基于 CDP 协议连接抖音网页版，实现：
1. 搜索指定关键词视频
2. 采集视频评论
3. 意向用户标记（基于关键词 + AI 双重判定）
4. 实时数据写入 JSON 看板
5. 补全用户信息

## 架构位置
- Skill 目录：`skills/douyin-acquisition/`
- 主脚本：`scripts/douyin_acquisition.py`
- 平台配置：`platforms/douyin/config.py`
- 风控规则：`centers/accounts/platforms/douyin.py`
- 实时数据：`{export_base}/douyin/实时数据.json`
- 看板入口：四中心看板 → 抖音 Tab

## 依赖
- Chrome 已登录抖音网页版（douyin.com）
- Chrome 远程调试端口已开启（默认 18800 → 9222 回退）
- 中央空调专用 Chrome 实例（可混用小红书同端口）
- Python 3.8+

## 执行入口
```bash
cd ~/.openclaw/workspace
python3 -m skills.douyin-acquisition.scripts.douyin_acquisition
```

## 工作流程

### 1. 搜索视频
- 遍历 `platforms/douyin/config.py` 中的 `search_keywords`
- CDP `Page.navigate` → 抖音搜索页
- 解析视频列表（标题、作者、播放量、发布时间）
- 按播放量排序，优先高播放量视频
- 过滤：排除标题含 `ban` 关键词的视频

### 2. 采集评论
- 对每个视频，进入详情页
- 解析评论列表（用户名、评论内容、评论时间）
- 采集最新 N 条评论（默认每贴 200 条）
- CDP 滚动加载更多评论

### 3. 意向判定
使用与小红书相同的双层判定：

**第一层：关键词预筛**
- 高意向关键词：报价/多少钱/怎么联系/想买/推荐等（权重 0.65-0.85）
- 中意向关键词：怎么样/好用吗/值得吗/对比等（权重 0.45-0.65）
- 低意向关键词：不错/好看/可以等（权重 0.2-0.35）
- 排除关键词：已买/装好了/用了一年等

**第二层：综合评分**
- `keyword_score` = 匹配到的最高关键词权重
- `ai_score` = `keyword_score × 100`
- 评分 ≥65 → high, ≥50 → medium, ≥30 → low

### 4. 实时看板
- 格式与小红书看板一致
- 输出路径：`~/Desktop/销售话术/douyin/实时数据.json`
- 支持四中心看板自动展示

### 5. 补用户信息
- 从用户主页 `__INITIAL_STATE__` 提取 douyin ID
- 每批 5 条休息 5~10 秒
- 去重策略同小红书

## 风控注意事项
- 抖音风控比小红书严格，参数见 `platforms/douyin/config.py` 的 `risk_control`
- 操作时间窗口：10:00~22:00
- 评论上限：20条/天
- 页面加载间隔：≥3秒
- 关键词搜索不要过于频繁

## 与小红书的差异
| 维度 | 小红书 | 抖音 |
|------|--------|------|
| 搜索入口 | 笔记搜索 | 视频搜索 |
| 页面结构 | 单页 SPA | 抖音反爬更强 |
| 评论展示 | 全部展开 | 折叠+分页 |
| 用户主页 | userPageData | user/profile |
| 主要难点 | 会话级风控 | 设备指纹/IP限制 |

## 输出文件结构
```
📁 销售话术/
└── 📁 douyin/
    ├── 实时数据.json    # 看板数据
    ├── 运行日志.txt     # 详细日志
    └── 分析报告.txt     # 每日总结
```

## 测试方法
```bash
# 1. 检查 Chrome 是否就绪
cd ~/.openclaw/workspace && python3 -c "
from platforms.douyin.chrome import ChromeManager
cm = ChromeManager()
print(cm.detect_port())
"

# 2. 测试搜索
cd ~/.openclaw/workspace && python3 -c "
from platforms.douyin.tasks.acquisition import DouYinAcquisition
dy = DouYinAcquisition()
feeds = dy.search_feeds('中央空调 多少钱', max_results=3)
for f in feeds[:5]:
    print(f['title'], f['author'], f['play_count'])
"
```
