#!/usr/bin/env python3
import json
import os
import sys

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
SCRIPTS = os.path.join(WORKSPACE, "skills", "xiaohongshuskills", "scripts")
for p in (WORKSPACE, SCRIPTS):
    if os.path.isdir(p) and p not in sys.path:
        sys.path.insert(0, p)

ACCOUNT = "xiaohongshu_默认号"


def main() -> int:
    from skills.account_ops.browser_session import create_xhs_publisher, find_cdp_port_for_account

    port = find_cdp_port_for_account(ACCOUNT)
    pub = create_xhs_publisher(ACCOUNT, port=port)
    pub.connect(reuse_existing_tab=True)
    pub._navigate("https://www.xiaohongshu.com/explore")
    pub._sleep(3)

    expr = r"""
    (() => {
      const html = document.documentElement.innerHTML;
      const apis = [];
      const re = /api\/im[^"'\\s]{0,100}/g;
      let m;
      while ((m = re.exec(html)) !== null && apis.length < 30) {
        apis.push(m[0]);
      }
      const uniq = [...new Set(apis)];
      return {
        url: location.href,
        apiPaths: uniq,
        cookieHasA1: document.cookie.indexOf("a1=") >= 0,
      };
    })()
    """
    print(json.dumps(pub._evaluate(expr), ensure_ascii=False, indent=2))

    # try common session list paths via page fetch (signatures from page)
    paths = [
        "/api/im/v2/message/extract",
        "/api/im/v2/session/list",
        "/api/im/v1/session/list",
        "/api/sns/web/v1/im/session",
        "/api/sns/web/v2/im/sessions",
    ]
    fetch_expr = (
        "(async () => { const paths = "
        + json.dumps(paths)
        + """; const out = [];
      for (const path of paths) {
        const url = "https://edith.xiaohongshu.com" + path;
        try {
          const r = await fetch(url, {
            method: "GET",
            credentials: "include",
            headers: { Accept: "application/json, text/plain, */*" },
          });
          const text = await r.text();
          out.push({ path, status: r.status, preview: text.slice(0, 300) });
        } catch (e) {
          out.push({ path, error: String(e) });
        }
      }
      return out;
    })()"""
    )
    print("fetch tries:", json.dumps(pub._evaluate(fetch_expr), ensure_ascii=False, indent=2)[:4000])
    pub.disconnect()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
