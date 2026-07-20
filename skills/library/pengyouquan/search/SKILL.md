---
name: PengyouquanSearch
description: 朋友圈搜索/采集 Skill — 关键词搜索采集
metadata:
  platform: pengyouquan
  capability: search
  task_type: search
  status: draft
---

# 朋友圈 · 搜索 / 采集 Skill

## 说明

朋友圈平台的搜索采集，通过本地浏览器在微信朋友圈中搜索关键词，采集相关用户信息。

## 执行方式

**仅支持本地浏览器**，不支持服务端浏览器。

```
ops.execute_search → 通过 CDP 连接本地 Chrome → 在微信朋友圈搜索 → 采集用户数据
```

## 配置

| 字段 | 说明 |
|------|------|
| keyword | 搜索关键词 |
| execution_count | 账号中心执行次数 |

## 前置条件

1. 本地 Chrome 已启动并登录微信
2. Chrome CDP 端口可用（默认 18800）
3. `config.runtime` 必须为 `local`

## 验收

- 搜索完成，日志显示采集条数
- 采集数据写入配置指定的输出路径
