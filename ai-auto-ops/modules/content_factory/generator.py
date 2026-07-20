"""
小墨 · AI 内容生成工厂
Content Generation Factory — generates, optimizes, and schedules platform-specific content.
"""

import json
import random
import re
from datetime import datetime, timedelta
from typing import Optional

from loguru import logger

from core.ai_engine import ai, PromptTemplates
from core.engine import Task, TaskResult, engine
from core.database import db, ContentTask
from platforms.xiaohongshu.client import XHSClient


# ---------- Content Types ----------

CONTENT_TYPES = {
    "种草推荐": {
        "styles": ["真实体验", "对比测评", "开箱分享", "长期使用感受"],
        "audience": ["精准需求用户", "价格敏感型", "品质追求型"],
        "avg_length": "300-800字",
    },
    "教程攻略": {
        "styles": ["步骤详解", "避坑指南", "小白教程", "进阶技巧"],
        "audience": ["新手用户", "进阶学习者", "同领域从业者"],
        "avg_length": "500-1500字",
    },
    "日常vlog": {
        "styles": ["碎片记录", "治愈系", "搞笑日常", "打工人实录"],
        "audience": ["共情型读者", "同频率人群", "泛娱乐用户"],
        "avg_length": "200-500字",
    },
    "干货知识": {
        "styles": ["行业洞察", "数据解读", "经验总结", "方法论输出"],
        "audience": ["从业者", "学习者", "信息焦虑型"],
        "avg_length": "800-2000字",
    },
    "情绪共鸣": {
        "styles": ["深夜感慨", "扎心语录", "正能量", "反焦虑"],
        "audience": ["情感需求型", "大学生", "职场人"],
        "avg_length": "200-400字",
    },
}


class NoteTemplate:
    """内容模板引擎 — manages reusable content frameworks."""

    def __init__(self):
        self._templates: dict[str, dict] = {}
        self._load_defaults()

    def _load_defaults(self):
        """Load built-in templates."""
        self._templates = {
            "好物分享_三段式": {
                "structure": [
                    "开头：问题引入/痛点描述，制造共鸣",
                    "中间：产品/服务介绍，突出3个核心卖点",
                    "结尾：使用前后对比/效果展示，引导互动",
                ],
                "elements": ["emoji", "对比图建议", "价格/购买信息"],
            },
            "教程_步骤式": {
                "structure": [
                    "开头：为什么需要这个技能/知识",
                    "中间：分步骤讲解（建议3-6步），每步骤配说明",
                    "结尾：总结要点，鼓励动手尝试",
                ],
                "elements": ["数字序号", "注意事项", "工具/材料清单"],
            },
            "干货_清单式": {
                "structure": [
                    "开头：引入话题，说明清单价值",
                    "中间：列举清单（5-10项），每项带简短说明",
                    "结尾：互动引导，询问读者补充",
                ],
                "elements": ["emoji序号", "分类整理", "个人评分"],
            },
            "vlog_流水账": {
                "structure": [
                    "开头：时间/地点/心情引入",
                    "中间：按时间线记录，穿插感受和细节",
                    "结尾：今日小结/明日预告/互动问题",
                ],
                "elements": ["时间戳", "配图描述", "心情emoji"],
            },
            "情绪_金句式": {
                "structure": [
                    "开头：一句扎心/暖心的话作为hook",
                    "中间：展开讲述背后的故事或感悟",
                    "结尾：升华主题，金句收尾",
                ],
                "elements": ["金句"+"，排版留白", "评论区互动话题"],
            },
        }

    def list_templates(self) -> list[str]:
        return list(self._templates.keys())

    def get_template(self, name: str) -> Optional[dict]:
        return self._templates.get(name)

    def suggest_template(self, content_type: str) -> str:
        """Suggest an appropriate template based on content type."""
        mapping = {
            "种草推荐": "好物分享_三段式",
            "教程攻略": "教程_步骤式",
            "日常vlog": "vlog_流水账",
            "干货知识": "干货_清单式",
            "情绪共鸣": "情绪_金句式",
        }
        return mapping.get(content_type, random.choice(list(self._templates.keys())))


