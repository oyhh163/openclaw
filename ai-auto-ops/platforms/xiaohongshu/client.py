"""
小红书 API 客户端 · Xiaohongshu API Client
Handles HTTP requests, cookie/session management, rate limiting, and API wrappers.
"""

import json
import time
import random
import hashlib
from datetime import datetime
from typing import Optional
from urllib.parse import urlencode, urlparse, parse_qs

import requests
from loguru import logger

from .models import (
    XHSUser, XHSNote, XHSComment, XHSActionResponse, XHSAccountInfo
)


# ---------- Constants ----------

XHS_BASE_URL = "https://www.xiaohongshu.com"
XHS_API_URL = "https://edith.xiaohongshu.com/api"
XHS_WEB_URL = "https://www.xiaohongshu.com"

# Known API endpoints (reverse-engineered, subject to change)
API_ENDPOINTS = {
    # Note operations
    "note_detail": "/api/sns/web/v1/feed",
    "note_homepage": "/api/sns/web/v1/homefeed",
    "note_publish": "/api/sns/web/v1/note/publish",
    "note_delete": "/api/sns/web/v1/note/delete",
    "note_search": "/api/sns/web/v1/search/notes",
    
    # Interaction
    "like": "/api/sns/web/v1/note/like",
    "unlike": "/api/sns/web/v1/note/unlike",
    "collect": "/api/sns/web/v1/note/collect",
    "uncollect": "/api/sns/web/v1/note/uncollect",
    "comment": "/api/sns/web/v1/comment/post",
    "delete_comment": "/api/sns/web/v1/comment/delete",
    "comment_list": "/api/sns/web/v1/comment/list",
    
    # User
    "follow": "/api/sns/web/v1/user/follow",
    "unfollow": "/api/sns/web/v1/user/unfollow",
    "user_info": "/api/sns/web/v1/user/otherinfo",
    "user_notes": "/api/sns/web/v1/user/notes",
    
    # Account
    "account_info": "/api/sns/web/v1/user/selfinfo",
    "account_notes": "/api/sns/web/v1/user/self/notes",
}


class XHSRateLimiter:
    """
    小红书记录 · 速率限制器
    Mimics human behavior patterns to avoid rate limiting.
    """
    
    # Action -> (min_interval_seconds, max_interval_seconds, daily_limit)
    ACTION_LIMITS = {
        "like": (3, 15, 200),
        "comment": (30, 120, 50),
        "follow": (60, 300, 30),
        "collect": (5, 20, 150),
        "publish_note": (600, 3600, 5),
        "view_note": (2, 8, 500),
        "search": (10, 30, 100),
    }
    
    def __init__(self):
        self._last_action: dict[str, float] = {}
        self._daily_counts: dict[str, int] = {}
        self._last_reset_date = datetime.now().date()
    
    def _check_date(self):
        """Reset daily counters if day changed."""
        today = datetime.now().date()
        if today != self._last_reset_date:
            self._daily_counts.clear()
            self._last_reset_date = today
    
    def wait_if_needed(self, action: str) -> float:
        """
        Block until it's safe to perform the action.
        Returns the sleep duration in seconds.
        """
        self._check_date()
        
        limits = self.ACTION_LIMITS.get(action, (1, 5, 1000))
        min_interval, max_interval, daily_limit = limits
        
        # Check daily limit
        daily_count = self._daily_counts.get(action, 0)
        if daily_count >= daily_limit:
            # Calculate reset time (next day)
            wait_seconds = self._seconds_until_tomorrow()
            logger.warning(f"⚠️ Daily limit reached for '{action}' ({daily_limit}), waiting {wait_seconds:.0f}s")
            if wait_seconds > 0:
                time.sleep(wait_seconds)
            self._daily_counts[action] = 0
        
        # Wait based on last action time
        last_time = self._last_action.get(action, 0)
        elapsed = time.time() - last_time
        wait_time = random.uniform(min_interval, max_interval)
        
        if elapsed < wait_time:
            sleep_duration = wait_time - elapsed + random.uniform(0, 2)
            time.sleep(sleep_duration)
            return sleep_duration
        
        return 0.0
    
    def record_action(self, action: str):
        """Record that an action was performed."""
        self._last_action[action] = time.time()
        self._daily_counts[action] = self._daily_counts.get(action, 0) + 1
    
    def _seconds_until_tomorrow(self) -> float:
        now = datetime.now()
        tomorrow = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        return (tomorrow - now).total_seconds()
    
    def get_remaining(self, action: str) -> int:
        """Get remaining daily actions for a given type."""
        self._check_date()
        limits = self.ACTION_LIMITS.get(action, (1, 5, 1000))
        daily_limit = limits[2]
        return max(0, daily_limit - self._daily_counts.get(action, 0))


