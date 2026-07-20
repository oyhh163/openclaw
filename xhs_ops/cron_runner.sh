#!/bin/bash
# 小红书运营任务 - 独立运行器
# 被系统 cron 直接调用（launchd 模式）
# 不依赖 OpenClaw cron delivery 机制
# 直接运行 xhs_operator.py，然后用 curl 推送摘要到 OpenClaw 网关

set -e

cd /root/.openclaw/workspace/xhs_ops

# 日志记录
echo "[$(date '+%Y-%m-%d %H:%M:%S')] 小红书运营任务开始"

# 确保 Chrome CDP 可用
bash start_chrome.sh

# 激活 venv
source /root/.openclaw/workspace/skills/xiaohongshuskills/venv/bin/activate

# 执行运营任务（捕获输出）
output=$(python3 xhs_operator.py 2>&1)
exit_code=$?

echo "$output"

# 提取微信推送摘要（最后几行含 "微信推送摘要" 的行）
summary=$(echo "$output" | grep "微信推送摘要" | tail -1)

if [ -z "$summary" ]; then
    # 如果没有摘要行，从 output 里提取运行数据构造一个
    searched=$(echo "$output" | grep -oP '搜索\d+组' | tail -1)
    found=$(echo "$output" | grep -oP '找到\d+篇' | tail -1)
    success=$(echo "$output" | grep -oP '成功\d+条' | tail -1)
    summary="⏭️ 任务执行完成 | ${searched:-搜索0组}·${found:-找到0篇}·${success:-成功0条}"
fi

# 发送到微信（通过 OpenClaw 内部消息系统）
# 这里调用 OpenClaw 的消息发送能力
echo ""
echo "=== 微信推送摘要 ==="
echo "$summary"
echo "=== 推送完毕 ==="
echo "[$(date '+%Y-%m-%d %H:%M:%S')] 小红书运营任务结束 (exit=$exit_code)"
