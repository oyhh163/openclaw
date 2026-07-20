---
name: douyin-content-quality
description: 基于客户真实资料生成抖音高质量短视频脚本、A/B/C 内容变体和待审发布包，并执行素材路由、无依据数字、虚假宣传、站外导流及脚本评分检查。用户要求生成或优化抖音内容、评审脚本、选择内容变体、输出发布包时使用。
metadata:
  platform: douyin
  capability: content-generation
  review_mode: single-reviewer
  status: implemented
---

# 抖音高质量内容生成

## 边界

- 当前只处理抖音 15–40 秒竖版短视频脚本。
- 只生成待审内容，不代表人工审核、成片审核或发布批准。
- 发布必须由 `content_reviewer` 完成单人复核后手动执行。
- 不调用小红书、朋友圈、公众号内容发布流程。

## 输入

优先使用内容项目 JSON：

```json
{
  "vocab_id": "central_ac",
  "product_name": "中央空调安装",
  "business_description": "西安本地中央空调安装，用户关心选型、预算与安装避坑",
  "industry": "暖通/家电/装修",
  "product_category": "本地生活",
  "supplement_requirements": "侧重西安本地",
  "conversion_goal": "咨询",
  "lead_target": 5,
  "customer_facts": ["客户已书面确认的事实"],
  "forbidden_expressions": [],
  "assets": []
}
```

必须有 `vocab_id`、`product_name` 和至少 10 个字的 `business_description`。具体数字只有出现在业务描述、补充要求或 `customer_facts` 中，才允许进入公开文案。

可选：传入**外部下游接口**完整返回体（含 `code` + `data`）到 `style_input`：

```json
{
  "style_input": {
    "code": 0,
    "data": {
      "strategy_id": "strategy_xxx",
      "content": {
        "recommended_styles": [{ "style": "对比测评", "trigger_pain_point": "发热", "tone": "理性+数据支撑" }],
        "template_library": {
          "tag_library": [{ "tag_name": "发热", "tag_type": "pain_point" }],
          "structure_templates": [{ "template_name": "...", "hook_type": "...", "body_type": "...", "ending_type": "..." }],
          "material_features": [{ "material_type": "视频" }],
          "expression_styles": [{ "style_name": "平铺直叙", "tone": "客观、清晰、简洁" }]
        }
      },
      "platform_template": {
        "content_type": "图文笔记",
        "title_rule": "18字以内",
        "cover_rule": "3:4竖图",
        "body_structure": "痛点引入 -> 产品推荐 -> 互动引导",
        "length": "300-800字"
      }
    }
  }
}
```

调试样例（模拟下游返回）：
- `debug_style_sample: "sample_local_service"`
- `debug_style_sample: "sample_home_appliance"`

## 执行

```bash
python3 platforms/content_gen_unified.py \
  --platform douyin \
  --project project.json
```

仅使用已有词库：

```bash
python3 platforms/content_gen_unified.py \
  --platform douyin \
  --vocab-id social_security
```

旧看板按钮未传内容项目时，读取 `OPENCLAW_CONTENT_VOCAB_ID`，默认 `social_security`。

## 工作流

1. 校验内容项目，不允许缺失业务描述。
2. 执行 `asset_availability_check`：
   - 可用授权实拍 ≥3 项且覆盖 ≥50%：Path A，启用变体 C。
   - 有授权素材但不足：Path C，变体 C 降级且不生成真实案例型脚本。
   - 无可用素材：Path B，禁用变体 C。
3. 生成 A/B，素材充足时额外生成 C；每个变体生成 6 个标题。
4. 执行确定性质量门：
   - 无客户资料支撑的数字直接阻断。
   - 虚假/绝对化宣传直接阻断。
   - 微信、QQ、手机号、二维码、外链直接阻断。
   - 检查 150–300 字、15 字短句、开头钩子、痛点卖点、CTA 和标签。
5. 未触发一票否决且低于 80 分时，最多自动重写 2 轮。
6. 输出 `抖音.md` 和 `抖音.json`。
7. 默认继续生成 **9:16 封面 + 图文卡片**；若本机已安装 `ffmpeg` 且 MiniMax TTS 可用，还会合成 **预览 MP4**（图片轮播 + 配音 + 字幕）。
8. 由 `content_reviewer` 先选变体，再只为该变体选 1 个主标题和 2 个备用标题。

## 媒体生成

接口/CLI 默认 `render_media=true`，可通过 `media_mode` 控制：

| 模式 | 产出 |
|------|------|
| `cover_only` | 仅封面 JPG |
| `note_cards` | 封面 + 多张图文卡片 JPG |
| `auto` | 图文卡片；有 ffmpeg 时再合成预览视频 |
| `video` | 图文 + MiniMax 配音 + 预览 MP4（需 ffmpeg） |

输出目录示例：

```text
~/Desktop/销售话术/{YYYY-MM-DD}/media/{content_id}/
├── cover.jpg
├── note_01.jpg
├── narration.mp3      # video/auto 模式
├── subtitles.srt
└── preview.mp4
```

## 质量门

脚本评分为 100 分：

- 信息准确性：25
- 痛点与卖点匹配：20
- 完播潜力：20
- 互动引导：15
- 合规安全：10
- 平台适配：10

达到 80 分只表示可以进入人工复核。触发一票否决时不得自动绕过或把事实问题改写成模糊承诺。

## 输出与兼容

输出目录默认为：

```text
~/Desktop/销售话术/{YYYY-MM-DD}/
├── 抖音.md
└── 抖音.json
```

`抖音.md` 保留 `### A/B/C`、标题、正文和封面提示词结构，兼容现有内容预览与角度解析。`抖音.json` 保存素材路径、候选标题、评分、状态、人工审核和发布反馈字段。

## 禁止

- 不得把 AI 推断写成客户事实。
- 不得虚构价格、比例、时效、销量、人数、案例或资质。
- 不得在 Path B 中生成或暗示客户真实案例/真实完工画面。
- 不得自动填写 `selected_variant_id` 或冒充人工审核记录。
- 不得因为 AI 评分通过就发布。
- 不得启用发布自动重试。

## 代码位置

- `centers/content_quality/models.py`：输入与素材路由
- `centers/content_quality/quality.py`：确定性质量门
- `centers/content_quality/pipeline.py`：结构化生成、重写与输出
- `platforms/content_gen_unified.py`：CLI 兼容入口

详细规则见 [reference.md](reference.md)。
