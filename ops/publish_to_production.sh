#!/usr/bin/env bash
# =============================================================================
# OpenClaw 标准部署脚本
# =============================================================================
# 用途: 把 develop 分支的最新改动同步到 Gitee master，并部署到生产服务器
# 用法: bash ops/publish_to_production.sh "feat(suggestion): 这次改了什么"
# 前提:
#   1. 当前在 develop 分支
#   2. 已 git add + 待 commit 的内容都已就位
#   3. SSH 别名 "lobster" 可用 (指向 streage.cn)
# =============================================================================
set -euo pipefail

# 颜色
RED=$'\033[0;31m'; GRN=$'\033[0;32m'; YLW=$'\033[1;33m'; CYN=$'\033[0;36m'; RST=$'\033[0m'

# 仓库根
REPO_ROOT="$(git rev-parse --show-toplevel)"
cd "$REPO_ROOT"

# 入参 = commit message
COMMIT_MSG="${1:-}"
if [ -z "$COMMIT_MSG" ]; then
  echo "${RED}❌ 必须传入 commit message 作为第一个参数${RST}"
  echo "用法: bash ops/publish_to_production.sh 'feat(scope): 改动描述'"
  exit 1
fi

echo "${CYN}===========================================${RST}"
echo "${CYN}  OpenClaw · 标准部署流程${RST}"
echo "${CYN}===========================================${RST}"
echo ""

# ---- 前置检查 ----
echo "${YLW}[1/7] 前置检查...${RST}"
CURRENT_BRANCH=$(git branch --show-current)
if [ "$CURRENT_BRANCH" != "develop" ]; then
  echo "${RED}❌ 当前分支是 $CURRENT_BRANCH，请先切到 develop${RST}"
  exit 1
fi

# 关键防护: 任何"运行时数据文件"都不能被 git 跟踪, 否则 git reset --hard 会回退
# 历史教训: 2026-06-11 15:00 一次发布把 intent.db 跟踪状态覆盖成 git 历史里的旧版
#           导致 niemin/wangTest 的 2 个 campaign 在 < 1 秒内被吞
PROTECTED_RUNTIME_FILES=(
  "centers/intent/intent.db"
  "centers/intent/intent.db-wal"
  "centers/intent/intent.db-journal"
  "centers/vocab/vocab_*.json"
)
echo "  检查运行时数据文件是否被 git 跟踪..."
for f in "${PROTECTED_RUNTIME_FILES[@]}"; do
  # shellcheck disable=SC2086
  if git ls-files --error-unmatch $f >/dev/null 2>&1; then
    echo "${RED}❌ 致命: 运行时数据文件 [$f] 被 git 跟踪!"
    echo "    这会导致 git reset --hard 覆盖服务器上的实时数据."
    echo "    修复方法:"
    echo "      git rm --cached $f"
    echo "      确保 .gitignore 里有 $f 的忽略规则"
    echo "      重新提交并发布"
    exit 2
  fi
  # 也检查是否被 .gitignore 忽略 (期望: 应该是)
  if ! git check-ignore "$f" >/dev/null 2>&1; then
    # 如果文件不存在, check-ignore 会失败, 但这没关系 (文件不存在 = 不会出问题)
    if [ -f "$f" ] || ls $f 2>/dev/null | head -1 > /dev/null; then
      echo "${YLW}⚠️  运行时文件 [$f] 不在 .gitignore 里, 建议加入${RST}"
    fi
  fi
done
echo "  ${GRN}✅ 运行时数据文件未被跟踪, 防护通过${RST}"

if [ -n "$(git status --short)" ]; then
  echo "${YLW}⚠️  还有未提交的改动:${RST}"
  git status --short
  read -p "继续? (y/N) " -n 1 -r </dev/tty
  echo
  if [[ ! $REPLY =~ ^[Yy]$ ]]; then
    exit 1
  fi
fi
git fetch origin master develop 2>&1 | tail -3
echo "${GRN}✅ 前置检查通过${RST}"
echo ""

# ---- Step 1: 提交到 develop ----
echo "${YLW}[2/7] 提交到 develop...${RST}"
if [ -n "$(git status --short)" ]; then
  git add -A
  git commit -m "$COMMIT_MSG"
else
  echo "  无新内容可提交 (develop 已是最新)"
fi
git push origin develop
echo "${GRN}✅ develop 已推送到 origin${RST}"
echo ""

# ---- Step 2: 合入 master ----
echo "${YLW}[3/7] 合入 master (fast-forward + force-with-lease)...${RST}"
git checkout master
git merge --ff-only origin/develop
git push --force-with-lease origin master
git checkout develop
echo "${GRN}✅ master 已与 develop 同步${RST}"
echo ""

