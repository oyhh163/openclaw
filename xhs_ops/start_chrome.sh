#!/bin/bash
# Chrome 启动脚本
# 规则：如果已经有 Chrome 在跑，绝不再启动新的

# 检查 Chrome CDP 是否已可用
if curl -s http://127.0.0.1:9222/json/version > /dev/null 2>&1; then
    echo "✅ Chrome CDP 已在运行（端口 9222），直接使用"
    exit 0
fi

# 检查是否有 Chrome 进程但端口没开（可能是没加 --remote-debugging-port）
if pgrep -f "Google Chrome" > /dev/null 2>&1; then
    echo "⚠️ Chrome 已在运行但未开启调试端口"
    echo "请关闭所有 Chrome 后再运行本脚本，或手动用 --remote-debugging-port=9222 启动"
    exit 1
fi

# Chrome 没开，启动调试模式
CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PROFILE="$HOME/Library/Application Support/Google/ChromeDebugProfile"

echo "🚀 启动 Chrome 调试模式..."
"$CHROME" \
    --remote-debugging-port=9222 \
    --no-first-run \
    --no-default-browser-check \
    --user-data-dir="$PROFILE" &

# 等待 CDP 可用
for i in $(seq 1 10); do
    sleep 1
    if curl -s http://127.0.0.1:9222/json/version > /dev/null 2>&1; then
        echo "✅ Chrome 已启动（端口 9222）"
        exit 0
    fi
done

echo "❌ Chrome 启动失败"
exit 1
