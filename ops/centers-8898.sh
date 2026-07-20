#!/usr/bin/env bash
# 8898 综合看板 / 账号中心 HTTP 服务
set -euo pipefail
WS="${OPENCLAW_WORKSPACE:-$HOME/.openclaw/workspace}"
PORT="${OPENCLAW_CENTERS_PORT:-8898}"
LOG="${OPENCLAW_CENTERS_LOG:-/tmp/centers-8898.log}"
PIDFILE="/tmp/centers-8898.pid"

start() {
  if ss -tlnp 2>/dev/null | grep -q ":${PORT} "; then
    echo "已在运行: 端口 ${PORT}"
    ss -tlnp | grep ":${PORT} " || true
    return 0
  fi
  cd "$WS"
  export DISPLAY="${DISPLAY:-${OPENCLAW_XVFB_DISPLAY:-:99}}"
  export OPENCLAW_XVFB_DISPLAY="${OPENCLAW_XVFB_DISPLAY:-:99}"
  nohup python3 centers/server.py >>"$LOG" 2>&1 &
  echo $! >"$PIDFILE"
  sleep 2
  if curl -sf "http://127.0.0.1:${PORT}/api/centers/account" >/dev/null; then
    echo "已启动 centers/server.py → http://0.0.0.0:${PORT}/ (pid $(cat "$PIDFILE"))"
  else
    echo "启动失败，查看 $LOG"
    tail -20 "$LOG" 2>/dev/null || true
    return 1
  fi
}

stop() {
  if [ -f "$PIDFILE" ]; then
    kill "$(cat "$PIDFILE")" 2>/dev/null || true
    rm -f "$PIDFILE"
  fi
  fuser -k "${PORT}/tcp" 2>/dev/null || true
  echo "已停止端口 ${PORT}"
}

status() {
  ss -tlnp | grep ":${PORT} " || echo "未监听 ${PORT}"
  curl -sf -o /dev/null -w "account API: %{http_code}\n" "http://127.0.0.1:${PORT}/api/centers/account" || echo "account API: 不可用"
}

case "${1:-start}" in
  start) start ;;
  stop) stop ;;
  restart) stop; sleep 1; start ;;
  status) status ;;
  *) echo "用法: $0 {start|stop|restart|status}"; exit 1 ;;
esac
