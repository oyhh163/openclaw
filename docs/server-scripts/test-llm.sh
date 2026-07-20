#!/bin/bash
# =====================================================================
# 一键测 LLM 联通 (支持 deepseek / qwen / openai)
# =====================================================================
# 用法:
#   sudo ./test-llm.sh deepseek
#   sudo ./test-llm.sh qwen
#   sudo ./test-llm.sh openai
# =====================================================================

set -e

if [ "$(id -u)" != "0" ]; then
    echo "❌ 请用 sudo 运行"
    exit 1
fi

PROVIDER="${1:-deepseek}"

echo ""
echo "=========================================="
echo "  LLM 联通测试: $PROVIDER"
echo "=========================================="
echo ""

# 读配置
case "$PROVIDER" in
    deepseek)
        API_KEY=$(grep "^DEEPSEEK_API_KEY=" /etc/openclaw/secrets.env | cut -d= -f2-)
        BASE_URL=$(grep "^DEEPSEEK_BASE_URL=" /etc/openclaw/secrets.env | cut -d= -f2-)
        MODEL=$(grep "^DEEPSEEK_MODEL=" /etc/openclaw/secrets.env | cut -d= -f2-)
        ;;
    qwen)
        API_KEY=$(grep "^QWEN_API_KEY=" /etc/openclaw/secrets.env | cut -d= -f2-)
        BASE_URL=$(grep "^QWEN_BASE_URL=" /etc/openclaw/secrets.env | cut -d= -f2-)
        MODEL=$(grep "^QWEN_MODEL=" /etc/openclaw/secrets.env | cut -d= -f2-)
        ;;
    openai)
        API_KEY=$(grep "^OPENAI_API_KEY=" /etc/openclaw/secrets.env | cut -d= -f2-)
        BASE_URL=$(grep "^OPENAI_BASE_URL=" /etc/openclaw/secrets.env | cut -d= -f2-)
        MODEL="${OPENAI_MODEL:-gpt-3.5-turbo}"
        ;;
    *)
        echo "❌ 不支持的 provider: $PROVIDER"
        echo "支持: deepseek / qwen / openai"
        exit 1
        ;;
esac

if [ -z "$API_KEY" ]; then
    echo "❌ ${PROVIDER^^}_API_KEY 未设置"
    echo "   改 key: sudo ./set-key.sh ${PROVIDER^^}_API_KEY 'sk-xxx'"
    exit 1
fi

API_URL="$BASE_URL"
[[ "$API_URL" != */chat/completions ]] && API_URL="${API_URL}/chat/completions"

echo "API URL: $API_URL"
echo "Model: $MODEL"
echo "API Key: ${API_KEY:0:4}...${API_KEY: -4} (共 ${#API_KEY} 字符)"
echo ""
echo "发送测试请求..."

# 构造 payload
PAYLOAD=$(cat <<EOF
{
  "model": "$MODEL",
  "messages": [{"role": "user", "content": "ping, reply with one word 'OK'"}],
  "max_tokens": 10
}
EOF
)

# 发送
RESPONSE=$(curl -sS -w "\nHTTP_STATUS:%{http_code}" \
    -X POST "$API_URL" \
    -H "Authorization: Bearer $API_KEY" \
    -H "Content-Type: application/json" \
    -d "$PAYLOAD" \
    --max-time 30)

# 解析
HTTP_STATUS=$(echo "$RESPONSE" | grep "HTTP_STATUS:" | cut -d: -f2)
BODY=$(echo "$RESPONSE" | sed '/HTTP_STATUS:/d')

if [ "$HTTP_STATUS" = "200" ]; then
    REPLY=$(echo "$BODY" | python3.9 -c "import sys, json; d = json.load(sys.stdin); print(d['choices'][0]['message']['content'])" 2>&1)
    echo ""
    echo "✅ 成功!"
    echo "   LLM 回复: $REPLY"
    echo ""
    echo "   余额/限流信息:"
    echo "$BODY" | python3.9 -c "
import sys, json
try:
    d = json.load(sys.stdin)
    if 'usage' in d:
        u = d['usage']
        print(f'      prompt_tokens={u.get(\"prompt_tokens\")}, completion_tokens={u.get(\"completion_tokens\")}, total={u.get(\"total_tokens\")}')
except: pass
"
else
    echo ""
    echo "❌ 失败 (HTTP $HTTP_STATUS)"
    echo "   错误信息: $BODY"
    echo ""
    echo "常见原因:"
    echo "  401: API Key 无效"
    echo "  402: 余额不足"
    echo "  429: 限流"
    echo "  500/502/503: 服务端故障"
    exit 1
fi