# ---- Step 3: 部署到服务器 ----
echo "${YLW}[4/7] 部署到生产服务器 (streage.cn:8898)...${RST}"
ssh lobster "set -e
  cd /root/.openclaw/workspace

  # 服务器端也做一次防护: 检查 intent.db 是否被 git 跟踪 (理论上不会被, 但作为最后兜底)
  if git ls-files --error-unmatch centers/intent/intent.db >/dev/null 2>&1; then
    echo '  [FATAL] 服务器上 intent.db 被 git 跟踪, 拒绝执行 reset --hard'
    echo '  [FIX] 请先 git rm --cached centers/intent/intent.db 并部署修复'
    exit 3
  fi

  # 备份运行时数据库
  mkdir -p /root/.openclaw/backup_runtime
  ts=\$(date +%Y%m%d-%H%M%S)
  if [ -f centers/intent/intent.db ]; then
    cp -v centers/intent/intent.db /root/.openclaw/backup_runtime/intent.db.bak.\$ts
  fi

  # 拉取 + reset
  git fetch origin master
  git reset --hard origin/master

  # 重启服务
  systemctl restart openclaw-centers
  sleep 2
  systemctl is-active openclaw-centers
"
echo "${GRN}✅ 服务器已部署${RST}"
echo ""

# ---- Step 4: 一致性校验 ----
echo "${YLW}[5/7] 一致性校验...${RST}"
LOCAL_MASTER=$(git rev-parse master)
REMOTE_MASTER=$(git rev-parse origin/master)
LOCAL_DEVELOP=$(git rev-parse develop)
REMOTE_DEVELOP=$(git rev-parse origin/develop)
SERVER_HEAD=$(ssh lobster "cd /root/.openclaw/workspace && git rev-parse HEAD")

echo "  本地 master :     $LOCAL_MASTER"
echo "  远端 master :     $REMOTE_MASTER"
echo "  本地 develop:     $LOCAL_DEVELOP"
echo "  远端 develop:     $REMOTE_DEVELOP"
echo "  服务器 HEAD :     $SERVER_HEAD"
echo ""

ERR=0
[ "$LOCAL_MASTER" = "$REMOTE_MASTER" ] || { echo "${RED}❌ 本地 master ≠ 远端 master${RST}"; ERR=1; }
[ "$LOCAL_DEVELOP" = "$REMOTE_DEVELOP" ] || { echo "${RED}❌ 本地 develop ≠ 远端 develop${RST}"; ERR=1; }
[ "$REMOTE_MASTER" = "$LOCAL_DEVELOP" ] || { echo "${RED}❌ 远端 master ≠ 远端 develop${RST}"; ERR=1; }
[ "$SERVER_HEAD" = "$REMOTE_MASTER" ] || { echo "${RED}❌ 服务器 HEAD ≠ 远端 master${RST}"; ERR=1; }

if [ $ERR -eq 0 ]; then
  echo "${GRN}✅ 四端完全一致: $REMOTE_MASTER${RST}"
else
  echo "${RED}❌ 一致性校验失败，请检查上述差异${RST}"
  exit 1
fi
echo ""

# ---- Step 5: 服务端冒烟 (可选) ----
echo "${YLW}[6/7] 服务进程状态...${RST}"
ssh lobster "ps -o pid,lstart,cmd -p \$(pgrep -f 'centers/server.py' | head -1)"
echo ""

# ---- Step 6: 关键文件 hash 校验 ----
echo "${YLW}[7/7] 关键文件 hash 校验 (本地 vs 服务器)...${RST}"
KEY_FILES=(
  "centers/server.py"
  "centers/intent/db.py"
  "centers/intent/suggestion.py"
  "centers/suggestions.html"
)
for f in "${KEY_FILES[@]}"; do
  if [ -f "$f" ]; then
    LOCAL=$(md5sum "$f" | awk '{print $1}')
    REMOTE=$(ssh lobster "cd /root/.openclaw/workspace && md5sum $f" | awk '{print $1}')
    if [ "$LOCAL" = "$REMOTE" ]; then
      echo "  ${GRN}✅${RST} $f : $LOCAL"
    else
      echo "  ${RED}❌${RST} $f : 本地=$LOCAL 服务器=$REMOTE"
      ERR=1
    fi
  fi
done
echo ""

if [ $ERR -eq 0 ]; then
  echo "${CYN}===========================================${RST}"
  echo "${GRN}🎉 部署完成${RST}"
  echo "${CYN}===========================================${RST}"
  echo "远端 master: $REMOTE_MASTER"
  echo "服务器:      streage.cn:8898"
  echo "请在浏览器硬刷 (Cmd+Shift+R) 验证"
else
  echo "${RED}⚠️  部署完成但有文件 hash 不一致，请人工排查${RST}"
  exit 1
fi
