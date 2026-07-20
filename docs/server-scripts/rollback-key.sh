#!/bin/bash
# =====================================================================
# 一键回滚 Key 到上一个备份
# =====================================================================
# 用法:
#   sudo ./rollback-key.sh              # 用最新备份
#   sudo ./rollback-key.sh 20260615-110500  # 用指定时间戳
# =====================================================================

set -e

if [ "$(id -u)" != "0" ]; then
    echo "❌ 请用 sudo 运行"
    exit 1
fi

if [ -z "$1" ]; then
    # 用最新备份
    BACKUP=$(ls -1t /etc/openclaw/secrets.env.bak.* 2>/dev/null | head -1)
    if [ -z "$BACKUP" ]; then
        echo "❌ 没有找到备份文件"
        echo "备份应存在: /etc/openclaw/secrets.env.bak.YYYYMMDD-HHMMSS"
        exit 1
    fi
else
    BACKUP="/etc/openclaw/secrets.env.bak.$1"
fi

if [ ! -f "$BACKUP" ]; then
    echo "❌ 备份文件不存在: $BACKUP"
    echo ""
    echo "所有可用备份:"
    ls -1t /etc/openclaw/secrets.env.bak.* 2>/dev/null | head -10
    exit 1
fi

echo "📋 准备回滚到: $BACKUP"
echo ""
echo "备份内容预览 (前 20 行, 脱敏):"
head -20 "$BACKUP" | sed 's/=.*$/=<REDACTED>/'
echo ""

# 交互式确认 (除非 -y / --yes 强制)
AUTO_YES=0
for arg in "$@"; do
    if [ "$arg" = "-y" ] || [ "$arg" = "--yes" ]; then
        AUTO_YES=1
    fi
done

if [ "$AUTO_YES" = "0" ]; then
    if [ -t 0 ]; then
        read -p "确认回滚? [y/N] " -n 1 -r
        echo
        if [[ ! $REPLY =~ ^[Yy]$ ]]; then
            echo "已取消"
            exit 0
        fi
    else
        # 非交互模式 (管道 / ssh) 默认 yes
        echo "非交互模式, 自动确认回滚"
    fi
fi

# 回滚
echo "🔄 回滚中..."
cp "$BACKUP" /etc/openclaw/secrets.env
chmod 600 /etc/openclaw/secrets.env

# 重新加载 (CLI 缓存)
openclaw-secrets status > /dev/null 2>&1 || true

# 重启服务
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
    echo "✅ 已回滚, 服务重启 (PID: $NEW_PID)"
else
    echo "❌ 服务启动失败, 查看日志"
    tail -20 /tmp/server.py.log
    exit 1
fi
