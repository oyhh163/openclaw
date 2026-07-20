---
name: vocab-optimize
description: 根据人工验证的意向客户数据，分析误报与漏判并优化业务词库
---

# 词库优化 Skill（vocab-optimize）

## 何时使用

- 用户已完成一批意向客户的**人工复核**（高意向确认、误报剔除）
- 需要将验证结果**导入**意向客户获取中心，并**分析 + 优化**关联词库
- 用户说「优化词库」「分析验证数据」「根据导入结果改 ban/high 词」

## 工作流

### 1. 收集验证数据

用户应提供 JSON（或通过中心页面导入），格式：

```json
{
  "records": [
    {
      "content": "评论或私信原文",
      "search_keyword": "采集时使用的搜索词",
      "score": 72,
      "human_label": "high",
      "reason": "明确询价，可跟进"
    },
    {
      "content": "已装好了不需要",
      "search_keyword": "中央空调 多少钱",
      "score": 68,
      "human_label": "reject",
      "reason": "已完成安装，误报"
    }
  ]
}
```

`human_label` 取值：

| 值 | 含义 |
|---|---|
| `high` | 确认高意向 |
| `medium` / `low` | 中低意向 |
| `reject` / `false_positive` / `误报` | 误报，应加入 ban 或降权 |

### 2. 导入

```http
POST /api/centers/intent/import?campaign_id={活动ID}
Content-Type: application/json

{ "records": [...], "note": "批次说明" }
```

活动与词库映射见 `centers/intent/campaigns.json`（`vocab_id` 字段）。

### 3. 分析（不写入词库）

```http
POST /api/centers/intent/vocab/optimize?import_id={导入ID}
Content-Type: application/json

{ "apply": false }
```

返回 `patch` 建议：

- `add_ban`：误报高频短语
- `add_high`：漏判高意向短语（系统分低但人工标 high）
- `add_search`：高转化搜索词

### 4. 应用（写入词库 JSON）

同上，`apply: true`。会更新 `centers/vocab/{vocab_id}.json`。

**注意**：应用前请让用户确认建议列表；重要业务词变更应保留版本记录。

## 实现位置

| 组件 | 路径 |
|------|------|
| 分析逻辑 | `centers/intent/vocab_optimizer.py` |
| 中心 API | `centers/server.py` → `_handle_intent_api` |
| 活动配置 | `centers/intent/campaigns.json` |
| 词库文件 | `centers/vocab/*.json` |
| 导入存档 | `centers/intent/imports/` |

## Agent 操作指引

1. 读取用户提供的验证 JSON 或 `centers/intent/imports/{import_id}.json`
2. 确认 `campaign_id` 与 `vocab_id`
3. 调用 optimize API（`apply=false`）展示建议
4. 与用户确认后，再 `apply=true` 或手动编辑 `centers/vocab/{vocab_id}.json`
5. 提醒用户重新跑采集任务验证 recall/precision

## 三个默认迁移活动

| 活动 ID | 词库 | 实时数据 |
|---------|------|----------|
| `camp_central_ac` | `central_ac` | `/实时数据.json` |
| `camp_social_security` | `social_security` | `/社保/实时数据.json` + 北京 |
| `camp_enterprise` | `enterprise` | `/企业/实时数据.json` |

## 页面入口

`http://<host>:8898/意向客户获取中心.html`
