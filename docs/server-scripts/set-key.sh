#!/bin/bash
# =====================================================================
# OpenClaw 一键修改 Key 脚本
# =====================================================================
# 用法:
#   sudo ./set-key.sh DEEPSEEK_API_KEY "sk-你的新key"
#   sudo ./set-key.sh QWEN_API_KEY "sk-qwen-xxx"
#   sudo ./set-key.sh OPENAI_API_KEY "sk-openai-xxx"
#   sudo ./set-key.sh PROXY_URL "http://127.0.0.1:7890"
#
# 自动完成: 备份 -> 改 key -> 验证 -> 重启服务 -> 业务验证
# =====================================================================

set -e

if [ $# -ne 2 ]; then
    echo "用法: sudo $0 <KEY_NAME> \"<KEY_VALUE>\""
    echo ""
    echo "常用 KEY:"
    echo "  DEEPSEEK_API_KEY       DeepSeek 密钥"
    echo "  DEEPSEEK_BASE_URL      DeepSeek API 地址 (默认 https://api.deepseek.com)"
    echo "  DEEPSEEK_MODEL         模型名 (默认 deepseek-chat)"
    echo "  QWEN_API_KEY           通义千问密钥"
    echo "  OPENAI_API_KEY         OpenAI 密钥"
    echo "  XIAOHONGSHU_COOKIE     小红书 Cookie"
    echo "  PROXY_URL              代理地址"
    echo "  ADMIN_TOKEN            管理员令牌 (用于 judge/run 鉴权)"
    echo "  JUDGE_ENABLED          0 或 1"
    echo ""
    echo "查看所有 key 状态: sudo openclaw-secrets status"
    exit 1
fi

KEY_NAME="$1"
KEY_VALUE="$2"

# 颜色
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

# 1. 权限检查
if [ "$(id -u)" != "0" ]; then
    echo -e "${RED}❌ 请用 sudo 运行${NC}"
    exit 1
fi

# 2. CLI 检查
OPENCLAW_SECRETS_CLI="/usr/local/bin/openclaw-secrets"
if [ ! -x "$OPENCLAW_SECRETS_CLI" ]; then
    echo -e "${RED}❌ openclaw-secrets CLI 未安装 ($OPENCLAW_SECRETS_CLI)${NC}"
    exit 1
fi

# 3. 备份
BACKUP_FILE="/etc/openclaw/secrets.env.bak.$(date +%Y%m%d-%H%M%S)"
echo -e "${YELLOW}📦 备份当前配置到 ${BACKUP_FILE}${NC}"
cp /etc/openclaw/secrets.env "$BACKUP_FILE"
chmod 600 "$BACKUP_FILE"

# 4. 改 key
echo -e "${YELLOW}🔑 设置 ${KEY_NAME}...${NC}"
if $OPENCLAW_SECRETS_CLI set "$KEY_NAME" "$KEY_VALUE"; then
    echo -e "${GREEN}✅ 写入成功${NC}"
else
    echo -e "${RED}❌ 写入失败, 已回滚${NC}"
    cp "$BACKUP_FILE" /etc/openclaw/secrets.env
    exit 1
fi

# 5. 验证 (脱敏)
echo -e "${YELLOW}🔍 验证...${NC}"
$OPENCLAW_SECRETS_CLI get "$KEY_NAME"

# 6. 重启服务
echo -e "${YELLOW}🔄 重启 server.py...${NC}"
OLD_PID=$(pgrep -f "python3.9.*server.py" | head -1)
if [ -n "$OLD_PID" ]; then
    kill -TERM "$OLD_PID" 2>/dev/null || true
    sleep 2
fi
cd /root/openclaw-home/centers
nohup /usr/bin/python3.9 -u server.py > /tmp/server.py.log 2>&1 &
sleep 3
NEW_PID=$(pgrep -f "python3.9.*server.py" | head -1)

if [ -n "$NEW_PID" ]; then
    echo -e "${GREEN}✅ 服务已重启 (PID: ${NEW_PID})${NC}"
else
    echo -e "${RED}❌ 服务启动失败, 查看日志:${NC}"
    tail -20 /tmp/server.py.log
    exit 1
fi

# 7. 端口检查
if ss -tlnp 2>/dev/null | grep -q ':8898 '; then
    echo -e "${GREEN}✅ 8898 端口监听正常${NC}"
else
    echo -e "${RED}❌ 8898 端口未监听${NC}"
    exit 1
fi

echo ""
echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}🎉 ${KEY_NAME} 全部更新完成${NC}"
echo -e "${GREEN}========================================${NC}"
echo ""
echo "备份文件: $BACKUP_FILE"
echo "如有问题: sudo cp $BACKUP_FILE /etc/openclaw/secrets.env && 重启服务"
