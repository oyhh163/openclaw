#!/bin/bash
# =====================================================================
# 查看所有 Key 状态 (脱敏, 不暴露完整值)
# =====================================================================
# 用法: sudo ./show-keys.sh
# =====================================================================

if [ "$(id -u)" != "0" ]; then
    echo "❌ 请用 sudo 运行"
    exit 1
fi

echo ""
echo "=========================================="
echo "  OpenClaw 密钥状态"
echo "=========================================="
echo ""

if [ ! -f /etc/openclaw/secrets.env ]; then
    echo "❌ /etc/openclaw/secrets.env 不存在"
    exit 1
fi

echo "文件: /etc/openclaw/secrets.env"
echo "大小: $(wc -c < /etc/openclaw/secrets.env) bytes"
echo "权限: $(stat -c '%a %U:%G' /etc/openclaw/secrets.env)"
echo "修改: $(stat -c '%y' /etc/openclaw/secrets.env)"
echo ""
echo "Keys (填充状态):"
echo "----------------------------------------"

# 读所有 KEY, 标记是否已填
while IFS='=' read -r key value; do
    # 跳过注释和空行
    [[ "$key" =~ ^#.*$ ]] && continue
    [[ -z "$key" ]] && continue
    [[ -z "$value" ]] && continue

    # 脱敏 (key: 4 + ... + 4 字符, 短的全部)
    if [ ${#value} -gt 12 ]; then
        masked="${value:0:4}...${value: -4}"
    else
        masked="$value"
    fi

    # 状态图标
    if [ -z "$value" ]; then
        printf "  [  ]  %-30s  (空)\n" "$key"
    else
        printf "  [OK]  %-30s  %s\n" "$key" "$masked"
    fi
done < /etc/openclaw/secrets.env

echo ""
echo "----------------------------------------"
echo ""
echo "备份文件: $(ls -1 /etc/openclaw/secrets.env.bak.* 2>/dev/null | wc -l) 个"
echo "服务状态: $(pgrep -f 'python3.9.*server.py' > /dev/null && echo '🟢 运行中 PID '$(pgrep -f 'python3.9.*server.py' | head -1) || echo '🔴 未运行')"
echo ""
echo "快捷操作:"
echo "  改 key:     sudo ./set-key.sh DEEPSEEK_API_KEY 'sk-xxx'"
echo "  测联通:     sudo openclaw-secrets test deepseek"
echo "  看完整文件: sudo cat /etc/openclaw/secrets.env"
echo ""
