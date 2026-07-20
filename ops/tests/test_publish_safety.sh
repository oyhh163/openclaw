#!/bin/bash
# 验证 publish_to_production.sh 的防护机制 (修正版)
set -u
REPO=/Users/gouxiaobao/Desktop/openclaw/openclaw
cd "$REPO"

RED=$'\033[0;31m'; GRN=$'\033[0;32m'; YLW=$'\033[1;33m'; CYN=$'\033[0;36m'; RST=$'\033[0m'

PASS=0
FAIL=0

assert_pass() {
  if [ "$1" = "1" ]; then
    echo "  ${GRN}✅ $2${RST}"
    PASS=$((PASS+1))
  else
    echo "  ${RED}❌ $2${RST}"
    FAIL=$((FAIL+1))
  fi
}

echo "${CYN}===========================================${RST}"
echo "${CYN}  防护机制验证测试 (v2)${RST}"
echo "${CYN}===========================================${RST}"
echo ""

# ---- Test 1: 正常情况 ----
echo "${YLW}Test 1: 正常状态 (intent.db 未跟踪) — 应通过防护${RST}"
git ls-files --error-unmatch centers/intent/intent.db >/dev/null 2>&1
[ $? -ne 0 ] && assert_pass 1 "intent.db 未被 git 跟踪" || assert_pass 0 "intent.db 不应被跟踪"
git check-ignore centers/intent/intent.db >/dev/null 2>&1
[ $? -eq 0 ] && assert_pass 1 "intent.db 在 .gitignore 里" || assert_pass 0 "intent.db 应该在 .gitignore 里"
echo ""

# ---- Test 2: 模拟 tracked 状态, 跑脚本, 应 abort ----
echo "${YLW}Test 2: 模拟 tracked 状态, 脚本必须 abort${RST}"
git add -f centers/intent/intent.db 2>/dev/null
git ls-files --error-unmatch centers/intent/intent.db >/dev/null 2>&1
[ $? -eq 0 ] && assert_pass 1 "模拟成功: intent.db 现在 tracked" || assert_pass 0 "模拟失败"

# 跑脚本, 捕获 exit code 和输出
set +e
OUT=$(bash ops/publish_to_production.sh "test: should be blocked" < /dev/null 2>&1)
EXIT=$?
set -e
echo "$OUT" | grep -q "❌ 致命: 运行时数据文件.*intent.db.*被 git 跟踪"
[ $? -eq 0 ] && assert_pass 1 "防护消息正确出现" || assert_pass 0 "防护消息未出现 (exit=$EXIT)"
[ $EXIT -eq 2 ] && assert_pass 1 "脚本以 exit 2 退出" || assert_pass 0 "脚本 exit code 错误: $EXIT"

# 还原
git reset HEAD centers/intent/intent.db 2>/dev/null >/dev/null
echo ""

# ---- Test 3: 服务器端 intent.db untracked ----
echo "${YLW}Test 3: 服务器端 intent.db 防护${RST}"
SERVER_TRACKED=$(ssh -o ConnectTimeout=10 lobster "cd /root/.openclaw/workspace && git ls-files --error-unmatch centers/intent/intent.db >/dev/null 2>&1 && echo tracked || echo untracked")
[ "$SERVER_TRACKED" = "untracked" ] && assert_pass 1 "服务器 intent.db untracked" || assert_pass 0 "服务器 intent.db 是 $SERVER_TRACKED (危险)"

# 服务器上 .gitignore 应该忽略它
SERVER_IGNORED=$(ssh -o ConnectTimeout=10 lobster "cd /root/.openclaw/workspace && git check-ignore centers/intent/intent.db >/dev/null 2>&1 && echo yes || echo no")
[ "$SERVER_IGNORED" = "yes" ] && assert_pass 1 "服务器 .gitignore 包含 intent.db" || assert_pass 0 "服务器 .gitignore 未忽略 intent.db"
echo ""

# ---- Test 4: 服务器端 SSH 内置防护 (在 SSH 命令里检查) ----
echo "${YLW}Test 4: 模拟服务器端防护 (SSH 内置检查逻辑)${RST}"
SERVER_SIM=$(ssh -o ConnectTimeout=10 lobster "cd /root/.openclaw/workspace && bash -c 'if git ls-files --error-unmatch centers/intent/intent.db >/dev/null 2>&1; then echo BLOCKED; else echo ALLOWED; fi'")
[ "$SERVER_SIM" = "ALLOWED" ] && assert_pass 1 "服务器 SSH 防护会通过 (intent.db untracked)" || assert_pass 0 "服务器 SSH 防护错误: $SERVER_SIM"
echo ""

echo "${CYN}===========================================${RST}"
echo "${CYN}  结果: ${GRN}通过 $PASS${RST} / ${RED}失败 $FAIL${RST}${RST}"
echo "${CYN}===========================================${RST}"
[ $FAIL -eq 0 ] && exit 0 || exit 1
