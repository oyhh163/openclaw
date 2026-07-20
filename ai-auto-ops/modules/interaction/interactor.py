"""
小墨 · 主动互动引擎
Interaction Engine — automated likes, comments, follows, and collects
with human-like behavior simulation to avoid detection.
"""

import random
import time
import json
from datetime import datetime, timedelta
from typing import Optional

from loguru import logger

from core.ai_engine import ai, PromptTemplates
from core.database import db, InteractionLog, Account
from platforms.xiaohongshu.client import XHSClient
from modules.content_factory.generator import content_factory


# ---------- Interaction Strategies ----------

class InteractionStrategy:
    """
    Defines how an account should interact on the platform.
    Different strategies for different goals (growth, engagement, brand building).
    """

    def __init__(
        self,
        name: str = "balanced",
        daily_likes: tuple[int, int] = (30, 80),
        daily_comments: tuple[int, int] = (5, 15),
        daily_follows: tuple[int, int] = (5, 20),
        daily_collects: tuple[int, int] = (10, 30),
        like_comment_ratio: float = 0.3,  # % of likes that also get comments
        follow_back_ratio: float = 0.15,   # % of follows that are mutual
        active_hours: tuple[int, int] = (8, 23),  # 8AM - 11PM
        pause_between_actions: tuple[int, int] = (3, 20),  # seconds
        pause_between_sessions: tuple[int, int] = (1800, 7200),  # 30min-2h between sessions
    ):
        self.name = name
        self.daily_likes = daily_likes
        self.daily_comments = daily_comments
        self.daily_follows = daily_follows
        self.daily_collects = daily_collects
        self.like_comment_ratio = like_comment_ratio
        self.follow_back_ratio = follow_back_ratio
        self.active_hours = active_hours
        self.pause_between_actions = pause_between_actions
        self.pause_between_sessions = pause_between_sessions

    def get_daily_budget(self) -> dict:
        """Get today's random budget for each action type."""
        return {
            "likes": random.randint(*self.daily_likes),
            "comments": random.randint(*self.daily_comments),
            "follows": random.randint(*self.daily_follows),
            "collects": random.randint(*self.daily_collects),
        }

    def should_comment(self, like_count: int) -> bool:
        """Decide whether to also comment on a liked note."""
        return random.random() < self.like_comment_ratio

    def is_active_time(self) -> bool:
        """Check if current time is within active hours."""
        hour = datetime.now().hour
        start, end = self.active_hours
        return start <= hour <= end


# Predefined strategies
STRATEGIES = {
    "aggressive_growth": InteractionStrategy(
        name="aggressive_growth",
        daily_likes=(100, 200),
        daily_comments=(15, 30),
        daily_follows=(30, 60),
        daily_collects=(20, 50),
        like_comment_ratio=0.2,
        active_hours=(7, 24),
        pause_between_actions=(2, 10),
    ),
    "balanced": InteractionStrategy(
        name="balanced",
        daily_likes=(30, 80),
        daily_comments=(5, 15),
        daily_follows=(5, 20),
        daily_collects=(10, 30),
        like_comment_ratio=0.3,
        active_hours=(8, 23),
        pause_between_actions=(3, 20),
    ),
    "conservative": InteractionStrategy(
        name="conservative",
        daily_likes=(10, 30),
        daily_comments=(2, 8),
        daily_follows=(2, 10),
        daily_collects=(5, 15),
        like_comment_ratio=0.25,
        active_hours=(10, 22),
        pause_between_actions=(10, 30),
    ),
    "content_first": InteractionStrategy(
        name="content_first",
        daily_likes=(20, 50),
        daily_comments=(10, 25),
        daily_follows=(3, 10),
        daily_collects=(15, 40),
        like_comment_ratio=0.5,
        active_hours=(9, 22),
        pause_between_actions=(5, 25),
    ),
}


