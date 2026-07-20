#!/bin/bash
# 导出中央空调意向用户数据到桌面CSV
# 双击或在终端运行即可

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
JSON_FILE="$SCRIPT_DIR/实时数据.json"
DESKTOP="$HOME/Desktop"

if [ ! -f "$JSON_FILE" ]; then
    echo "❌ 没找到实时数据文件: $JSON_FILE"
    echo "请确保采集脚本已运行。"
    read -p "按回车退出..."
    exit 1
fi

TIMESTAMP=$(date +%Y%m%d_%H%M%S)
CSV_PATH="$DESKTOP/中央空调意向用户_${TIMESTAMP}.csv"
SUMMARY_PATH="$DESKTOP/中央空调汇总报告_${TIMESTAMP}.txt"

python3 << PYEOF
import json, csv, os, sys
from datetime import datetime

# 加载数据
try:
    with open("$JSON_FILE", encoding="utf-8") as f:
        data = json.load(f)
except Exception as e:
    print(f"❌ 无法读取JSON: {e}")
    sys.exit(1)

p = data.get("progress", {})
high = data.get("high", [])
medium = data.get("medium", [])
low = data.get("low", [])

# ============= CSV导出 =============
csv_fields = ["nickname", "score", "time", "content", "source_post", "matched"]
csv_rows = []

for u in high:
    t = u.get("time", "")
    if isinstance(t, (int, float)) and t > 1000000000000:  # ms timestamp
        t = datetime.fromtimestamp(t / 1000).strftime("%Y-%m-%d %H:%M")
    else:
        t = str(t)[:16]
    csv_rows.append({
        "nickname": u.get("nickname", ""),
        "score": f"🔥 {u.get('score', '')}% 高意向",
        "time": t,
        "content": u.get("content", ""),
        "source_post": u.get("source_post", ""),
        "matched": ", ".join(u.get("matched", [])[:5]),
    })

for u in medium:
    t = u.get("time", "")
    if isinstance(t, (int, float)) and t > 1000000000000:
        t = datetime.fromtimestamp(t / 1000).strftime("%Y-%m-%d %H:%M")
    else:
        t = str(t)[:16]
    csv_rows.append({
        "nickname": u.get("nickname", ""),
        "score": f"👀 {u.get('score', '')}% 中意向",
        "time": t,
        "content": u.get("content", ""),
        "source_post": u.get("source_post", ""),
        "matched": "",
    })

# 写入CSV
with open("$CSV_PATH", "w", newline="", encoding="utf-8-sig") as f:
    writer = csv.DictWriter(f, fieldnames=csv_fields)
    writer.writeheader()
    writer.writerows(csv_rows)

# ============= 汇总报告 =============
lines = [
    "=" * 55,
    "  中央空调 · 意向用户采集 汇总报告",
    f"  生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
    "=" * 55,
    "",
    f"📊 采集进度：{p.get('round', 0)}轮 | {p.get('feedsScanned', 0)}篇帖子 | {p.get('totalComments', 0)}条评论",
    f"",
    f"🔥 高意向用户：{len(high)}人",
    f"👀 中意向用户：{len(medium)}人",
    f"💬 低意向用户：{len(low)}人",
    "",
]

if high:
    lines += ["—" * 55, "🔥 高意向用户（按评分从高到低）:", ""]
    for i, u in enumerate(sorted(high, key=lambda x: -x.get('score', 0)), 1):
        t = u.get("time", "")
        if isinstance(t, (int, float)) and t > 1000000000000:
            t = datetime.fromtimestamp(t / 1000).strftime("%m-%d %H:%M")
        lines.append(f"  {i:3d}. @{u.get('nickname','?')}  ({u.get('score',0)}%)")
        lines.append(f"       来源: {u.get('source_post','?')} ")
        lines.append(f"       时间: {t}")
        lines.append(f"       \"{u.get('content','')[:50]}\"")
        lines.append("")

if medium:
    lines += ["—" * 55, "👀 中意向用户:", ""]
    for i, u in enumerate(sorted(medium, key=lambda x: -x.get('score', 0)), 1):
        t = u.get("time", "")
        if isinstance(t, (int, float)) and t > 1000000000000:
            t = datetime.fromtimestamp(t / 1000).strftime("%m-%d %H:%M")
        lines.append(f"  {i:3d}. @{u.get('nickname','?')}  ({u.get('score',0)}%)")
        lines.append(f"       来源: {u.get('source_post','?')} | 时间: {t}")
        lines.append(f"       \"{u.get('content','')[:40]}\"")
        lines.append("")

lines += [
    "",
    "=" * 55,
    "  📁 CSV 文件: $CSV_PATH",
    "=" * 55,
]

with open("$SUMMARY_PATH", "w", encoding="utf-8") as f:
    f.write("\n".join(lines))

print(f"✅ 导出完成！")
print(f"  📊 CSV: {os.path.abspath('$CSV_PATH')}")
print(f"  📄 报告: {os.path.abspath('$SUMMARY_PATH')}")
PYEOF

echo ""
echo "📁 文件已保存到桌面"
open "$DESKTOP"
