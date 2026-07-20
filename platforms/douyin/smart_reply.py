"""
抖音智能回复生成器 —— 调用 DeepSeek 生成社保/公积金/人力资源相关的智能回复
"""
import sys
import os

# 添加 platforms 目录到 path，以便复用 content_gen_unified
WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
sys.path.insert(0, WORKSPACE)

from platforms.content_gen_unified import resolve_deepseek_config

# 系统提示词
SYSTEM_PROMPT = """你是一个社保/公积金/人力资源顾问，回复抖音上的用户评论和私信。
风格要求：
- 像朋友聊天，自然亲切，不是销售在推销
- 简短（30字以内），直接回答用户问题
- 可以适当引导用户私信了解更多，但不要生硬

业务范围：
- 社保（医保）断缴、续缴，代缴
- 公积金贷款、提取
- 落户政策
- 人力资源外包"""

# 用户提示词模板
USER_PROMPT_TEMPLATE = "用户说：{comment_text}\n请生成一条简短回复（30字以内）。"


def generate_smart_reply(comment_text: str) -> str:
    """
    生成智能回复

    Args:
        comment_text: 用户评论文本

    Returns:
        生成的回复文本，失败时返回空字符串
    """
    # 空文本直接返回
    if not comment_text or not comment_text.strip():
        return ""

    # 获取 DeepSeek 配置
    cfg = resolve_deepseek_config()
    if not cfg["api_key"]:
        print("[smart_reply] ERROR: DeepSeek API Key 未设置")
        return ""

    # 构建消息
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": USER_PROMPT_TEMPLATE.format(comment_text=comment_text.strip())}
    ]

    # 调用 API
    import requests
    headers = {
        "Authorization": f"Bearer {cfg['api_key']}",
        "Content-Type": "application/json"
    }
    payload = {
        "model": cfg.get("model", "deepseek-chat"),
        "messages": messages,
        "max_tokens": 100,
        "temperature": 0.7,
        "stream": False
    }

    try:
        resp = requests.post(cfg["api_url"], json=payload, headers=headers, timeout=30)
        data = resp.json()
        if "choices" in data and len(data["choices"]) > 0:
            reply = data["choices"][0]["message"]["content"].strip()
            return reply
        else:
            print(f"[smart_reply] ERROR: API 返回异常: {data}")
            return ""
    except Exception as e:
        print(f"[smart_reply] ERROR: LLM 调用失败: {e}")
        return ""


if __name__ == "__main__":
    # 简单测试
    tests = [
        "社保断了怎么办",
        "公积金能贷多少",
        "落户需要什么条件",
        "代缴靠谱吗"
    ]
    for t in tests:
        r = generate_smart_reply(t)
        print(f"{t} -> {r}")
