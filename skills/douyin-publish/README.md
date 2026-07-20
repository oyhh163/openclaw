# 抖音发布 Skill

Review-first 抖音内容发布工作流 for OpenClaw。

三段式流程：

1. **dy-gen** — 调用 `content_gen_unified` 生成当天三角度文案
2. **dy-preview** — 预览三段文案，你确认发布哪篇
3. **dy-publish** — 通过 CDP 连接已登录 Chrome，自动发布到抖音创作者平台

**核心原则：预览 → 确认 → 发布**

## 依赖

- Chrome 监听 18800 或 9222 端口
- 已通过扫码登录 `creator.douyin.com`
- Python 3.8+，`requests`、`websockets` 库

## 用法

```bash
# 1. 生成文案
python3 -m skills.douyin-publish.workspace-template.scripts.gen_content --date 2026-05-27

# 2. 预览
python3 -m skills.douyin-publish.workspace-template.scripts.preview --date 2026-05-27

# 3. 发布（确认后）
python3 -m skills.douyin-publish.workspace-template.scripts.upload_and_publish \
  --date 2026-05-27 --type image --angle A
```

## 文件结构

```
skills/douyin-publish/
├── SKILL.md
├── README.md
├── _meta.json
├── agents/openai.yaml
├── docs/SAFETY.md
└── workspace-template/
    ├── AGENTS.md
    ├── PUBLISH_ASSIST.md
    ├── 抖音规则.md
    └── scripts/
        ├── gen_content.py
        ├── preview.py
        └── upload_and_publish.py
```
