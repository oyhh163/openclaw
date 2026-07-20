"""采集抖音当前账号自有作品及顶层评论用户。"""

from __future__ import annotations

import json
import time
from typing import Any

from platforms.douyin.cdp_session import DouyinCDPSession, TargetNotFound, TargetRef


SELF_PAGE_URL = "https://www.douyin.com/user/self"


class ActiveDmCollector:
    """通过 www.douyin.com 页面产生的已签名请求采集数据。"""

    def __init__(self, port: int = 9242, log_fn=None):
        self.cdp = DouyinCDPSession(port, timeout=25)
        self.port = int(port)
        self.log_fn = log_fn
        self.target: TargetRef | None = None

    def _log(self, phase: str, message: str) -> None:
        if self.log_fn:
            self.log_fn("info", phase, message)
        print(f"[active_dm_collector] {phase}: {message}", flush=True)

    def ensure_target(self) -> TargetRef:
        if self.target:
            return self.target
        try:
            self.target = self.cdp.get_target("web")
        except TargetNotFound:
            self.target = self.cdp.create_target(SELF_PAGE_URL)
        return self.target

    def _navigate(self, url: str, wait_seconds: float = 6.0) -> TargetRef:
        target = self.ensure_target()
        self.cdp.navigate(target, url)
        time.sleep(wait_seconds)
        risk = self.cdp.visible_risk(target)
        if risk.get("blocked"):
            raise RuntimeError(f"douyin_risk:{risk.get('kind')}:{risk.get('word')}")
        return target

    def _fetch_resources(self, marker: str) -> list[dict[str, Any]]:
        expression = f'''(async () => {{
            const marker = {json.dumps(marker)};
            const urls = [...new Set(performance.getEntriesByType('resource')
                .map(item => item.name).filter(url => url.includes(marker)))];
            const result = [];
            for (const url of urls) {{
                try {{
                    const response = await fetch(url, {{credentials:'include'}});
                    const data = await response.json();
                    result.push({{url, status:response.status, data}});
                }} catch (error) {{
                    result.push({{url, status:0, error:String(error)}});
                }}
            }}
            return result;
        }})()'''
        result = self.cdp.evaluate(self.ensure_target(), expression, await_promise=True)
        return result if isinstance(result, list) else []

    def _reload(self, wait_seconds: float = 7.0) -> None:
        """绕过 SPA 内存缓存，确保页面重新产生可复用的已签名请求。"""
        self.cdp.command(self.ensure_target(), "Page.reload", {"ignoreCache": True})
        time.sleep(wait_seconds)

    def _scroll_page(self) -> None:
        expression = r'''(() => {
            window.scrollTo(0, document.documentElement.scrollHeight);
            const scrollables = [...document.querySelectorAll('div')].filter(element => {
                const style = getComputedStyle(element);
                return element.scrollHeight > element.clientHeight + 80
                    && ['auto', 'scroll'].includes(style.overflowY);
            });
            scrollables.forEach(element => element.scrollTop = element.scrollHeight);
            return scrollables.length;
        })()'''
        self.cdp.evaluate(self.ensure_target(), expression)

    @staticmethod
    def _profile_from_payloads(payloads: list[dict[str, Any]]) -> dict[str, Any]:
        for item in reversed(payloads):
            data = item.get("data") or {}
            user = data.get("user") or {}
            if data.get("status_code") == 0 and user.get("sec_uid"):
                return {
                    "sec_uid": str(user.get("sec_uid") or ""),
                    "uid": str(user.get("uid") or ""),
                    "nickname": str(user.get("nickname") or ""),
                }
        raise RuntimeError("douyin_self_profile_unavailable")

    def _profile_from_page(self) -> dict[str, Any]:
        """SPA 缓存不发 profile 请求时，从自有作品请求和页面标题恢复身份。"""
        expression = r'''(() => {
            const postUrl = performance.getEntriesByType('resource')
                .map(item => item.name)
                .find(url => url.includes('/aweme/v1/web/aweme/post/'));
            let secUid = '';
            try { secUid = new URL(postUrl).searchParams.get('sec_user_id') || ''; } catch (_) {}
            const title = document.title || '';
            const nickname = title.includes('的抖音') ? title.split('的抖音')[0].trim() : '';
            return {sec_uid:secUid, uid:'', nickname};
        })()'''
        profile = self.cdp.evaluate(self.ensure_target(), expression)
        if not isinstance(profile, dict) or not profile.get("sec_uid"):
            raise RuntimeError("douyin_self_profile_unavailable")
        return profile

    def collect_self_profile(self) -> dict[str, Any]:
        self._navigate(SELF_PAGE_URL, wait_seconds=7)
        payloads = self._fetch_resources("/aweme/v1/web/user/profile/self/")
        try:
            profile = self._profile_from_payloads(payloads)
        except RuntimeError:
            self._reload()
            payloads = self._fetch_resources("/aweme/v1/web/user/profile/self/")
            try:
                profile = self._profile_from_payloads(payloads)
            except RuntimeError:
                profile = self._profile_from_page()
        self._log("profile", f"当前账号: {profile['nickname']} ({profile['sec_uid'][:12]}...)")
        return profile

    @staticmethod
    def _normalize_work(item: dict[str, Any]) -> dict[str, Any]:
        aweme_id = str(item.get("aweme_id") or "")
        is_note = int(item.get("aweme_type") or 0) == 68 or bool(item.get("images"))
        status = item.get("status") or {}
        statistics = item.get("statistics") or {}
        work_type = "note" if is_note else "video"
        return {
            "aweme_id": aweme_id,
            "work_type": work_type,
            "desc": str(item.get("desc") or item.get("item_title") or ""),
            "create_time": int(item.get("create_time") or 0),
            "comment_count": int(statistics.get("comment_count") or 0),
            "url": f"https://www.douyin.com/{work_type}/{aweme_id}",
            "is_private": bool(status.get("is_private")),
        }

    def collect_works(self, max_scrolls: int = 20) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        profile = self.collect_self_profile()
        seen_urls: set[str] = set()
        works: dict[str, dict[str, Any]] = {}
        for _ in range(max_scrolls):
            payloads = self._fetch_resources("/aweme/v1/web/aweme/post/")
            has_more = False
            for payload in payloads:
                url = str(payload.get("url") or "")
                if url in seen_urls:
                    continue
                seen_urls.add(url)
                data = payload.get("data") or {}
                if data.get("status_code") != 0:
                    continue
                has_more = has_more or bool(data.get("has_more"))
                for raw in data.get("aweme_list") or []:
                    work = self._normalize_work(raw)
                    if work["aweme_id"] and not work["is_private"]:
                        works[work["aweme_id"]] = work
            if works and not has_more:
                break
            before = len(seen_urls)
            self._scroll_page()
            time.sleep(2)
            if len(self._fetch_resources("/aweme/v1/web/aweme/post/")) <= before and works:
                break
        result = sorted(works.values(), key=lambda item: item["create_time"], reverse=True)
        self._log("works", f"发现公开作品 {len(result)} 个")
        return profile, result

    @staticmethod
    def select_works(
        works: list[dict[str, Any]],
        scope: str,
        selected_ids: list[str] | None = None,
        recent_count: int = 1,
    ) -> list[dict[str, Any]]:
        owned = {str(item.get("aweme_id")): item for item in works}
        if scope == "selected":
            ids = [str(value) for value in (selected_ids or []) if str(value)]
            if not ids:
                raise ValueError("selected_work_ids_required")
            missing = [value for value in ids if value not in owned]
            if missing:
                raise ValueError(f"selected_work_not_owned:{','.join(missing)}")
            return [owned[value] for value in ids]
        if scope == "recent":
            count = int(recent_count)
            if count < 1 or count > 50:
                raise ValueError("recent_count_out_of_range")
            return sorted(works, key=lambda item: item["create_time"], reverse=True)[:count]
        if scope == "all":
            return sorted(works, key=lambda item: item["create_time"], reverse=True)
        raise ValueError(f"unknown_work_scope:{scope}")

    @staticmethod
    def _normalize_api_comments(payloads: list[dict[str, Any]], self_sec_uid: str) -> list[dict[str, Any]]:
        comments: list[dict[str, Any]] = []
        seen_users: set[str] = set()
        for payload in payloads:
            data = payload.get("data") or {}
            if data.get("status_code") != 0:
                continue
            for item in data.get("comments") or []:
                user = item.get("user") or {}
                sec_uid = str(user.get("sec_uid") or "")
                text = str(item.get("text") or "").strip()
                if not sec_uid or sec_uid == self_sec_uid or not text or sec_uid in seen_users:
                    continue
                seen_users.add(sec_uid)
                follow_status = user.get("follow_status")
                relation = "mutual" if follow_status == 2 else (
                    "stranger" if follow_status in (0, 1) else "unknown"
                )
                comments.append({
                    "comment_id": str(item.get("cid") or ""),
                    "comment_text": text,
                    "sec_uid": sec_uid,
                    "nickname": str(user.get("nickname") or ""),
                    "relation_type": relation,
                })
        return comments

    def collect_video_comments(self, work: dict[str, Any], self_sec_uid: str) -> list[dict[str, Any]]:
        self._navigate(str(work["url"]), wait_seconds=7)
        expected = int(work.get("comment_count") or 0)
        for _ in range(12):
            payloads = self._fetch_resources("/aweme/v1/web/comment/list/")
            if not payloads:
                self._reload()
                payloads = self._fetch_resources("/aweme/v1/web/comment/list/")
            comments = self._normalize_api_comments(payloads, self_sec_uid)
            if not payloads or len(comments) >= expected or not any(
                (item.get("data") or {}).get("has_more") for item in payloads
            ):
                return comments
            self._scroll_page()
            time.sleep(2)
        return self._normalize_api_comments(
            self._fetch_resources("/aweme/v1/web/comment/list/"), self_sec_uid
        )

    def _parse_note_rows(self, self_sec_uid: str) -> list[dict[str, Any]]:
        expression = r'''(() => {
            const visible = element => {
                const rect = element.getBoundingClientRect();
                return rect.width > 0 && rect.height > 0;
            };
            const rows = [...document.querySelectorAll('.dIlRe7ZV.xvIrNQth')]
                .filter(row => !row.closest('.replyContainer') && visible(row));
            return rows.map(row => {
                const user = row.querySelector('a[href*="/user/"]');
                const content = row.querySelector('.FduGc_lz');
                const more = row.querySelector('[id^="tooltip_"]');
                const href = user?.href || '';
                return {
                    comment_id: (more?.id || '').replace(/^tooltip_/, ''),
                    comment_text: (content?.innerText || '').trim(),
                    sec_uid: (href.split('/user/')[1] || '').split(/[?#]/)[0],
                    nickname: (user?.innerText || '').replace(/作者/g, '').trim(),
                    relation_type: (row.innerText || '').includes('互相关注') ? 'mutual' : 'unknown',
                    has_reply_action: [...row.querySelectorAll('*')]
                        .some(element => (element.innerText || '').trim() === '回复')
                };
            }).filter(item => item.sec_uid && item.comment_text && item.has_reply_action);
        })()'''
        rows = self.cdp.evaluate(self.ensure_target(), expression) or []
        comments: list[dict[str, Any]] = []
        seen_users: set[str] = set()
        for item in rows:
            sec_uid = str(item.get("sec_uid") or "")
            if sec_uid == self_sec_uid or sec_uid in seen_users:
                continue
            seen_users.add(sec_uid)
            item.pop("has_reply_action", None)
            comments.append(item)
        return comments

    def collect_note_comments(self, work: dict[str, Any], self_sec_uid: str) -> list[dict[str, Any]]:
        target = self._navigate(str(work["url"]), wait_seconds=7)
        clicked = self.cdp.evaluate(
            target,
            r'''(() => {
                const icon = document.querySelector('div[data-e2e="feed-comment-icon"], div.p9sQWW6T');
                if (!icon) return {ok:false, reason:'comment_icon_not_found'};
                icon.click();
                return {ok:true};
            })()''',
        )
        if not isinstance(clicked, dict) or not clicked.get("ok"):
            raise RuntimeError((clicked or {}).get("reason", "comment_icon_not_found"))
        time.sleep(3)
        previous = -1
        comments: list[dict[str, Any]] = []
        for _ in range(12):
            comments = self._parse_note_rows(self_sec_uid)
            if len(comments) == previous:
                break
            previous = len(comments)
            self._scroll_page()
            time.sleep(1.5)
        return comments

    def collect_comments(self, work: dict[str, Any], self_sec_uid: str) -> list[dict[str, Any]]:
        if work.get("work_type") == "note":
            comments = self.collect_note_comments(work, self_sec_uid)
        else:
            comments = self.collect_video_comments(work, self_sec_uid)
        self._log("comments", f"作品 {work.get('aweme_id')} 获取评论用户 {len(comments)} 个")
        return comments
