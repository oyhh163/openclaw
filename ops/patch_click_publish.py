#!/usr/bin/env python3
"""Patch cdp_publish _click_publish for xhs-publish-btn footer (2026 UI)."""
from pathlib import Path

p = Path("/root/.openclaw/workspace/skills/xiaohongshuskills/scripts/cdp_publish.py")
text = p.read_text(encoding="utf-8")

old = '''                // Strategy 2: search d-button-content / d-text spans
                var spans = document.querySelectorAll(
                    '.d-button-content .d-text, .d-button-content span'
                );
                for (var i = 0; i < spans.length; i++) {{
                    if (spans[i].textContent.trim() === '{btn_text}') {{
                        var el = spans[i].closest(
                            'button, [role="button"], .d-button, [class*="btn"], [class*="button"]'
                        );
                        if (!el) el = spans[i];
                        var r = el.getBoundingClientRect();
                        return {{ x: r.x, y: r.y, width: r.width, height: r.height }};
                    }}
                }}
                return null;'''

new = '''                // Strategy 2: search d-button-content / d-text spans
                var spans = document.querySelectorAll(
                    '.d-button-content .d-text, .d-button-content span'
                );
                for (var i = 0; i < spans.length; i++) {{
                    if (spans[i].textContent.trim() === '{btn_text}') {{
                        var el = spans[i].closest(
                            'button, [role="button"], .d-button, [class*="btn"], [class*="button"]'
                        );
                        if (!el) el = spans[i];
                        var r = el.getBoundingClientRect();
                        return {{ x: r.x, y: r.y, width: r.width, height: r.height }};
                    }}
                }}
                // Strategy 3: leaf nodes with exact publish text
                var walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
                while (walker.nextNode()) {{
                    var node = walker.currentNode;
                    if ((node.textContent || "").trim() !== '{btn_text}') continue;
                    var el = node.parentElement;
                    if (!el) continue;
                    var r = el.getBoundingClientRect();
                    if (r.width >= 20 && r.height >= 10) {{
                        return {{ x: r.x, y: r.y, width: r.width, height: r.height }};
                    }}
                }}
                // Strategy 4: xhs-publish-btn sticky footer (creator UI 2026)
                var host = document.querySelector('xhs-publish-btn');
                if (host && host.getAttribute('submit-disabled') !== 'true') {{
                    var hr = host.getBoundingClientRect();
                    if (hr.width >= 80 && hr.height >= 20) {{
                        var w = Math.min(140, Math.max(80, hr.width * 0.18));
                        return {{
                            x: hr.x + hr.width - w - 12,
                            y: hr.y + (hr.height - 40) / 2,
                            width: w,
                            height: 40,
                        }};
                    }}
                }}
                return null;'''

if old not in text:
    if "xhs-publish-btn" in text:
        print("already patched")
    else:
        raise SystemExit("_click_publish block not found")
else:
    p.write_text(text.replace(old, new, 1), encoding="utf-8")
    print("patched _click_publish")
