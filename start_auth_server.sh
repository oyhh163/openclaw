#!/bin/bash
# 运营系统启动脚本（带鉴权）
# Usage: bash start_auth_server.sh

cd "$(dirname "$0")"

echo "🔐 运营系统启动中..."

# 如果用户未初始化，先初始化（幂等）
python3 -c "from centers.auth.seed_data import run; run()" 2>/dev/null

echo "🚀 启动服务: http://localhost:8898"
echo "   账号: admin / gougougouoleileiolei"
echo "   账号: test  / test1234gou"

python3 centers/server.py
