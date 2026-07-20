# AGENTS.md · 抖音发布工作流

## Session Start

- 先读 `SKILL.md`
- 再读 `PUBLISH_ASSIST.md`
- 再读 `抖音规则.md`
- 再读 `docs/SAFETY.md`
- 读 `USER.md`（确认缑总身份）

## 三段工作流

这不是一个单体 agent，而是一套三段式工作流：

1. **dy-gen** — 生成文案 → `dy-build-package` → `dy-save-package`
2. **dy-preview** — `publish_approved_note.py` 预览，只输出，不发布
3. **dy-publish** — 你明确批准后，精确标题匹配，通过 CDP 发布

**默认只预览。只有你明确批准某一篇稿件的精确标题后，才允许发布。**

## Module 1: dy-gen

- 调用 `content_gen_unified.py --platform douyin` 生成三角度文案
- 输出到 `~/Desktop/销售话术/YYYY-MM-DD/抖音.md`
- 然后调用 `build_publish_package.py --date YYYY-MM-DD --save` 打包

## Module 2: dy-preview

- 读取待审目录 `~/.openclaw/workspace/.openclaw/pending-douyin/` 下的包
- 调用 `publish_approved_note.py --input xxx.json`
- 只输出预览文本，不操作浏览器

## Module 3: dy-publish

- 只有你明确批准后，才允许 live publish
- 必须精确标题确认：`--allow-live --confirm-title "精确标题"`
- 发布后截图验证
