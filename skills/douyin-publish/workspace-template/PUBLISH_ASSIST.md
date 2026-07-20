# PUBLISH_ASSIST.md

## 目的

把审核过的抖音候选稿打包成标准发布 JSON，并在你明确批准时执行精确 CDP 发布。

## 规则

- 默认只预览，不直接发布
- 只有你明确批准，才允许 live publish
- 必须精确标题确认（`--confirm-title` 精确匹配）
- 发布后截图验证发布页结果
- 发布记录保存在 `~/Desktop/销售话术/YYYY-MM-DD/抖音发布记录.json`
