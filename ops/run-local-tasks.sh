#!/usr/bin/env bash
# 在本机 Mac 轮询执行「本地 Mac」任务（runtime=local）
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
WS="${OPENCLAW_WORKSPACE:-$HOME/.openclaw/workspace}"
if [[ -d "$SCRIPT_DIR/../centers" ]]; then
  WS="$(cd "$SCRIPT_DIR/.." && pwd)"
fi

export OPENCLAW_WORKSPACE="$WS"
export OPENCLAW_NODE=local
export OPENCLAW_LOCAL_STANDALONE=1
export OPENCLAW_LOCAL_POLL="${OPENCLAW_LOCAL_POLL:-6}"

cd "$WS"
echo "工作区: $WS"
echo "本地任务执行器启动中（Ctrl+C 退出）…"
exec python3 centers/tasks/local_runner.py poll "$@"