class InteractionEngine:
    """
    主动互动引擎 · Active Interaction Engine
    
    Manages automated social interactions with human-like behavior patterns:
    - Randomized timing and pacing
    - Content-aware commenting
    - Session-based activity (not constant)
    - Cross-checking with account health
    """

    def __init__(self, strategy_name: str = "balanced"):
        self.strategy = STRATEGIES.get(strategy_name, STRATEGIES["balanced"])
        self._session_active = False
        self._running = False
        logger.info(f"🤝 Interaction Engine initialized (strategy: {strategy_name})")

    # ========== Core Interaction Methods ==========

    def like_notes(
        self,
        client: XHSClient,
        note_ids: list[str],
        account_id: int = None,
    ) -> list[dict]:
        """
        Like a batch of notes with human-like delays.
        Returns list of results.
        """
        if not note_ids:
            return []

        results = []
        logger.info(f"❤️ Liking {len(note_ids)} notes (account={account_id})")

        for i, note_id in enumerate(note_ids):
            try:
                result = client.like_note(note_id)
                results.append({
                    "note_id": note_id,
                    "success": result.get("success", False),
                    "action": "like",
                })
                self._log_interaction(account_id, "xiaohongshu", "like", note_id, result)

                # Variable delay between actions
                if i < len(note_ids) - 1:
                    delay = random.uniform(
                        self.strategy.pause_between_actions[0],
                        self.strategy.pause_between_actions[1],
                    )
                    time.sleep(delay)

            except Exception as e:
                logger.error(f"Like failed for {note_id}: {e}")
                results.append({"note_id": note_id, "success": False, "error": str(e)})

        liked = sum(1 for r in results if r["success"])
        logger.info(f"❤️ Liking complete: {liked}/{len(results)} successful")
        return results

    def comment_on_notes(
        self,
        client: XHSClient,
        notes: list[dict],  # [{"note_id": str, "title": str, "content": str}]
        account_id: int = None,
    ) -> list[dict]:
        """
        Comment on a batch of notes with AI-generated comments.
        notes: list of dicts with note_id, title, summary/content
        """
        if not notes:
            return []

        results = []
        logger.info(f"💬 Commenting on {len(notes)} notes (account={account_id})")

        for i, note in enumerate(notes):
            try:
                # Generate a context-aware comment
                comment_text = content_factory.generate_comment(
                    note_title=note.get("title", ""),
                    note_summary=note.get("content", note.get("summary", "")),
                    note_type=note.get("type", "种草推荐"),
                    requirements=note.get("requirements", ""),
                )

                if not comment_text or len(comment_text) < 3:
                    logger.warning(f"Skipping comment — generated text too short for {note.get('note_id')}")
                    continue

                # Post the comment
                result = client.post_comment(note["note_id"], comment_text)
                results.append({
                    "note_id": note["note_id"],
                    "comment": comment_text[:50],
                    "success": result.get("success", False),
                    "action": "comment",
                })
                self._log_interaction(
                    account_id, "xiaohongshu", "comment",
                    note["note_id"], result, comment_text,
                )

                # Longer delay after comments (more risky action)
                if i < len(notes) - 1:
                    delay = random.uniform(
                        max(30, self.strategy.pause_between_actions[0] * 2),
                        max(60, self.strategy.pause_between_actions[1] * 2),
                    )
                    time.sleep(delay)

            except Exception as e:
                logger.error(f"Comment failed for {note.get('note_id')}: {e}")
                results.append({
                    "note_id": note.get("note_id", ""),
                    "success": False,
                    "error": str(e),
                })

        successful = sum(1 for r in results if r["success"])
        logger.info(f"💬 Commenting complete: {successful}/{len(results)} successful")
        return results

    def follow_users(
        self,
        client: XHSClient,
        user_ids: list[str],
        account_id: int = None,
    ) -> list[dict]:
        """Follow a batch of users."""
        if not user_ids:
            return []

        results = []
        logger.info(f"👥 Following {len(user_ids)} users (account={account_id})")

        for i, uid in enumerate(user_ids):
            try:
                result = client.follow_user(uid)
                results.append({
                    "user_id": uid,
                    "success": result.get("success", False),
                    "action": "follow",
                })
                self._log_interaction(account_id, "xiaohongshu", "follow", uid, result)

                # Variable delay—following is high-risk, so use longer pauses
                if i < len(user_ids) - 1:
                    delay = random.uniform(
                        max(10, self.strategy.pause_between_actions[0] * 2),
                        max(30, self.strategy.pause_between_actions[1] * 2),
                    )
                    time.sleep(delay)

            except Exception as e:
                logger.error(f"Follow failed for {uid}: {e}")
                results.append({"user_id": uid, "success": False, "error": str(e)})

        successful = sum(1 for r in results if r["success"])
        logger.info(f"👥 Following complete: {successful}/{len(results)} successful")
        return results

    def collect_notes(
        self,
        client: XHSClient,
        note_ids: list[str],
        account_id: int = None,
    ) -> list[dict]:
        """Collect (bookmark/favorite) a batch of notes."""
        if not note_ids:
            return []

        results = []
        logger.info(f"🔖 Collecting {len(note_ids)} notes (account={account_id})")

        for i, note_id in enumerate(note_ids):
            try:
                result = client.collect_note(note_id)
                results.append({
                    "note_id": note_id,
                    "success": result.get("success", False),
                    "action": "collect",
                })
                self._log_interaction(account_id, "xiaohongshu", "collect", note_id, result)

                if i < len(note_ids) - 1:
                    time.sleep(random.uniform(
                        self.strategy.pause_between_actions[0],
                        self.strategy.pause_between_actions[1],
                    ))

            except Exception as e:
                logger.error(f"Collect failed for {note_id}: {e}")
                results.append({"note_id": note_id, "success": False, "error": str(e)})

        successful = sum(1 for r in results if r["success"])
        logger.info(f"🔖 Collecting complete: {successful}/{len(results)} successful")
        return results

    # ========== Session Management ==========

    def run_session(
        self,
        client: XHSClient,
        account_id: int = None,
        strategy_name: str = None,
        target_keywords: list[str] = None,
        max_duration_minutes: int = 30,
    ) -> dict:
        """
        Run one natural interaction session.
        Simulates a real user browsing and interacting during a session.
        """
        if not self.strategy.is_active_time():
            logger.info("🌙 Outside active hours, skipping session")
            return {"status": "skipped", "reason": "outside_active_hours"}

        strategy = STRATEGIES.get(strategy_name, self.strategy)
        budget = strategy.get_daily_budget()
        session_start = time.time()
        max_duration = max_duration_minutes * 60

        session_stats = {
            "likes_done": 0,
            "comments_done": 0,
            "follows_done": 0,
            "collects_done": 0,
            "notes_browsed": 0,
            "started_at": datetime.utcnow().isoformat(),
        }

        logger.info(f"🔄 Starting interaction session (budget: {budget})")

        try:
            # Step 1: Browse homefeed or search to find content
            target_keywords = target_keywords or ["好物推荐", "日常", "教程", "探店"]
            keyword = random.choice(target_keywords)
            logger.info(f"🔍 Searching for: '{keyword}'")

            search_result = client.search_notes(keyword, page=1, page_size=20)
            if not search_result.get("success"):
                logger.warning("Search failed, trying homefeed...")
                feed_result = client.get_homefeed(num=20)
                if not feed_result.get("success"):
                    return {"status": "failed", "error": "Cannot fetch feed"}
                notes = feed_result.get("data", {}).get("items", [])
            else:
                notes = search_result.get("data", {}).get("items", [])

            if not notes:
                logger.info("No notes found, ending session")
                return {"status": "empty", **session_stats}

            session_stats["notes_browsed"] = len(notes)

            # Step 2: Decide which notes to interact with
            notes_to_like = []
            notes_to_comment = []
            users_to_follow = []
            notes_to_collect = []

            for note in notes[:budget["likes"] + budget["collects"]]:
                note_id = note.get("id") or note.get("note_id", "")
                if not note_id:
                    continue

                # Browse — view the note
                time.sleep(random.uniform(5, 20))

                # Decide to like (80% chance)
                if len(notes_to_like) < budget["likes"] and random.random() < 0.8:
                    notes_to_like.append(note_id)

                    # Decide to comment (only if strategy says so)
                    if strategy.should_comment(len(notes_to_like)) and len(notes_to_comment) < budget["comments"]:
                        notes_to_comment.append({
                            "note_id": note_id,
                            "title": note.get("title", ""),
                            "content": note.get("desc", note.get("content", "")),
                            "type": note.get("type", "normal"),
                        })

                    # Sometimes collect
                    if len(notes_to_collect) < budget["collects"] and random.random() < 0.4:
                        notes_to_collect.append(note_id)

                # Decide to follow author (low probability)
                author = note.get("user", note.get("author", {}))
                author_id = author.get("user_id", "")
                if (
                    author_id
                    and len(users_to_follow) < budget["follows"]
                    and random.random() < 0.15
                ):
                    users_to_follow.append(author_id)

            # Step 3: Execute interactions
            # Likes first (lowest risk)
            like_results = self.like_notes(client, notes_to_like, account_id)
            session_stats["likes_done"] = sum(1 for r in like_results if r["success"])

            # Check if we have time
            if time.time() - session_start > max_duration:
                logger.info("⏰ Session time limit reached")
                return {"status": "time_limit", **session_stats}

            # Collects
            collect_results = self.collect_notes(client, notes_to_collect, account_id)
            session_stats["collects_done"] = sum(1 for r in collect_results if r["success"])

            if time.time() - session_start > max_duration:
                return {"status": "time_limit", **session_stats}

            # Comments (higher risk, do fewer)
            comment_results = self.comment_on_notes(client, notes_to_comment, account_id)
            session_stats["comments_done"] = sum(1 for r in comment_results if r["success"])

            if time.time() - session_start > max_duration:
                return {"status": "time_limit", **session_stats}

            # Follows (highest risk, do last and fewest)
            follow_results = self.follow_users(client, users_to_follow, account_id)
            session_stats["follows_done"] = sum(1 for r in follow_results if r["success"])

            session_stats["ended_at"] = datetime.utcnow().isoformat()
            session_stats["duration_seconds"] = time.time() - session_start
            session_stats["status"] = "completed"

            logger.info(f"✅ Session completed: {session_stats}")

        except Exception as e:
            logger.error(f"❌ Session failed: {e}")
            session_stats["status"] = "failed"
            session_stats["error"] = str(e)

        return session_stats

    # ========== Helpers ==========

    def _log_interaction(
        self,
        account_id: int,
        platform: str,
        action: str,
        target_id: str,
        result: dict,
        content: str = "",
    ):
        """Log interaction to database."""
        try:
            log = InteractionLog(
                account_id=account_id or 0,
                platform=platform,
                action=action,
                target_id=target_id,
                status="success" if result.get("success") else "failed",
                content=content,
                response_data=json.dumps(result.get("data", {})),
            )
            session = db.session
            session.add(log)
            session.commit()
            session.close()
        except Exception as e:
            logger.error(f"Failed to log interaction: {e}")

    def set_strategy(self, strategy_name: str):
        """Switch interaction strategy."""
        if strategy_name in STRATEGIES:
            self.strategy = STRATEGIES[strategy_name]
            logger.info(f"🔄 Switched to strategy: {strategy_name}")

    def get_stats(self) -> dict:
        """Get available strategies and current config."""
        return {
            "current_strategy": self.strategy.name,
            "available_strategies": list(STRATEGIES.keys()),
            "active_hours": self.strategy.active_hours,
        }


interaction_engine = InteractionEngine()