class ContentFactory:
    """
    内容生成工厂 · Content Factory Module
    
    Generates platform-optimized content using AI, manages publishing pipeline,
    supports batch generation and scheduled posting.
    """

    def __init__(self):
        self.templates = NoteTemplate()
        self._scheduled_tasks: list[dict] = []
        logger.info("🏭 Content Factory initialized")

    # ========== AI Content Generation ==========

    def generate_note(
        self,
        topic: str,
        content_type: str = "种草推荐",
        audience: str = "",
        style: str = "",
        extra_requirements: str = "",
        template_name: str = "",
        temperature: float = 0.8,
    ) -> dict:
        """
        Generate a complete Xiaohongshu note using AI.
        Returns dict with title, body, tags, image_descriptions.
        """
        # Auto-select template if not specified
        if not template_name:
            template_name = self.templates.suggest_template(content_type)
        template = self.templates.get_template(template_name) or {}

        # Auto-select style
        content_info = CONTENT_TYPES.get(content_type, {})
        if not style and content_info.get("styles"):
            style = random.choice(content_info["styles"])
        if not audience and content_info.get("audience"):
            audience = random.choice(content_info["audience"])

        # Build prompt
        user_prompt = PromptTemplates.XHS_NOTE_USER_TEMPLATE.format(
            topic=topic,
            content_type=content_type,
            audience=audience or "泛兴趣用户",
            style=style or "自然真实",
            extra_requirements=extra_requirements or "无",
        )

        # Add template structure hint
        if template.get("structure"):
            structure_hint = "\n\n参考结构：\n" + "\n".join(f"- {s}" for s in template["structure"])
            user_prompt += structure_hint

        logger.info(f"🎨 Generating note: topic='{topic}' type='{content_type}' template='{template_name}'")

        try:
            result = ai.generate_structured(
                system_prompt=PromptTemplates.XHS_NOTE_SYSTEM,
                user_prompt=user_prompt,
                json_schema={
                    "title": "string",
                    "body": "string",
                    "tags": ["string"],
                    "image_descriptions": ["string"],
                    "publish_time_suggestion": "string",
                },
                temperature=temperature,
            )

            # Validate result
            if not result.get("title") or not result.get("body"):
                logger.warning("AI returned incomplete note, retrying with lower temp...")
                result = ai.generate_structured(
                    system_prompt=PromptTemplates.XHS_NOTE_SYSTEM,
                    user_prompt=user_prompt + "\n\n请确保生成的笔记包含完整的标题和正文。",
                    json_schema={
                        "title": "string",
                        "body": "string",
                        "tags": ["string"],
                        "image_descriptions": ["string"],
                        "publish_time_suggestion": "string",
                    },
                    temperature=temperature - 0.2,
                )

            # Tags should be strings
            result["tags"] = [str(t) for t in result.get("tags", [])[:10]]
            result["content_type"] = content_type
            result["template_used"] = template_name
            result["generated_at"] = datetime.utcnow().isoformat()

            logger.info(f"✅ Note generated: '{result['title'][:50]}...'")
            return result

        except Exception as e:
            logger.error(f"❌ Note generation failed: {e}")
            return {
                "title": "",
                "body": "",
                "tags": [],
                "image_descriptions": [],
                "error": str(e),
            }

    def generate_comment(
        self,
        note_title: str,
        note_summary: str,
        note_type: str = "种草推荐",
        requirements: str = "",
    ) -> str:
        """Generate a natural-sounding comment for a note."""
        user_prompt = PromptTemplates.COMMENT_USER_TEMPLATE.format(
            title=note_title,
            summary=note_summary,
            note_type=note_type,
            requirements=requirements or "真实自然，不要过于夸张",
        )

        try:
            result = ai.generate_text(
                system_prompt=PromptTemplates.COMMENT_SYSTEM,
                user_prompt=user_prompt,
                temperature=0.9,
            )
            return result.strip().strip('"\'')
        except Exception as e:
            logger.error(f"Comment generation failed: {e}")
            return ""

    def generate_batch(
        self,
        topics: list[str],
        content_type: str = "种草推荐",
        count: int = 5,
    ) -> list[dict]:
        """Generate multiple notes in batch."""
        results = []
        for topic in topics[:count]:
            # Vary parameters for diversity
            ct = content_type
            if content_type == "auto":
                ct = random.choice(list(CONTENT_TYPES.keys()))

            note = self.generate_note(
                topic=topic,
                content_type=ct,
                temperature=random.uniform(0.7, 0.95),
            )
            results.append(note)
            
            # Brief pause between generations
            import time
            time.sleep(2)

        logger.info(f"📦 Batch generated {len(results)} notes")
        return results

    # ========== Note Creation & Publishing ==========

    def create_note_from_generation(
        self,
        generation: dict,
        images: list[str] = None,
        schedule_at: datetime = None,
    ) -> ContentTask:
        """Create a ContentTask from an AI generation result."""
        task = ContentTask(
            account_id=0,  # Will be assigned later
            platform="xiaohongshu",
            task_type="post",
            status="pending" if schedule_at else "running",
            content_type="note",
            prompt=generation.get("_prompt", ""),
            title=generation.get("title", ""),
            body=generation.get("body", ""),
            tags=",".join(generation.get("tags", [])),
            images=json.dumps(images or generation.get("image_descriptions", [])),
            scheduled_at=schedule_at,
        )
        session = db.session
        session.add(task)
        session.commit()
        session.refresh(task)
        logger.info(f"📝 Content task created: #{task.id} - '{task.title[:40]}...'")
        session.close()
        return task

    def publish_note(
        self,
        account_client: XHSClient,
        title: str,
        body: str,
        tags: list[str],
        image_paths: list[str] = None,
        schedule_time: str = "",
    ) -> dict:
        """
        Publish a note through the XHS client.
        Returns the publish response.
        """
        logger.info(f"📤 Publishing note: '{title[:40]}...'")

        result = account_client.publish_note(
            title=title,
            content=body + "\n\n" + " ".join(f"#{t}" for t in tags),
            images=image_paths,
            tags=tags,
            post_time=schedule_time,
        )

        if result.get("success"):
            logger.info(f"✅ Note published successfully: '{title[:40]}...'")
        else:
            logger.error(f"❌ Note publish failed: {result.get('msg', '')}")

        return result

    # ========== Task Interface (for Engine) ==========

    def generate_note_task(self, **params) -> dict:
        """Handler for engine task dispatch."""
        topic = params.get("topic", "")
        content_type = params.get("content_type", "种草推荐")
        generation = self.generate_note(topic, content_type, **params)
        return {
            "success": bool(generation.get("title")),
            "data": generation,
        }

    def get_stats(self) -> dict:
        """Get factory stats."""
        return {
            "content_types": list(CONTENT_TYPES.keys()),
            "templates": self.templates.list_templates(),
            "scheduled": len(self._scheduled_tasks),
        }


content_factory = ContentFactory()
