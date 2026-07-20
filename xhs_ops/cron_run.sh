#!/bin/bash
# 小红书运营任务 - cron 调用脚本
# 规则：不复启 Chrome，只用已经打开的
# 输出结果会被 cron 的 announce delivery 推送到微信

set -e

cd /root/.openclaw/workspace/xhs_ops

# 确保 Chrome CDP 可用（不重新启动）
bash start_chrome.sh

# 激活 venv
source /root/.openclaw/workspace/skills/xiaohongshuskills/venv/bin/activate

# 执行运营任务
python3 xhs_operator.py 2>&1

echo ""
echo "✅ 运营任务执行完毕"
