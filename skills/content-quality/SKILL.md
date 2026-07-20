---
name: content-quality
description: 抖音高质量内容生成调度入口。基于客户词库和内容项目生成结构化变体，执行事实、数字、导流和脚本质量检查。用户提到高质量内容、抖音脚本、内容变体、内容评分或发布包时使用。
metadata:
  platform: douyin
  capability: content-generation
  skill_library_ref: skills/library/douyin/content-quality/SKILL.md
---

# 抖音高质量内容生成 · 调度入口

完整流程与安全边界见：

- [skills/library/douyin/content-quality/SKILL.md](../library/douyin/content-quality/SKILL.md)
- [规则参考](../library/douyin/content-quality/reference.md)

执行入口：

```bash
python3 platforms/content_gen_unified.py --platform douyin --project project.json
```

流程：`项目校验 → 素材路径判定 → 变体生成 → 确定性质量门 → 最多两轮重写 → JSON/Markdown 待审发布包`

默认停在人工审核，不自动发布。
