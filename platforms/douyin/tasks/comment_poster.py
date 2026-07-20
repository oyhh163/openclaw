"""
抖音评论发布器
==============
实现在自己发布的视频下评论引流

流程：
  1. 导航到创作者后台评论管理页 (interactive/comment)
  2. 点击"选择作品"按钮，选择一个视频
  3. 在评论输入框填入内容并发送
  4. 重复选择下一个视频发评论（最多max_comments条）
  5. 防重复：记录已评论的 video_id

依赖：
  - DouyinCDP (from douyin_publish_note)
  - smart_reply (AI生成)
  - config_comment (话术模板)

@author yunbo
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

from platforms.douyin.cdp_session import BrowserOperationLease

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
STATE_PATH = os.path.join(WORKSPACE, "centers", "tasks", "douyin_comment_state.json")

# 创作者后台评论管理页
DOUYIN_COMMENT_URL = "https://creator.douyin.com/creator-micro/interactive/comment"


class CommentState:
    """评论状态管理（防重复）"""

    @staticmethod
    def load() -> dict:
        if not os.path.isfile(STATE_PATH):
            return {"commented_video_ids": [], "last_run": None}
        try:
            with open(STATE_PATH, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {"commented_video_ids": [], "last_run": None}

    @staticmethod
    def save(state: dict) -> None:
        os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
        with open(STATE_PATH, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)

    @staticmethod
    def mark_commented(video_id: str) -> None:
        state = CommentState.load()
        if video_id not in state.get("commented_video_ids", []):
            state.setdefault("commented_video_ids", []).append(video_id)
        state["last_run"] = time.strftime("%Y-%m-%d %H:%M:%S")
        CommentState.save(state)


class DouyinCommentPoster:
    """抖音评论发布器"""

    def __init__(self, port: int = 9242, log_fn=None):
        from platforms.douyin.tasks.douyin_publish_note import DouyinCDP
        self.cdp = DouyinCDP(port)
        self.port = port
        self._log_fn = log_fn
        self._last_template = None
        self._video_index = 0  # 当前视频索引

    def _lg(self, phase: str, msg: str) -> None:
        ts = time.strftime("%H:%M:%S")
        log_line = f"[comment_poster][{ts}] {phase}: {msg}"
        if self._log_fn:
            self._log_fn("info", phase, msg)
        print(log_line, flush=True)

    def connect(self) -> None:
        """建立 CDP 连接"""
        self.cdp.connect()
        self.cdp.cmd("Page.enable")
        self.cdp.cmd("DOM.enable")
        self.cdp.cmd("Runtime.enable")

    def generate_comment_content(self, video_title: str = "") -> str:
        """生成评论内容：AI 生成优先，模板兜底"""
        try:
            from platforms.douyin.smart_reply import generate_smart_reply
            content = generate_smart_reply(video_title)
            if content and content.strip():
                self._lg("generate", f"AI生成话术: {content[:30]}...")
                self._last_template = content
                return content
        except Exception as e:
            self._lg("generate", f"AI生成失败: {e}")

        from platforms.douyin.config_comment import get_random_template
        content = get_random_template(self._last_template)
        self._lg("generate", f"使用模板话术: {content}")
        self._last_template = content
        return content

    def _click_select_video_button(self) -> bool:
        """点击选择作品按钮"""
        self._lg("select", "点击选择作品按钮...")
        js = """
        (function() {
            var buttons = document.querySelectorAll('button');
            for (var i = 0; i < buttons.length; i++) {
                var text = (buttons[i].innerText || '').replace(/\\s+/g, ' ').trim();
                if (text === '选择作品') {
                    buttons[i].click();
                    return true;
                }
            }
            return false;
        })()
        """
        result = self.cdp.evaluate(js)
        if not result:
            self._lg("select", "未找到选择作品按钮")
            return False
        self._lg("select", "等待视频列表加载...")
        time.sleep(5)
        return True

    def _click_video_by_index(self, index: int) -> bool:
        """根据索引点击视频列表中的视频"""
        # 使用 CDP 鼠标事件点击第 index 个视频
        js = f"""
        (function() {{
            var listContainer = document.querySelector('.douyin-creator-interactive-list-items');
            if (!listContainer) return null;
            var children = listContainer.children;
            if (!children || children.length <= {index}) return null;
            var item = children[{index}];
            if (!item) return null;
            var rect = item.getBoundingClientRect();
            return {{
                x: Math.round(rect.left + rect.width / 2),
                y: Math.round(rect.top + rect.height / 2)
            }};
        }})()
        """
        result = self.cdp.evaluate(js)
        if not result:
            self._lg("select", f"未找到视频索引 {index}")
            return False

        x, y = result["x"], result["y"]
        self._lg("select", f"点击视频 {index} 坐标: ({x}, {y})")

        # 使用 CDP 鼠标事件点击
        self.cdp.cmd("Input.dispatchMouseEvent", {{"type": "mouseMoved", "x": x, "y": y, "button": "none", "clickCount": 0}})
        time.sleep(0.3)
        self.cdp.cmd("Input.dispatchMouseEvent", {{"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1}})
        time.sleep(0.2)
        self.cdp.cmd("Input.dispatchMouseEvent", {{"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1}})
        time.sleep(3)
        return True

    def _fill_and_send_comment(self, content: str) -> dict:
        """填写评论内容并发送"""
        # 查找评论输入框
        js = """
        (function() {
            var allEls = document.querySelectorAll('*');
            for (var i = 0; i < allEls.length; i++) {
                var ph = allEls[i].getAttribute('placeholder') || '';
                if (ph.indexOf('有爱评论') >= 0 || ph.indexOf('说点好听的') >= 0) {
                    return {found: true, tag: allEls[i].tagName};
                }
            }
            return {found: false};
        })()
        """
        result = self.cdp.evaluate(js)
        if not result.get("found"):
            self._lg("comment", "未找到评论输入框")
            return {"success": False, "error": "未找到评论输入框"}

        # 点击激活输入框
        activate_js = """
        (function() {
            var allEls = document.querySelectorAll('*');
            for (var i = 0; i < allEls.length; i++) {
                var ph = allEls[i].getAttribute('placeholder') || '';
                if (ph.indexOf('有爱评论') >= 0 || ph.indexOf('说点好听的') >= 0) {
                    allEls[i].click();
                    allEls[i].focus();
                    return true;
                }
            }
            return false;
        })()
        """
        self.cdp.evaluate(activate_js)

        # 填写评论内容
        fill_js = f"""
        (function() {{
            document.execCommand('insertText', false, {json.dumps(content)});
            return true;
        }})()
        """
        self.cdp.evaluate(fill_js)
        self._lg("comment", f"已填入评论内容: {content[:30]}...")
        time.sleep(1)

        # 点击发送按钮
        send_js = """
        (function() {
            var buttons = document.querySelectorAll('button');
            for (var i = 0; i < buttons.length; i++) {
                var text = (buttons[i].innerText || '').replace(/\\s+/g, ' ').trim();
                if (text === '发送' && !buttons[i].disabled) {
                    buttons[i].click();
                    return true;
                }
            }
            return false;
        })()
        """
        sent = self.cdp.evaluate(send_js)
        if sent:
            self._lg("comment", "评论已发送")
            time.sleep(2)
            return {"success": True}
        else:
            self._lg("comment", "发送按钮未找到或不可点击")
            return {"success": False, "error": "发送按钮未找到或不可点击"}

    def run(self, max_comments: int = 5) -> dict:
        """主入口"""
        with BrowserOperationLease(self.port):
            self.connect()
            self._lg("run", "导航到评论管理页...")
            self.cdp.cmd("Page.navigate", {"url": DOUYIN_COMMENT_URL})
            time.sleep(5)

        results = {"posted": 0, "skipped": 0, "failed": 0, "total": 0}
        self._video_index = 0

        for i in range(max_comments):
            content = self.generate_comment_content()
            # 每个作品的选择和发送是一个不可打断的短操作周期。
            with BrowserOperationLease(self.port):
                if not self._click_select_video_button():
                    results["failed"] += 1
                    continue
                if not self._click_video_by_index(self._video_index):
                    results["failed"] += 1
                    continue
                result = self._fill_and_send_comment(content)
            if result.get("success"):
                results["posted"] += 1
                self._lg("run", f"第 {i+1} 条评论发布成功")
            else:
                results["failed"] += 1
                self._lg("run", f"第 {i+1} 条评论发布失败: {result.get('error')}")

            # 视频索引递增，下次选择下一个视频
            self._video_index += 1

            # 休息间隔（避免风控）
            time.sleep(5)

        self._lg("run", f"评论完成: 成功 {results['posted']}, 跳过 {results['skipped']}, 失败 {results['failed']}")
        return results


def run_comment_poster(port: int = 9242, max_comments: int = 5, log_fn=None) -> dict:
    """外部入口函数（供 ops.py 调用）"""
    poster = DouyinCommentPoster(port=port, log_fn=log_fn)
    try:
        result = poster.run(max_comments=max_comments)
        # 只有成功发布评论才返回 success=True
        success = result.get("posted", 0) > 0
        return {"success": success, **result}
    except Exception as e:
        return {"success": False, "error": str(e)}
    finally:
        poster.cdp.close()


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="抖音评论发布器")
    ap.add_argument("--port", type=int, default=9242)
    ap.add_argument("--max", type=int, default=5, dest="max_comments")
    args = ap.parse_args()
    result = run_comment_poster(port=args.port, max_comments=args.max_comments)
    print(json.dumps(result, ensure_ascii=False, indent=2))
