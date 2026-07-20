---
name: douyin-publish
description: "Review-first 抖音内容发布工作流。生成文案→审核确认→CDP 自动发布到抖音创作者平台。即使内容生成成功，默认也只预览，等你明确批准后才发布。"
---

# 抖音发布 Skill

Use this skill when the goal is to run a Douyin content workflow: generate copy, build publish packages, preview for review, exact-title approval, and CDP-publish to `creator.douyin.com`.

This skill is for:

- daily Douyin content ops
- review-first publish flow
- exact-title approval before publish
- memory + cron driven content ops

## What To Read

Start with:

- `workspace-template/AGENTS.md`
- `workspace-template/PUBLISH_ASSIST.md`
- `workspace-template/抖音规则.md`
- `docs/SAFETY.md`

## Workflow

Follow this order:

1. `dy-gen` — 生成当日三角度文案（调用 content_gen）
2. `dy-build-package` — 把文案打包成 JSON 发布包
3. `dy-save-package` — 保存发布包到待审队列
4. `dy-publish-approved` — 预览 → 确认标题 → CDP 发布

Default mode is review-first, not auto-publish.

## Bundled Scripts

Use these scripts instead of rewriting them:

- `workspace-template/scripts/build_publish_package.py`
- `workspace-template/scripts/save_publish_package.py`
- `workspace-template/scripts/publish_approved_note.py`

## 完整流程示例

```bash
# 1. 生成文案（content_gen 统一脚本）
OPENCLAW_CONTENT_OUTPUT=~/Desktop/销售话术 \
  python3 platforms/content_gen_unified.py --platform douyin

# 2. 打包并保存到待审队列
python3 -m skills.douyin-publish.workspace-template.scripts.build_publish_package \
  --date 2026-05-27 --save

# 3. 预览待发布的包
python3 -m skills.douyin-publish.workspace-template.scripts.publish_approved_note \
  --input ~/.openclaw/workspace/.openclaw/pending-douyin/20260527-...json

# 4. 确认后发布（精确标题匹配）
python3 -m skills.douyin-publish.workspace-template.scripts.publish_approved_note \
  --input ~/.openclaw/workspace/.openclaw/pending-douyin/20260527-...json \
  --allow-live --confirm-title "断缴3个月，他看病花了20万"
```

## 前置条件

- Chrome 已启动（端口 18800 或 9222），虚拟桌面 :99
- 你先扫码登录 `creator.douyin.com`（一次登录，cookies 保持会话）
- Chrome 标签页里有 `creator.douyin.com` 页面

## Important Safety Rules

- Do not publish without explicit user approval.
- Require exact-title confirmation before publish.
- Treat deletion as a separate high-risk action.
- Validate publish success by screenshot + status record.
- On risk control (redirect/verification code), pause immediately.