class XHSClient:
    """
    小红书客户端 · Xiaohongshu API Client
    
    Handles:
    - Cookie-based authentication
    - Request signing (X-S/X-T parameters)
    - Rate limiting
    - Proxy support
    - Error handling and retry
    """
    
    def __init__(
        self,
        cookies: dict | str = None,
        proxy: str = None,
        user_agent: str = None,
        account_id: int = None,
    ):
        self.account_id = account_id
        
        # Parse cookies
        if isinstance(cookies, str):
            self.cookies = self._parse_cookie_string(cookies)
        else:
            self.cookies = cookies or {}
        
        # Setup session
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": user_agent or self._random_user_agent(),
            "Origin": XHS_WEB_URL,
            "Referer": XHS_WEB_URL + "/",
            "Content-Type": "application/json;charset=UTF-8",
        })
        
        # Apply cookies to session
        for key, value in self.cookies.items():
            self.session.cookies.set(key, value)
        
        # Proxy
        self.proxy = proxy
        if proxy:
            self.session.proxies = {"http": proxy, "https": proxy}
        
        # Rate limiter
        self.rate_limiter = XHSRateLimiter()
        
        # Token tracking
        self._xsrf_token = self.cookies.get("x-t", "") or self.cookies.get("xsrf", "")
        
        logger.info(f"🔑 XHS client initialized (account_id={account_id})")
    
    def _parse_cookie_string(self, cookie_str: str) -> dict:
        """Parse 'key1=value1; key2=value2' into dict."""
        cookies = {}
        for item in cookie_str.split(";"):
            item = item.strip()
            if "=" in item:
                key, value = item.split("=", 1)
                cookies[key.strip()] = value.strip()
        return cookies
    
    def _random_user_agent(self) -> str:
        """Random mobile UA to avoid fingerprinting."""
        agents = [
            "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Mobile/15E148 Safari/604.1",
            "Mozilla/5.0 (iPhone; CPU iPhone OS 17_3_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.3.1 Mobile/15E148 Safari/604.1",
            "Mozilla/5.0 (Linux; Android 14; SM-S928B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.6099.230 Mobile Safari/537.36",
            "Mozilla/5.0 (Linux; Android 14; Pixel 8 Pro) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.6261.64 Mobile Safari/537.36",
            "Mozilla/5.0 (iPhone; CPU iPhone OS 17_2 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 MicroMessenger/8.0.47",
        ]
        return random.choice(agents)
    
    def _sign_request(self, path: str, data: dict = None) -> dict:
        """
        Generate X-S / X-T signature headers.
        NOTE: This is a reverse-engineered approximation.
        The actual signing algorithm changes frequently and needs regular updates.
        """
        ts = str(int(time.time()))
        # Basic signature using path + timestamp + a fixed salt
        # In production, this needs to match the current XHS signing algorithm
        sign_str = f"{path}:{ts}:{json.dumps(data or {}, separators=(',', ':'))}"
        # Placeholder — real implementation needs reverse engineering or wasm decrypt
        signature = hashlib.md5(sign_str.encode()).hexdigest()
        
        return {
            "X-t": ts,
            "X-s": signature,
            "X-b3-traceid": hashlib.md5(f"{ts}{random.random()}".encode()).hexdigest()[:16],
        }
    
    def _request(
        self,
        method: str,
        endpoint_key: str,
        params: dict = None,
        data: dict = None,
        signed: bool = True,
        action: str = "view_note",
    ) -> requests.Response:
        """Make an API request with rate limiting and signing."""
        # Rate limit
        self.rate_limiter.wait_if_needed(action)
        
        # Build URL
        path = API_ENDPOINTS.get(endpoint_key)
        if not path:
            raise ValueError(f"Unknown endpoint: {endpoint_key}")
        
        url = f"{XHS_API_URL}{path}"
        
        # Sign request
        if signed:
            sign_headers = self._sign_request(path, data)
            self.session.headers.update(sign_headers)
        
        # Add X-Xsrf-Token if we have it
        if self._xsrf_token:
            self.session.headers["X-Xsrf-Token"] = self._xsrf_token
        
        # Add random delay before request
        time.sleep(random.uniform(0.3, 1.5))
        
        # Execute
        try:
            if method.upper() == "GET":
                resp = self.session.get(url, params=params, timeout=15)
            else:
                resp = self.session.post(url, json=data, params=params, timeout=15)
            
            # Record action
            self.rate_limiter.record_action(action)
            
            # Handle response
            if resp.status_code == 200:
                return resp
            elif resp.status_code == 403:
                logger.error(f"🚫 XHS 403 - Account may be restricted (acc={self.account_id})")
                raise Exception("XHS_FORBIDDEN")
            elif resp.status_code == 429:
                logger.warning(f"⏳ XHS 429 - Rate limited, backing off (acc={self.account_id})")
                time.sleep(random.uniform(60, 180))
                raise Exception("XHS_RATE_LIMITED")
            else:
                logger.error(f"XHS request failed: {resp.status_code} {resp.text[:200]}")
                resp.raise_for_status()
                
        except requests.exceptions.RequestException as e:
            logger.error(f"XHS request error: {e}")
            raise
    
    def _parse_response(self, resp: requests.Response) -> dict:
        """Parse XHS API response, checking for success."""
        try:
            data = resp.json()
        except json.JSONDecodeError:
            logger.error(f"XHS non-JSON response: {resp.text[:200]}")
            return {"success": False, "msg": "Invalid response format", "data": {}}
        
        # XHS response format: { "success": true/false, "msg": "...", "data": {...} }
        if data.get("success"):
            return {"success": True, "data": data.get("data", {}), "msg": data.get("msg", "")}
        else:
            msg = data.get("msg", data.get("message", "Unknown error"))
            logger.warning(f"XHS API error: {msg}")
            return {"success": False, "msg": msg, "data": data.get("data", {})}
    
    # ========== Note Operations ==========
    
    def get_note_detail(self, note_id: str) -> dict:
        """Get detailed info about a note."""
        resp = self._request("POST", "note_detail", data={"source_note_id": note_id}, action="view_note")
        return self._parse_response(resp)
    
    def get_homefeed(self, cursor: str = "", num: int = 20) -> dict:
        """Get home feed notes."""
        data = {"cursor_score": cursor, "num": num}
        resp = self._request("POST", "note_homepage", data=data, action="view_note")
        return self._parse_response(resp)
    
    def search_notes(self, keyword: str, page: int = 1, page_size: int = 20, sort: str = "general") -> dict:
        """
        Search notes by keyword.
        sort: general, most_liked, newest
        """
        data = {
            "keyword": keyword,
            "page": page,
            "page_size": page_size,
            "sort": sort,
        }
        resp = self._request("POST", "note_search", data=data, action="search")
        return self._parse_response(resp)
    
    def publish_note(
        self,
        title: str,
        content: str,
        images: list[str] = None,
        tags: list[str] = None,
        topic_id: str = "",
        post_time: str = "",
    ) -> dict:
        """
        Publish a note.
        images: list of local file paths to upload first
        """
        # Step 1: Upload images (simplified — actual upload is multipart)
        # In production, call image upload endpoint first
        image_ids = []
        if images:
            for img_path in images:
                img_id = self._upload_image(img_path)
                if img_id:
                    image_ids.append(img_id)
                time.sleep(random.uniform(1, 3))
        
        # Step 2: Publish
        publish_data = {
            "title": title,
            "desc": content,
            "images": image_ids,
            "tags": [{"name": t, "type": "topic"} for t in (tags or [])],
            "topic_id": topic_id,
            "post_time": post_time,
            "at_users": [],
            "note_type": "normal",
        }
        if post_time:
            publish_data["post_time"] = post_time  # Scheduled publish
        
        resp = self._request("POST", "note_publish", data=publish_data, action="publish_note")
        return self._parse_response(resp)
    
    def _upload_image(self, image_path: str) -> str | None:
        """
        Upload an image to XHS CDN.
        Returns image_id on success.
        """
        # TODO: Implement multipart upload to XHS media endpoint
        # This endpoint changes frequently
        logger.info(f"📤 Uploading image: {image_path}")
        return None  # Placeholder
    
    def delete_note(self, note_id: str) -> dict:
        resp = self._request("POST", "note_delete", data={"note_id": note_id}, action="publish_note")
        return self._parse_response(resp)
    
    # ========== Interaction Operations ==========
    
    def like_note(self, note_id: str) -> dict:
        resp = self._request("POST", "like", data={"note_id": note_id}, action="like")
        return self._parse_response(resp)
    
    def unlike_note(self, note_id: str) -> dict:
        resp = self._request("POST", "unlike", data={"note_id": note_id}, action="like")
        return self._parse_response(resp)
    
    def collect_note(self, note_id: str, collect_ids: list[str] = None) -> dict:
        data = {"note_id": note_id, "collect_ids": collect_ids or []}
        resp = self._request("POST", "collect", data=data, action="collect")
        return self._parse_response(resp)
    
    def post_comment(self, note_id: str, content: str, parent_comment_id: str = "") -> dict:
        data = {
            "note_id": note_id,
            "content": content,
            "parent_comment_id": parent_comment_id,
        }
        resp = self._request("POST", "comment", data=data, action="comment")
        return self._parse_response(resp)
    
    def delete_comment(self, note_id: str, comment_id: str) -> dict:
        data = {"note_id": note_id, "comment_id": comment_id}
        resp = self._request("POST", "delete_comment", data=data, action="comment")
        return self._parse_response(resp)
    
    def get_comments(self, note_id: str, cursor: str = "") -> dict:
        data = {"note_id": note_id, "cursor": cursor}
        resp = self._request("POST", "comment_list", data=data, action="view_note")
        return self._parse_response(resp)
    
    def follow_user(self, user_id: str) -> dict:
        resp = self._request("POST", "follow", data={"user_id": user_id}, action="follow")
        return self._parse_response(resp)
    
    def unfollow_user(self, user_id: str) -> dict:
        resp = self._request("POST", "unfollow", data={"user_id": user_id}, action="follow")
        return self._parse_response(resp)
    
    def get_user_info(self, user_id: str) -> dict:
        resp = self._request("POST", "user_info", data={"user_id": user_id}, action="view_note")
        return self._parse_response(resp)
    
    def get_account_info(self) -> dict:
        resp = self._request("POST", "account_info", data={}, action="view_note")
        return self._parse_response(resp)
    
    def get_account_notes(self, cursor: str = "", num: int = 30) -> dict:
        data = {"cursor": cursor, "num": num}
        resp = self._request("POST", "account_notes", data=data, action="view_note")
        return self._parse_response(resp)
    
    # ========== Account Status ==========
    
    def get_account_overview(self) -> XHSAccountInfo:
        """Get a summary of current account status and daily action limits."""
        info = XHSAccountInfo(user_id="", nickname="")
        try:
            account_data = self.get_account_info()
            if account_data.get("success"):
                user = account_data["data"].get("user", {})
                info.user_id = user.get("user_id", "")
                info.nickname = user.get("nickname", "")
                info.fans_total = user.get("followers", 0)
                info.notes_total = user.get("notes", 0)
            
            # Daily remaining actions
            info.remaining_actions_today = min(
                self.rate_limiter.get_remaining("like"),
                self.rate_limiter.get_remaining("comment"),
            )
        except Exception as e:
            logger.error(f"Failed to get account overview: {e}")
        
        return info
    
    def update_cookies(self, new_cookies: dict | str):
        """Update session cookies (e.g., after re-login)."""
        if isinstance(new_cookies, str):
            new_cookies = self._parse_cookie_string(new_cookies)
        self.cookies.update(new_cookies)
        for key, value in new_cookies.items():
            self.session.cookies.set(key, value)
        logger.info("🔄 XHS cookies updated")
    
    @property
    def remaining_actions(self) -> dict:
        """Get remaining action counts for today."""
        return {
            "like": self.rate_limiter.get_remaining("like"),
            "comment": self.rate_limiter.get_remaining("comment"),
            "follow": self.rate_limiter.get_remaining("follow"),
            "collect": self.rate_limiter.get_remaining("collect"),
            "publish": self.rate_limiter.get_remaining("publish_note"),
        }
