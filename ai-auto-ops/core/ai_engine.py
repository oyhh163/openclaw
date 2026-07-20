"""
小墨 · AI 引擎核心
Unified AI provider abstraction — supports OpenAI, Anthropic, local models, etc.
"""

import json
import re
from typing import Optional
from dataclasses import dataclass, field

from openai import OpenAI
from loguru import logger

from .config import cfg


@dataclass
class AIPromptMessage:
    role: str  # system, user, assistant
    content: str


@dataclass
class AIResponse:
    text: str
    model: str
    usage: dict = field(default_factory=dict)
    raw: Optional[dict] = None


class AIEngine:
    """
    AI 内容引擎 — generates content, comments, replies, analysis.
    Supports prompt templates and structured output extraction.
    """

    def __init__(self):
        self._client: OpenAI | None = None
        self._provider = cfg.get("ai.provider", "openai")
        self._model = cfg.get("ai.model", "gpt-4o")
        self._temperature = cfg.get("ai.temperature", 0.8)
        self._max_tokens = cfg.get("ai.max_tokens", 2048)

    def _get_client(self) -> OpenAI:
        if self._client is None:
            api_key = cfg.get("ai.api_key", "")
            base_url = cfg.get("ai.base_url", "https://api.openai.com/v1")
            self._client = OpenAI(api_key=api_key, base_url=base_url)
        return self._client

    def chat(
        self,
        messages: list[AIPromptMessage],
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        response_format: Optional[dict] = None,
    ) -> AIResponse:
        """Send a chat completion request."""
        client = self._get_client()
        api_messages = [{"role": m.role, "content": m.content} for m in messages]

        kwargs = {
            "model": self._model,
            "messages": api_messages,
            "temperature": temperature if temperature is not None else self._temperature,
            "max_tokens": max_tokens if max_tokens is not None else self._max_tokens,
        }
        if response_format:
            kwargs["response_format"] = response_format

        try:
            resp = client.chat.completions.create(**kwargs)
            choice = resp.choices[0]
            return AIResponse(
                text=choice.message.content or "",
                model=resp.model,
                usage={
                    "prompt_tokens": resp.usage.prompt_tokens if resp.usage else 0,
                    "completion_tokens": resp.usage.completion_tokens if resp.usage else 0,
                    "total_tokens": resp.usage.total_tokens if resp.usage else 0,
                },
                raw=resp.model_dump() if hasattr(resp, "model_dump") else None,
            )
        except Exception as e:
            logger.error(f"AI chat failed: {e}")
            raise

    def generate_text(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: Optional[float] = None,
    ) -> str:
        """Simple text generation with system + user prompts."""
        messages = [
            AIPromptMessage(role="system", content=system_prompt),
            AIPromptMessage(role="user", content=user_prompt),
        ]
        response = self.chat(messages, temperature=temperature)
        return response.text.strip()

    def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        json_schema: dict,
        temperature: Optional[float] = None,
    ) -> dict:
        """Generate structured JSON output using response_format."""
        messages = [
            AIPromptMessage(role="system", content=system_prompt),
            AIPromptMessage(role="user", content=user_prompt),
        ]
        response = self.chat(
            messages,
            temperature=temperature,
            response_format={"type": "json_object"},
        )
        try:
            return json.loads(response.text)
        except json.JSONDecodeError:
            logger.warning("AI returned non-JSON, attempting to extract ...")
            # Try to find JSON in the response
            match = re.search(r"\{.*\}", response.text, re.DOTALL)
            if match:
                return json.loads(match.group())
            raise

    def extract_json_from_text(self, text: str) -> dict | None:
        """Extract JSON from LLM response that might have extra text."""
        # Try direct parse first
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass

        # Find JSON block
        match = re.search(r"```(?:json)?\s*\n?(.*?)\n?```", text, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(1))
            except json.JSONDecodeError:
                pass

        # Find any {...} or [...]
        match = re.search(r"(\{.*\}|\[.*\])", text, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(1))
            except json.JSONDecodeError:
                pass

        return None


# ---------- Prompt Templates Registry ----------

class PromptTemplates:
    """Central registry for all prompt templates used across modules."""

    # --- Content Generation ---
    XHS_NOTE_SYSTEM = """你是一位小红书爆款笔记创作专家。你的任务是根据用户提供的主题，创作出具有以下特点的笔记：
1. 标题吸引眼球，使用数字、悬念、情绪词汇
2. 正文口语化、真实感、有干货价值
3. 适当使用emoji增加可读性，但不要过度
4. 结构清晰：开头hook + 正文干货 + 结尾互动引导
5. 自然植入相关话题标签
6. 风格根据内容类型调整：种草/测评/教程/日常/情绪

请严格按照指定格式输出。"""

    XHS_NOTE_USER_TEMPLATE = """请创作一篇小红书笔记。

主题：{topic}
内容类型：{content_type}
目标受众：{audience}
风格要求：{style}
额外要求：{extra_requirements}

请按以下JSON格式输出：
{{
  "title": "笔记标题",
  "body": "笔记正文（分段，使用emoji）",
  "tags": ["标签1", "标签2", "标签3", "标签4", "标签5"],
  "image_descriptions": ["配图1描述", "配图2描述", ...],
  "publish_time_suggestion": "建议发布时间段"
}}"""

    # --- Comment Generation ---
    COMMENT_SYSTEM = """你是一位真实的小红书用户，正在浏览笔记并发表评论。
要求：
1. 评论要真实自然，像真人写的
2. 根据笔记内容做出有针对性的评论
3. 不要过于夸张或模板化
4. 适当使用网络用语但不要过度
5. 每次评论风格要有变化，避免重复"""

    COMMENT_USER_TEMPLATE = """请为以下小红书笔记写一条真实自然的评论。

笔记标题：{title}
笔记内容摘要：{summary}
笔记类型：{note_type}

评论要求：{requirements}

请只输出评论内容，不要有其他文字。"""

    # --- Interaction Comments ---
    INTERACTION_COMMENT_SYSTEM = """你是一位真实的小红书用户，在浏览中发现了一些有趣的笔记并留下评论。
请根据笔记内容写出真实、有针对性、不易被识别为机器人的评论。
注意变换措辞和语气，避免重复。"""

    # --- Account Health Analysis ---
    HEALTH_SYSTEM = """你是一位社交媒体账号健康分析师。分析账号数据并给出评分和改进建议。
评分维度：内容质量、互动活跃度、粉丝增长、违规风险、账号权重。
满分100分，60分以下需要干预。"""

    # --- Risk Analysis ---
    RISK_SYSTEM = """你是一位社交媒体风控专家。分析账号行为日志，判断是否存在被平台限流或封禁的风险。
重点关注：操作频率、行为模式、内容合规性、设备指纹、IP质量。"""


# Singleton
ai = AIEngine()
