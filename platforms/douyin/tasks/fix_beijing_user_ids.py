"""
修复北京社保实时数据中错误的抖音 user_id（评论文本被误存为抖音号）。

通过 CDP 在已登录抖音页面内调用评论 API，按评论正文匹配 sec_uid / unique_id。
"""
import json
import os
import re
import shutil
import sys
import time
from datetime import datetime

import requests
import websocket

sys.path.insert(0, os.path.expanduser("~/.openclaw/workspace"))
from platforms.douyin.chrome import ChromeManager

DATA_PATH = os.path.expanduser("~/Desktop/销售话术/社保/实时数据_北京.json")
PORT = None
TAB_ID = None


def _norm_text(s: str) -> str:
    s = (s or "").strip()
    s = re.sub(r"\s+", " ", s)
    return s


def _is_sec_uid(uid: str) -> bool:
    return bool(uid) and str(uid).startswith("MS4wLjAB")


_is_valid_uid = _is_sec_uid


def _is_searchable_id(uid: str) -> bool:
    uid = str(uid or "").strip()
    if not uid or _is_sec_uid(uid):
        return False
    if re.search(r"[\u4e00-\u9fff，。！？]", uid):
        return False
    return len(uid) <= 32


def _fetch_comments_index(video_id: str, max_pages: int = 8):
    """返回 text -> info 与 sec_uid -> info 两个索引"""
    by_text = {}
    by_sec = {}
    cursor = 0
    for page in range(max_pages):
        expr = f"""
(async () => {{
  try {{
    const url = 'https://www.douyin.com/aweme/v1/web/comment/list/?aweme_id={video_id}&count=50&cursor={cursor}&item_type=0';
    const r = await fetch(url, {{ credentials: 'include', headers: {{ 'Accept': 'application/json' }} }});
    const d = await r.json();
    if (!d.comments) return JSON.stringify({{ ok: false, error: 'no comments', status: r.status }});
    return JSON.stringify({{
      ok: true,
      has_more: !!d.has_more,
      cursor: d.cursor || 0,
      comments: d.comments.map(c => ({{
        text: c.text || '',
        nickname: (c.user && c.user.nickname) || '',
        sec_uid: (c.user && c.user.sec_uid) || '',
        unique_id: (c.user && (c.user.unique_id || c.user.short_id)) || ''
      }}))
    }});
  }} catch (e) {{
    return JSON.stringify({{ ok: false, error: e.message }});
  }}
}})()
"""
        ws = websocket.create_connection(
            f"ws://127.0.0.1:{PORT}/devtools/page/{TAB_ID}", timeout=20, origin="http://127.0.0.1"
        )
        ws.send(json.dumps({
            "id": int(time.time() * 1000) % 100000,
            "method": "Runtime.evaluate",
            "params": {"expression": expr, "returnByValue": True, "awaitPromise": True},
        }))
        raw = json.loads(ws.recv())
        ws.close()
        val = json.loads(raw.get("result", {}).get("result", {}).get("value", "{}"))
        if not val.get("ok"):
            if page == 0:
                print(f"    ⚠️ 视频 {video_id} 拉取失败: {val.get('error', val)}")
            break
        for c in val.get("comments", []):
            info = {
                "sec_uid": c.get("sec_uid") or "",
                "unique_id": c.get("unique_id") or "",
                "nickname": c.get("nickname") or "",
            }
            text = _norm_text(c.get("text"))
            if text:
                by_text[text] = info
            if info["sec_uid"]:
                by_sec[info["sec_uid"]] = info
        if not val.get("has_more"):
            break
        cursor = val.get("cursor") or 0
        time.sleep(0.8)
    return by_text, by_sec


def _detect_port():
    mgr = ChromeManager()
    port = mgr.detect_port()
    if not port:
        raise RuntimeError("Chrome CDP 不可用，请先启动带 --remote-debugging-port=18800 的 Chrome 并登录抖音")
    return port


def _fetch_comments(video_id: str, max_pages: int = 8):
    by_text, _ = _fetch_comments_index(video_id, max_pages)
    return by_text


def _pick_tab(port: int):
    tabs = requests.get(f"http://127.0.0.1:{port}/json", timeout=8).json()
    for t in tabs:
        url = t.get("url", "")
        if t.get("type") == "page" and "douyin.com" in url and "passport" not in url:
            return t["id"]
    mgr = ChromeManager()
    tab_id = mgr.create_tab(port, "https://www.douyin.com/")
    if tab_id:
        time.sleep(4)
        return tab_id
    raise RuntimeError("无法创建抖音标签页")


def _ensure_video_context(video_id: str):
    mgr = ChromeManager()
    url = f"https://www.douyin.com/video/{video_id}"
    mgr.cdp_send(PORT, TAB_ID, "Page.navigate", {"url": url})
    time.sleep(3)


