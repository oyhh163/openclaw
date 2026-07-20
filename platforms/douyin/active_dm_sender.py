"""抖音主动私信页面操作、风险检测与真实发送确认。"""

from __future__ import annotations

import json
import os
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from platforms.douyin.cdp_session import (
    BrowserOperationLease,
    DouyinCDPSession,
    TargetNotFound,
    TargetRef,
)


@dataclass(frozen=True)
class SendSnapshot:
    """发送前后可比对的页面快照。"""

    editor_text: str
    message_text: str
    conversation_preview: str
    header_title: str


def _normalize_nickname(value: str) -> str:
    """忽略昵称中的表情、标点和空白，保留字母与数字进行同人校验。"""
    normalized = unicodedata.normalize("NFKC", str(value or ""))
    return "".join(character for character in normalized if character.isalnum())


def verify_send(before: SendSnapshot, after: SendSnapshot, content: str) -> bool:
    """只有编辑器、消息气泡和会话预览同时变化才确认成功。"""
    return (
        not after.editor_text.strip("\u200b\n ")
        and after.message_text.count(content) > before.message_text.count(content)
        and content in after.conversation_preview
    )


class ActiveDmSender:
    """主动私信发送器；任何不确定结果都禁止二次点击。"""

    def __init__(self, port: int = 9242, log_fn=None):
        self.cdp = DouyinCDPSession(port, timeout=25)
        self.port = int(port)
        self.log_fn = log_fn
        self.target: TargetRef | None = None

    def _log(self, phase: str, message: str) -> None:
        if self.log_fn:
            self.log_fn("info", phase, message)
        print(f"[active_dm_sender] {phase}: {message}", flush=True)

    def ensure_target(self) -> TargetRef:
        if self.target:
            return self.target
        try:
            self.target = self.cdp.get_target("web")
        except TargetNotFound:
            self.target = self.cdp.create_target("https://www.douyin.com/")
        return self.target

    def _navigate_profile(self, sec_uid: str) -> TargetRef:
        target = self.ensure_target()
        self.cdp.navigate(target, f"https://www.douyin.com/user/{sec_uid}")
        time.sleep(7)
        return target

    def _risk_screenshot(
        self,
        target: TargetRef,
        task_id: str,
        candidate_id: int,
    ) -> tuple[dict[str, Any], str]:
        risk = self.cdp.visible_risk(target)
        if not risk.get("blocked"):
            return risk, ""
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        workspace = os.path.expanduser("~/.openclaw/workspace")
        path = os.path.join(
            workspace,
            "centers",
            "tasks",
            "artifacts",
            str(task_id or "manual"),
            f"{candidate_id}-{timestamp}.png",
        )
        self.cdp.capture_screenshot(target, path)
        return risk, path

    def open_conversation(self, sec_uid: str, expected_nickname: str = "") -> dict[str, Any]:
        target = self._navigate_profile(sec_uid)
        risk = self.cdp.visible_risk(target)
        if risk.get("blocked"):
            return {"ok": False, "reason": "risk_blocked", "risk": risk}
        expression = r'''(() => {
            const visible = element => {
                const rect = element.getBoundingClientRect();
                return rect.width > 0 && rect.height > 0;
            };
            const buttons = [...document.querySelectorAll('button')].filter(visible);
            const dm = buttons.find(button => (button.innerText || '').trim() === '私信');
            const follow = buttons.find(button =>
                button.matches('[data-e2e="user-info-follow-btn"]'));
            if (!dm) return {ok:false, reason:'dm_button_not_found'};
            const followText = (follow?.innerText || '').trim();
            const relation = followText.includes('相互关注') ? 'mutual' : 'stranger';
            dm.click();
            return {ok:true, relation_type:relation};
        })()'''
        opened = self.cdp.evaluate(target, expression)
        if not isinstance(opened, dict) or not opened.get("ok"):
            return opened if isinstance(opened, dict) else {"ok": False, "reason": "dm_open_failed"}
        time.sleep(5)
        ready = self.cdp.evaluate(
            target,
            r'''(() => {
                const root = document.querySelector('.componentsRightPanelwrapper');
                const editor = root?.querySelector('div.messageEditorinputArea[contenteditable=true]');
                const title = (root?.querySelector('.RightPanelHeadertitle')?.innerText || '').trim();
                const text = (root?.innerText || '').trim();
                return {
                    ok: Boolean(root && editor && title),
                    title,
                    profile_sec_uid: location.pathname.split('/user/')[1]?.split(/[/?#]/)[0] || '',
                    privacy_restricted: text.includes('无法发送消息')
                        || text.includes('暂时不能给对方发消息')
                };
            })()''',
        )
        if not isinstance(ready, dict) or not ready.get("ok"):
            return {"ok": False, "reason": "dm_editor_not_found"}
        if ready.get("privacy_restricted"):
            return {"ok": False, "reason": "privacy_restricted"}
        if ready.get("profile_sec_uid") != sec_uid:
            return {
                "ok": False,
                "reason": "conversation_sec_uid_mismatch",
                "profile_sec_uid": ready.get("profile_sec_uid"),
            }
        if expected_nickname and _normalize_nickname(ready.get("title", "")) != _normalize_nickname(expected_nickname):
            return {
                "ok": False,
                "reason": "conversation_identity_mismatch",
                "title": ready.get("title"),
                "expected_nickname": expected_nickname,
            }
        return {
            "ok": True,
            "relation_type": opened.get("relation_type", "unknown"),
            "title": ready.get("title", ""),
        }

    def snapshot(self) -> SendSnapshot:
        expression = r'''(() => {
            const root = document.querySelector('.componentsRightPanelwrapper');
            const editor = root?.querySelector('div.messageEditorinputArea[contenteditable=true]');
            const ownTexts = [...(root?.querySelectorAll(
                '.messageMessageBoxcontentBox.messageMessageBoxisFromMe .TextMessageTextpureText'
            ) || [])].map(element => (element.innerText || '').trim()).filter(Boolean);
            const current = document.querySelector(
                '.conversationConversationItemcurConversation .ConversationItemDescwrapper'
            );
            return {
                editor_text: editor?.innerText || '',
                message_text: ownTexts.join('\n'),
                conversation_preview: (current?.innerText || '').trim(),
                header_title: (root?.querySelector('.RightPanelHeadertitle')?.innerText || '').trim()
            };
        })()'''
        result = self.cdp.evaluate(self.ensure_target(), expression)
        if not isinstance(result, dict):
            raise RuntimeError("send_snapshot_failed")
        return SendSnapshot(**result)

    def fill_editor(self, content: str) -> dict[str, Any]:
        expression = f'''(() => {{
            const content = {json.dumps(content, ensure_ascii=False)};
            const root = document.querySelector('.componentsRightPanelwrapper');
            const editor = root?.querySelector('div.messageEditorinputArea[contenteditable=true]');
            if (!editor) return {{ok:false, reason:'dm_editor_not_found'}};
            editor.focus();
            const selection = window.getSelection();
            const range = document.createRange();
            range.selectNodeContents(editor);
            selection.removeAllRanges();
            selection.addRange(range);
            document.execCommand('insertText', false, content);
            editor.dispatchEvent(new Event('input', {{bubbles:true}}));
            return {{ok:(editor.innerText || '').includes(content), value:editor.innerText || ''}};
        }})()'''
        result = self.cdp.evaluate(self.ensure_target(), expression)
        time.sleep(0.5)
        return result if isinstance(result, dict) else {"ok": False, "reason": "editor_fill_failed"}

    def clear_editor(self) -> bool:
        expression = r'''(() => {
            const editor = document.querySelector(
                '.componentsRightPanelwrapper div.messageEditorinputArea[contenteditable=true]');
            if (!editor) return false;
            editor.focus();
            const selection = window.getSelection();
            const range = document.createRange();
            range.selectNodeContents(editor);
            selection.removeAllRanges();
            selection.addRange(range);
            document.execCommand('delete', false);
            editor.dispatchEvent(new Event('input', {bubbles:true}));
            return !(editor.innerText || '').trim();
        })()'''
        return bool(self.cdp.evaluate(self.ensure_target(), expression))

    def inspect_send_control(self) -> dict[str, Any]:
        expression = r'''(() => {
            const root = document.querySelector('.componentsRightPanelwrapper');
            const action = root?.querySelector('.messageMsgInputinputAction');
            const button = action?.querySelector('svg.e2e-send-msg-btn');
            if (!button) return {ok:false, reason:'send_control_not_found'};
            const paths = [...button.querySelectorAll('path')].map(path => path.getAttribute('d') || '');
            const propsKey = Object.keys(button).find(key => key.startsWith('__reactProps$'));
            const hasReactClick = Boolean(propsKey && button[propsKey]?.onClick);
            const validShape = paths.length >= 2 && paths.some(path => path.includes('17.5 30'));
            return {ok:validShape && hasReactClick, validShape, hasReactClick};
        })()'''
        result = self.cdp.evaluate(self.ensure_target(), expression)
        return result if isinstance(result, dict) else {"ok": False, "reason": "send_control_probe_failed"}

    def _click_send_once(self) -> bool:
        expression = r'''(() => {
            const button = document.querySelector(
                '.componentsRightPanelwrapper .messageMsgInputinputAction svg.e2e-send-msg-btn');
            if (!button) return false;
            const propsKey = Object.keys(button).find(key => key.startsWith('__reactProps$'));
            const handler = propsKey && button[propsKey]?.onClick;
            if (typeof handler !== 'function') return false;
            handler();
            return true;
        })()'''
        return bool(self.cdp.evaluate(self.ensure_target(), expression))

    def _wait_for_confirmation(self, before: SendSnapshot, content: str) -> tuple[bool, SendSnapshot]:
        after = before
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            time.sleep(0.5)
            after = self.snapshot()
            if verify_send(before, after, content):
                return True, after
        return False, after

    def send(
        self,
        candidate: dict[str, Any],
        task_id: str = "",
        prepare_only: bool = False,
    ) -> dict[str, Any]:
        candidate_id = int(candidate.get("id") or 0)
        content = str(candidate.get("draft") or "").strip()
        if not content or len(content) > 80:
            return {"status": "failed", "error": "draft_length_invalid"}
        with BrowserOperationLease(self.port):
            opened = self.open_conversation(
                str(candidate.get("sec_uid") or ""),
                str(candidate.get("nickname") or ""),
            )
            if not opened.get("ok"):
                risk, screenshot = self._risk_screenshot(self.ensure_target(), task_id, candidate_id)
                if opened.get("reason") == "risk_blocked" or risk.get("blocked"):
                    return {"status": "blocked", "error": opened.get("reason"),
                            "risk": risk, "screenshot": screenshot}
                return {
                    "status": "failed",
                    "error": opened.get("reason", "dm_open_failed"),
                    "actual_title": opened.get("title", ""),
                    "expected_nickname": opened.get("expected_nickname", ""),
                }
            before = self.snapshot()
            filled = self.fill_editor(content)
            if not filled.get("ok"):
                return {"status": "failed", "error": filled.get("reason", "editor_fill_failed")}
            control = self.inspect_send_control()
            if not control.get("ok"):
                self.clear_editor()
                return {"status": "failed", "error": "send_control_invalid", "control": control}
            if prepare_only:
                cleared = self.clear_editor()
                return {"status": "prepared", "relation_type": opened.get("relation_type"),
                        "title": opened.get("title"), "control": control, "cleared": cleared}
            if not self._click_send_once():
                return {"status": "failed", "error": "send_click_failed"}
            confirmed, after = self._wait_for_confirmation(before, content)
            if confirmed:
                self._log("send", f"候选 {candidate_id} 私信已确认发送")
                return {"status": "sent", "relation_type": opened.get("relation_type")}
            return {
                "status": "uncertain",
                "error": "send_confirmation_failed",
                "editor_empty": not after.editor_text.strip("\u200b\n "),
                "bubble_visible": after.message_text.count(content) > before.message_text.count(content),
                "preview_updated": content in after.conversation_preview,
            }
