"""内容生成与平台发表任务双向关联。"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime
from typing import Any, Dict, List, Optional

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
CONTENT_LOG_FILE = os.path.join(WORKSPACE, "centers", "content_log.json")
LINKS_FILE = os.path.join(WORKSPACE, "centers", "content_publish_links.json")


def _load_json(path: str, default: Any) -> Any:
    try:
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        pass
    return default


def _save_json(path: str, data: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_links() -> List[dict]:
    data = _load_json(LINKS_FILE, {"links": []})
    if isinstance(data, list):
        return data
    return data.get("links") or []


def save_links(links: List[dict]) -> None:
    _save_json(LINKS_FILE, {"links": links, "updated_at": datetime.now().isoformat()})


def load_content_log() -> List[dict]:
    return _load_json(CONTENT_LOG_FILE, [])


def save_content_log(records: List[dict]) -> None:
    _save_json(CONTENT_LOG_FILE, records)


def find_content_gen_id_for_md(platform: str, md_path: str) -> Optional[str]:
    """从 content_log 中按平台与日期/输出文件匹配 content_gen_id。"""
    if not md_path:
        return None

    abs_md = os.path.abspath(os.path.expanduser(md_path))
    base_name = os.path.basename(abs_md)
    date_dir = os.path.basename(os.path.dirname(abs_md))

    from centers.content_paths import _normalize_date, date_from_content_gen_id

    norm_dir = _normalize_date(date_dir) or date_dir

    for rec in load_content_log():
        if rec.get("platform") != platform:
            continue
        gen_id = rec.get("id")
        if not gen_id:
            continue
        gen_date = date_from_content_gen_id(gen_id)
        if gen_date and gen_date == norm_dir:
            return gen_id

        files = rec.get("output_files") or []
        for f in files:
            fp = f if isinstance(f, str) else (f.get("path") or f.get("name") or "")
            if fp and base_name in str(fp):
                if gen_date == norm_dir or not gen_date:
                    return gen_id
    return None


def ensure_content_log_entry(
    platform: str,
    *,
    content_gen_id: Optional[str] = None,
    source_md: Optional[str] = None,
    trigger: str = "publish",
) -> str:
    """确保 content_log 中有记录，返回 content_gen_id。"""
    records = load_content_log()
    if content_gen_id:
        for rec in records:
            if rec.get("id") == content_gen_id:
                return content_gen_id

    if not content_gen_id:
        content_gen_id = f"{platform}_{time.strftime('%Y%m%d%H%M%S')}"

    output_files: List[str] = []
    if source_md and os.path.isfile(source_md):
        output_files = [os.path.abspath(source_md)]

    entry = {
        "id": content_gen_id,
        "platform": platform,
        "trigger_time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "status": "completed",
        "script": trigger,
        "output_files": output_files,
        "summary": f"由发表任务关联 ({trigger})",
    }
    records.insert(0, entry)
    save_content_log(records)
    return content_gen_id


def link_publish(
    content_gen_id: str,
    platform: str,
    account_id: str,
    task_id: str,
    *,
    source_md: Optional[str] = None,
    content_angle: Optional[str] = None,
    task_name: Optional[str] = None,
    account_name: Optional[str] = None,
) -> dict:
    """注册发表任务与内容生成的关联。"""
    links = load_links()
    now = datetime.now().isoformat()
    publish_entry = {
        "platform": platform,
        "account_id": account_id,
        "task_id": task_id,
        "task_name": task_name or task_id,
        "account_name": account_name or account_id,
        "content_angle": content_angle,
        "linked_at": now,
    }

    found = None
    for item in links:
        if item.get("content_gen_id") == content_gen_id:
            found = item
            break

    if not found:
        from centers.content_paths import date_from_content_gen_id

        found = {
            "content_gen_id": content_gen_id,
            "platform": platform,
            "content_date": date_from_content_gen_id(content_gen_id),
            "source_md": source_md,
            "publish_tasks": [],
            "updated_at": now,
        }
        links.insert(0, found)

    pts = [
        p
        for p in (found.get("publish_tasks") or [])
        if (p.get("platform"), p.get("account_id"), p.get("task_id"))
        != (platform, account_id, task_id)
    ]
    pts.append(publish_entry)
    found["publish_tasks"] = pts
    if source_md:
        found["source_md"] = source_md
    found["updated_at"] = now
    save_links(links)

    records = load_content_log()
    for rec in records:
        if rec.get("id") == content_gen_id:
            rec["publish_tasks"] = pts
            if source_md:
                rec["source_md"] = source_md
            break
    save_content_log(records)
    return found


def get_link_for_publish(platform: str, account_id: str, task_id: str) -> Optional[dict]:
    """查询发表任务关联的内容生成信息。"""
    for item in load_links():
        for pt in item.get("publish_tasks") or []:
            if (
                pt.get("platform") == platform
                and pt.get("account_id") == account_id
                and pt.get("task_id") == task_id
            ):
                return {
                    "content_gen_id": item.get("content_gen_id"),
                    "content_date": item.get("content_date"),
                    "source_md": item.get("source_md"),
                    "content_angle": pt.get("content_angle"),
                    "publish_task": pt,
                }
    return None


def get_link_for_content(content_gen_id: str) -> Optional[dict]:
    for item in load_links():
        if item.get("content_gen_id") == content_gen_id:
            return item
    for rec in load_content_log():
        if rec.get("id") == content_gen_id:
            return {
                "content_gen_id": content_gen_id,
                "platform": rec.get("platform"),
                "content_date": None,
                "source_md": rec.get("source_md"),
                "publish_tasks": rec.get("publish_tasks") or [],
            }
    return None


def list_links_by_content_id() -> Dict[str, dict]:
    """返回 { content_gen_id: link_item } 映射。"""
    result: Dict[str, dict] = {}
    for item in load_links():
        cid = item.get("content_gen_id")
        if cid:
            result[cid] = item
    return result


def persist_publish_content_link(ctx: dict, bundle: dict) -> Optional[str]:
    """发表流程中写入任务 config 并注册关联。"""
    platform = ctx.get("platform")
    account_id = ctx.get("account_id")
    task_id = ctx.get("task_id")
    if not platform:
        return None

    cfg = dict(ctx.get("config") or {})
    source_md = bundle.get("source_md")
    angle = bundle.get("content_angle") or cfg.get("content_angle")

    content_gen_id = cfg.get("content_gen_id")
    if not content_gen_id and source_md:
        content_gen_id = find_content_gen_id_for_md(platform, source_md)
    if not content_gen_id:
        content_gen_id = ensure_content_log_entry(
            platform, source_md=source_md, trigger="publish_auto"
        )

    if platform and account_id and task_id:
        try:
            from centers.accounts.center import get_account_center

            ac = get_account_center()
            ac.ensure_platform(platform)
            aid = ac._resolve_account_id(platform, account_id) or account_id
            task = (
                ac._states.get(platform, {})
                .get("accounts", {})
                .get(aid, {})
                .get("tasks", {})
                .get(task_id)
            )
            task_name = (task or {}).get("name") or task_id
            ac.update_task_config(
                platform,
                account_id,
                task_id,
                {
                    "content_gen_id": content_gen_id,
                    "content_source_md": source_md,
                    "content_angle": angle,
                    "content_linked_at": datetime.now().isoformat(),
                },
            )
            link_publish(
                content_gen_id,
                platform,
                aid,
                task_id,
                source_md=source_md,
                content_angle=angle,
                task_name=task_name,
                account_name=aid,
            )
        except Exception as e:
            print(f"[content_publish_link] persist failed: {e}")

    return content_gen_id
