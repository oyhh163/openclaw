#!/usr/bin/env python3
"""Patch cdp_publish _click_publish to use Accessibility + JS click on shadow button."""
from pathlib import Path

p = Path("/root/.openclaw/workspace/skills/xiaohongshuskills/scripts/cdp_publish.py")
text = p.read_text(encoding="utf-8")

helper = '''
    def _click_publish_via_accessibility(self) -> bool:
        """Click 发布 in xhs-publish-btn (closed shadow DOM) via AX + DOM.resolveNode."""
        self._send("Accessibility.enable")
        tree = self._send("Accessibility.getFullAXTree")
        target = None
        for node in tree.get("nodes", []):
            name = (node.get("name", {}) or {}).get("value", "")
            role = (node.get("role", {}) or {}).get("value", "")
            if name == "发布" and role == "button":
                target = node
                break
        if not target:
            return False

        backend_id = target.get("backendDOMNodeId")
        if not backend_id:
            return False

        resolved = self._send("DOM.resolveNode", {"backendNodeId": backend_id})
        obj = resolved.get("object") or {}
        object_id = obj.get("objectId")
        if not object_id:
            return False

        try:
            req = self._send("DOM.requestNode", {"objectId": object_id})
            node_id = req.get("nodeId")
            if node_id:
                box = self._send("DOM.getBoxModel", {"nodeId": node_id})
                content = (box.get("model") or {}).get("content") or []
                if len(content) >= 8:
                    xs, ys = content[0::2], content[1::2]
                    cx, cy = sum(xs) / len(xs), sum(ys) / len(ys)
                    print(f"[cdp_publish] Clicking publish button at ({cx:.0f}, {cy:.0f}) via AX…")
                    for event_type in ("mousePressed", "mouseReleased"):
                        self._send(
                            "Input.dispatchMouseEvent",
                            {
                                "type": event_type,
                                "x": float(cx),
                                "y": float(cy),
                                "button": "left",
                                "clickCount": 1,
                            },
                        )
                        self._sleep(0.05, minimum_seconds=0.02)
        except Exception as exc:
            print(f"[cdp_publish] AX box click fallback: {exc}")

        self._send(
            "Runtime.callFunctionOn",
            {
                "objectId": object_id,
                "functionDeclaration": "function(){ this.click(); return true; }",
                "returnByValue": True,
            },
        )
        return True

    def _wait_publish_success(self, timeout: float = 12.0) -> bool:
        deadline = time.time() + max(3.0, timeout)
        while time.time() < deadline:
            url = self._evaluate("window.location.href") or ""
            if "/publish/success" in url or "publish/success" in url:
                return True
            body = self._evaluate("(document.body && document.body.innerText) || ''") or ""
            if "发布成功" in body or "笔记发布成功" in body:
                return True
            self._sleep(1.0, minimum_seconds=0.5)
        return False

'''

marker = "    def _click_publish(self):"
if "_click_publish_via_accessibility" in text:
    print("helper already present")
else:
    if marker not in text:
        raise SystemExit("marker not found")
    text = text.replace(marker, helper + marker, 1)
    print("inserted helper")

old_body_start = '''    def _click_publish(self):
        """Click the publish button using CDP mouse events."""
        print("[cdp_publish] Clicking publish button...")
        self._sleep(ACTION_INTERVAL, minimum_seconds=0.25)

        btn_text = SELECTORS["publish_button_text"]'''

new_body_start = '''    def _click_publish(self):
        """Click the publish button using CDP mouse events."""
        print("[cdp_publish] Clicking publish button...")
        self._sleep(ACTION_INTERVAL, minimum_seconds=0.25)

        if self._click_publish_via_accessibility():
            if self._wait_publish_success():
                print("[cdp_publish] Publish success page detected.")
                note_link = self._evaluate("""
                    (function() {
                        var links = document.querySelectorAll('a[href*="xiaohongshu.com/explore"]');
                        if (links.length > 0) return links[0].href;
                        return null;
                    })();
                """)
                return note_link
            print("[cdp_publish] WARN: publish click sent but success page not detected.")

        btn_text = SELECTORS["publish_button_text"]'''

if old_body_start not in text:
    if "_click_publish_via_accessibility()" in text.split("def _click_publish")[1][:800]:
        print("_click_publish already patched")
    else:
        raise SystemExit("_click_publish head not found")
else:
    text = text.replace(old_body_start, new_body_start, 1)
    print("patched _click_publish head")

old_return = '''        self._click_element_by_cdp("publish button", js_get_rect)
        print("[cdp_publish] Publish button clicked.")

        # Wait for publish success and get note link
        self._sleep(5, minimum_seconds=2.0)
        note_link = self._evaluate("""
            (function() {
                // Try to find note link in success message
                var links = document.querySelectorAll('a[href*="xiaohongshu.com/explore"]');
                if (links.length > 0) {
                    return links[0].href;
                }
                // Try to find note ID in page
                var noteId = document.body.textContent.match(/\\b[0-9a-fA-F]{24}\\b/);
                if (noteId) {
                    return 'https://www.xiaohongshu.com/explore/' + noteId[0];
                }
                return null;
            })();
        """)

        return note_link'''

new_return = '''        self._click_element_by_cdp("publish button", js_get_rect)
        print("[cdp_publish] Publish button clicked (legacy selector).")
        if not self._wait_publish_success():
            raise CDPError("Publish button clicked but success page not detected.")
        note_link = self._evaluate("""
            (function() {
                var links = document.querySelectorAll('a[href*="xiaohongshu.com/explore"]');
                if (links.length > 0) return links[0].href;
                var noteId = document.body.textContent.match(/\\b[0-9a-fA-F]{24}\\b/);
                if (noteId) return 'https://www.xiaohongshu.com/explore/' + noteId[0];
                return null;
            })();
        """)
        return note_link'''

if old_return not in text:
    print("legacy return block already patched or missing")
else:
    text = text.replace(old_return, new_return, 1)
    print("patched legacy return")

p.write_text(text, encoding="utf-8")