def fix_data(path: str = DATA_PATH, dry_run: bool = False):
    global PORT, TAB_ID
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    PORT = _detect_port()
    TAB_ID = _pick_tab(PORT)
    print(f"[fix] CDP port={PORT}, tab={TAB_ID[:8]}...")

    bad_videos = set()
    for tier in ("high", "medium", "low"):
        for item in data.get(tier, []):
            if not _is_valid_uid(item.get("user_id", "")):
                vid = item.get("video_id")
                if vid:
                    bad_videos.add(str(vid))

    print(f"[fix] 待修复视频数: {len(bad_videos)}")

    video_maps = {}
    for i, vid in enumerate(sorted(bad_videos), 1):
        print(f"[fix] ({i}/{len(bad_videos)}) 拉取视频 {vid} 评论...")
        _ensure_video_context(vid)
        video_maps[vid] = _fetch_comments(vid)
        print(f"    → 索引 {len(video_maps[vid])} 条评论")
        time.sleep(1)

    fixed = skipped = 0
    for tier in ("high", "medium", "low"):
        for item in data.get(tier, []):
            uid = item.get("user_id", "")
            if _is_valid_uid(uid):
                continue
            text = _norm_text(item.get("text") or item.get("content") or uid)
            vid = str(item.get("video_id") or "")
            hit = (video_maps.get(vid) or {}).get(text)
            if not hit and text:
                # 宽松匹配：去 emoji / @ 前缀
                alt = re.sub(r"^@", "", text)
                for k, v in (video_maps.get(vid) or {}).items():
                    if _norm_text(k) == alt or alt in k or k in alt:
                        hit = v
                        break
            if not hit or not hit.get("sec_uid"):
                skipped += 1
                continue
            item["user_id"] = hit["unique_id"] if hit.get("unique_id") else hit["sec_uid"]
            if hit.get("unique_id"):
                item["unique_id"] = hit["unique_id"]
            if hit.get("sec_uid"):
                item["sec_uid"] = hit["sec_uid"]
            if hit.get("nickname") and not item.get("user_display"):
                item["user_display"] = hit["nickname"]
            fixed += 1

    data["updateTime"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    data.setdefault("logs", []).append(
        f"[fix_user_ids] 修复抖音号 {fixed} 条，未匹配 {skipped} 条 @ {data['updateTime']}"
    )

    print(f"[fix] 完成: 修复 {fixed} 条, 未匹配 {skipped} 条")
    if dry_run:
        return {"fixed": fixed, "skipped": skipped, "dry_run": True}

    backup = path + ".bak." + datetime.now().strftime("%Y%m%d%H%M%S")
    shutil.copy2(path, backup)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"[fix] 已备份: {backup}")
    print(f"[fix] 已写入: {path}")
    return {"fixed": fixed, "skipped": skipped, "backup": backup}


def make_searchable(path: str = DATA_PATH, dry_run: bool = False):
    """将 user_id 改为可在抖音 App 搜索的短抖音号（unique_id）。"""
    global PORT, TAB_ID
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    PORT = _detect_port()
    TAB_ID = _pick_tab(PORT)
    print(f"[searchable] CDP port={PORT}, tab={TAB_ID[:8]}...")

    videos = set()
    for tier in ("high", "medium", "low"):
        for item in data.get(tier, []):
            vid = item.get("video_id")
            if vid:
                videos.add(str(vid))

    print(f"[searchable] 拉取 {len(videos)} 个视频评论索引...")
    video_by_sec = {}
    video_by_text = {}
    for i, vid in enumerate(sorted(videos), 1):
        print(f"[searchable] ({i}/{len(videos)}) 视频 {vid}")
        _ensure_video_context(vid)
        by_text, by_sec = _fetch_comments_index(vid)
        video_by_text[vid] = by_text
        video_by_sec[vid] = by_sec
        print(f"    → {len(by_text)} 评论, {len(by_sec)} sec_uid")
        time.sleep(0.8)

    updated = skipped = already = 0
    for tier in ("high", "medium", "low"):
        for item in data.get(tier, []):
            uid = str(item.get("user_id") or "").strip()
            sec = str(item.get("sec_uid") or "").strip()
            unique = str(item.get("unique_id") or "").strip()

            if _is_sec_uid(uid) and not sec:
                sec = uid
                item["sec_uid"] = sec
            elif _is_sec_uid(uid):
                sec = uid

            if unique and _is_searchable_id(unique):
                item["user_id"] = unique
                if _is_sec_uid(uid):
                    item["sec_uid"] = uid
                already += 1
                continue

            if _is_searchable_id(uid) and not _is_sec_uid(uid):
                item["unique_id"] = uid
                already += 1
                continue

            vid = str(item.get("video_id") or "")
            text = _norm_text(item.get("text") or item.get("content") or "")
            hit = None
            if sec and vid in video_by_sec:
                hit = video_by_sec[vid].get(sec)
            if not hit and text and vid in video_by_text:
                hit = video_by_text[vid].get(text)
            if not hit and text and vid in video_by_text:
                for k, v in video_by_text[vid].items():
                    if text in k or k in text:
                        hit = v
                        break

            search_id = (hit or {}).get("unique_id") or ""
            if hit and hit.get("sec_uid"):
                item["sec_uid"] = hit["sec_uid"]
            if search_id:
                item["unique_id"] = search_id
                item["user_id"] = search_id
                updated += 1
            else:
                skipped += 1

    data["updateTime"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    data.setdefault("logs", []).append(
        f"[searchable_ids] 更新可搜抖音号 {updated} 条，已有 {already} 条，未匹配 {skipped} 条 @ {data['updateTime']}"
    )
    print(f"[searchable] 更新 {updated} 条, 已有 {already} 条, 未匹配 {skipped} 条")

    if dry_run:
        return {"updated": updated, "already": already, "skipped": skipped, "dry_run": True}

    backup = path + ".bak." + datetime.now().strftime("%Y%m%d%H%M%S")
    shutil.copy2(path, backup)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"[searchable] 已备份: {backup}")
    print(f"[searchable] 已写入: {path}")
    return {"updated": updated, "already": already, "skipped": skipped, "backup": backup}


if __name__ == "__main__":
    dry = "--dry-run" in sys.argv
    if "--searchable" in sys.argv:
        make_searchable(dry_run=dry)
    else:
        fix_data(dry_run=dry)
