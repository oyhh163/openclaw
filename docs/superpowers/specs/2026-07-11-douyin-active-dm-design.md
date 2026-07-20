# 抖音自有作品意向用户主动私信设计

## 1. 目标

在复用抖音账号现有 Chrome 的前提下，实现以下闭环：

1. 查看当前账号自己的公开作品。
2. 按指定作品、最近 N 个作品或全部公开作品采集评论。
3. 按业务项目识别高意向评论用户。
4. 生成私信草稿并进入人工审核列表。
5. 仅向审核通过的用户发送主动私信。
6. 对发送结果进行页面级确认，并执行全局去重、限频和风控熔断。

首版采用人工审核模式，不允许扫描后直接全自动发送。

## 2. 已验证的真实页面行为

### 2.1 浏览器与登录状态

- 抖音 Chrome 固定复用 CDP 端口 `9242`。
- Profile 固定为 `/root/.openclaw/chrome_data/douyin`。
- `www.douyin.com` 与 `creator.douyin.com` 共享当前登录态。
- 当前实现中的部分 CDP 函数固定选择 `/json` 返回的第一个 page。
- 长期运行的评论回复任务会周期性导航第一个 page，能误抢新建的 `www.douyin.com` 标签页。

因此，新功能不能继续依赖“第一个 page”，必须绑定精确 target。

### 2.2 自有作品

已验证的自身资料接口：

```text
/aweme/v1/web/user/profile/self/
```

已验证的自身作品接口：

```text
/aweme/v1/web/aweme/post/
```

作品接口返回 `aweme_id`、描述、发布时间、评论数、播放数等字段，并支持游标分页。

直接访问 `/user/self?showTab=post` 时主体区域可能不渲染。稳定流程是先从 `profile/self` 获取自身 `sec_uid`，再访问：

```text
https://www.douyin.com/user/{self_sec_uid}
```

### 2.3 评论

视频作品优先复用评论接口：

```text
/aweme/v1/web/comment/list/
```

图文作品会跳转到：

```text
https://www.douyin.com/note/{aweme_id}
```

实测图文作品调用旧参数 `item_type=0` 时接口返回成功但评论数组为空。图文作品需使用 DOM 降级路径：

1. 点击视频右侧、收藏图标上方的评论气泡。
2. 等待右侧“评论(N)”页签获得选中状态。
3. 从评论列表提取主评论。

当前实测结构：

- 评论主容器：`.dIlRe7ZV.xvIrNQth`
- 用户链接：`a.RZuwF26I`
- 用户链接路径：`/user/{sec_uid}`
- 评论正文位于同一主评论容器内

类名只能作为候选选择器，正式实现必须同时校验结构、可见性、用户链接和“回复”操作区，避免只依赖哈希类名。

### 2.4 主动私信

评论用户主页存在文字为“私信”的 `BUTTON`。点击后会打开站内会话面板，不改变用户主页 URL。

已验证输入框：

```text
DIV[contenteditable="true"].messageEditorinputArea
```

输入文字后，输入框右侧出现两个 SVG 控件：

1. 表情控件。
2. 圆形上箭头发送控件，React 属性中包含 `onClick`。

互关用户可以正常打开已有会话。非互关用户会显示：

```text
对方回复或关注你之前，只能发送一条文字消息。
```

因此，陌生人的首条消息不可自动重试，也不自动关注用户。

## 3. 范围

### 3.1 首版包含

- 抖音平台。
- 自己公开作品下的主评论用户。
- 三种作品范围：指定作品、最近 N 个、全部公开作品。
- 绑定业务项目和意向活动。
- 规则初筛与 AI 意向判断。
- AI 私信草稿。
- 人工审核、编辑、拒绝和批量批准。
- 已批准记录的后台发送。
- 每账号全局去重。
- 风控检测、截图、熔断和人工复核。

### 3.2 首版不包含

- 自动关注用户。
- 未审核直接发送。
- 点赞用户、粉丝列表或外部搜索结果的主动私信。
- 图片、视频、卡片等非文字首条消息。
- 绕过验证码、隐私限制或平台频控。
- 对 `uncertain` 状态自动重试。

## 4. 架构

### 4.1 两阶段任务

#### `active_dm_scan`

负责作品和评论采集、用户去重、意向识别和草稿生成。候选写入数据库后任务结束，不等待人工审核。

#### `active_dm_send`

仅读取已审核的 `approved` 记录，按账号额度和随机间隔逐条发送。

发送任务由审核页面创建，不在 HTTP 请求线程内长时间运行。

### 4.2 模块边界

新增以下模块：

```text
platforms/douyin/cdp_session.py
platforms/douyin/tasks/active_dm.py
platforms/douyin/active_dm_store.py
platforms/douyin/active_dm_strategy.py
platforms/douyin/active_dm_collector.py
platforms/douyin/active_dm_sender.py
centers/douyin-active-dm.html
```

职责如下：

| 模块 | 职责 |
|---|---|
| `cdp_session.py` | 精确 target、CDP 命令、操作租约、风险检测和截图 |
| `active_dm.py` | 扫描和发送任务入口、流程编排、任务日志 |
| `active_dm_store.py` | 候选、审核状态、发送记录、额度和全局去重 |
| `active_dm_strategy.py` | 加载项目词库、规则初筛、AI 判断和草稿生成 |
| `active_dm_collector.py` | 自身账号、作品范围、视频评论接口和图文评论 DOM 采集 |
| `active_dm_sender.py` | 用户主页、会话、编辑器、发送控件和结果确认 |
| `douyin-active-dm.html` | 候选审核和发送操作页面 |

已有 `passive_reply.py` 继续负责已有会话的被动回复，不承载主动触达流程。

### 4.3 CDP target 管理

target 按用途隔离：

- `creator`：`creator.douyin.com`
- `web`：`www.douyin.com`

每个会话保存 target ID 和 WebSocket URL。所有后续命令只发送到该 target。禁止每次调用重新选择第一个 page。

同一账号的页面导航和点击使用短时操作租约：

1. 每次导航、采集或发送前获取租约。
2. 一轮原子页面操作完成后立即释放。
3. 长期被动回复任务不能持有永久锁。
4. 获取超时后记录 `browser_busy`，本轮稍后重试。

现有抖音评论、回复评论、回复私信和发布代码需逐步接入同一 target 管理器，避免与主动私信互相抢页。

## 5. 业务策略

任务必须绑定现有 `intent_campaign`。策略从以下字段加载：

- `project_id`
- `vocab_id`
- `config_json`
- 项目业务说明和禁用词

平台层不硬编码社保、企业服务或中央空调等词。

判断流程：

1. 词库规则排除明确无意向、广告、纯表情和无意义内容。
2. 词库规则对咨询对象、需求、地区、价格、时效等信号评分。
3. AI 根据项目上下文输出结构化结果。
4. 仅高意向结果进入待审核列表。

AI 输出契约：

```json
{
  "is_intent": true,
  "intent_level": "high",
  "intent_score": 0.92,
  "intent_reason": "用户明确询问办理方式",
  "business_topic": "项目内业务主题",
  "draft": "结合评论上下文生成的首条私信"
}
```

输出解析失败时不生成可发送候选，记录 `strategy_parse_failed`。

## 6. 数据模型

继续使用 `centers/intent/intent.db`，新增独立表，不向通用 `intent_leads` 强塞发送状态。

### 6.1 `intent_outreach_candidates`

主要字段：

| 字段 | 说明 |
|---|---|
| `id` | 自增主键 |
| `platform` | 固定为 `douyin` |
| `owner_id` | 数据所属系统用户 |
| `account_id` | 发送账号 |
| `campaign_id` | 意向活动 |
| `project_id` | 业务项目 |
| `task_id` | 来源扫描任务 |
| `work_id` | `aweme_id` |
| `work_type` | `video` 或 `note` |
| `work_desc` | 作品描述快照 |
| `comment_id` | 评论 ID，可为空 |
| `comment_text` | 评论原文快照 |
| `sec_uid` | 评论用户唯一标识 |
| `nickname` | 用户昵称快照 |
| `relation_type` | `mutual`、`stranger` 或 `unknown` |
| `intent_score` | 意向分数 |
| `intent_reason` | 判断理由 |
| `draft` | 当前审核草稿 |
| `status` | 候选状态 |
| `attempt_count` | 发送尝试次数 |
| `last_error` | 最近错误 |
| `approved_at` | 审核通过时间 |
| `sent_at` | 确认发送时间 |
| `created_at`、`updated_at` | 时间字段 |

唯一约束：

```text
(owner_id, platform, account_id, sec_uid)
```

重复扫描时：

- `pending_review` 可更新评论快照、分数和草稿。
- `rejected` 保留人工结论，除非人工重新打开。
- `sent` 永久跳过。
- `sending` 和 `uncertain` 不允许扫描任务覆盖。

### 6.2 `intent_outreach_events`

记录审核、编辑、发送、失败、熔断和人工恢复事件，字段包含候选 ID、事件类型、详情 JSON、任务 ID 和时间。

该表用于审计，不作为当前状态来源。

## 7. 状态机

```text
pending_review -> approved -> sending -> sent
               -> rejected
approved       -> blocked
sending        -> failed
sending        -> uncertain
sending        -> blocked
failed         -> approved
rejected       -> pending_review 仅允许人工恢复
```

约束：

- `sent` 为终态。
- `failed` 只能由人工确认后退回 `approved`，禁止后台自动重试。
- `uncertain` 只能人工核实为 `sent` 或退回 `approved`。
- 陌生人从 `uncertain` 退回 `approved` 前必须人工确认首条消息未发出。
- 任何接口更新必须校验允许的状态迁移。

## 8. 扫描流程

### 8.1 作品范围

#### 指定作品

前端先读取当前账号作品列表，保存选择的 `aweme_id` 列表。

#### 最近 N 个

作品按发布时间倒序，读取前 N 个。N 的取值范围为 1-50。

#### 全部公开作品

按 `aweme/post` 游标分页，直到 `has_more=0`。每页之间加入短暂随机等待，并允许停止任务。

### 8.2 评论采集

1. 根据作品类型选择 API 或 DOM 路径。
2. 仅采集主评论用户。
3. 排除自身 `sec_uid`。
4. 对同一 `sec_uid` 在本轮内去重。
5. 查询数据库，全局排除已发送和处理中用户。
6. 保存评论与作品快照。

图文 DOM 路径的成功判据：

- 评论气泡外层节点存在。
- 点击后“评论(N)”页签出现选中类。
- 评论主区域存在用户链接和评论正文。
- 没有可见验证码或风险弹窗。

## 9. 审核页面

新增 `centers/douyin-active-dm.html`，采用工作型表格布局。

### 9.1 筛选和统计

- 状态
- 账号
- 业务项目
- 意向活动
- 创建时间
- 关键词搜索

统计项：待审核、已通过、发送中、已发送、失败、状态未知。

### 9.2 表格字段

- 勾选框
- 状态
- 账号与项目
- 作品和原文链接
- 评论用户和用户主页
- 评论原文
- 意向分数和理由
- 用户关系
- 可编辑私信草稿
- 最近错误
- 发送时间

### 9.3 操作

- 编辑草稿
- 通过
- 拒绝
- 批量通过
- 发送选中项
- 人工确认 `uncertain`

发送选中项只创建后台 `active_dm_send` 任务。

## 10. API

```text
GET   /api/douyin/active-dm/works
GET   /api/douyin/active-dm/candidates
GET   /api/douyin/active-dm/stats
PATCH /api/douyin/active-dm/candidates/{id}
POST  /api/douyin/active-dm/approve
POST  /api/douyin/active-dm/reject
POST  /api/douyin/active-dm/send
POST  /api/douyin/active-dm/resolve-uncertain
```

关键约束：

- 所有写接口校验账号、候选状态和草稿非空。
- 所有查询和写入按当前登录用户的 `owner_id` 隔离，并校验账号、活动和候选所有权。
- 批量接口返回逐条结果，不能用整体成功掩盖单条失败。
- `send` 返回创建的后台任务 ID。
- 作品接口只读取当前登录账号的作品。

## 11. 发送与确认

发送单条候选的步骤：

1. 获取账号浏览器操作租约。
2. 校验登录账号与任务账号一致。
3. 校验当日已确认发送数小于 3。
4. 再次检查候选未被其他任务处理。
5. 导航到 `https://www.douyin.com/user/{sec_uid}`。
6. 检查用户主页和“私信”按钮。
7. 打开会话并读取关系或陌生人提示。
8. 找到 `DIV[contenteditable=true].messageEditorinputArea`。
9. 使用 React 可识别的输入事件填入审核后的草稿。
10. 找到输入后出现的圆形上箭头发送控件。
11. 点击发送控件。
12. 确认会话中出现内容一致的新消息气泡。
13. 确认会话预览或时间更新。
14. 仅在第 12、13 步都成功后写入 `sent`。
15. 释放操作租约，随机等待 60-180 秒后处理下一条。

页面点击成功但消息气泡未确认时写入 `uncertain`，不自动重试。

## 12. 风控

默认配置：

- 每账号每天最多 3 个确认成功的主动私信用户。
- 每条间隔随机 60-180 秒。
- 只允许 10:00-22:00 发送。
- 同一账号和用户永久去重。
- 不自动关注。
- 不发送图片或链接卡片。

立即熔断条件：

- 可见验证码、滑块或拼图。
- 登录页面或登录失效。
- “操作频繁”“账号异常”“存在风险”等提示。
- 私信按钮不可用或对方隐私限制。
- 发送控件消失。
- 连续两个发送结果为 `uncertain`。
- CDP target 被关闭或账号身份不匹配。

熔断时：

1. 停止当前账号后续发送。
2. 保存截图和页面 URL。
3. 记录任务日志和候选事件。
4. 不重启 Chrome，不尝试绕过校验。

## 13. 功能验证

本项目不编写单元测试，不统计测试覆盖率。验证以服务器真实功能闭环为准。

### 13.1 模块检查

- 所有修改后的 Python 文件通过 `py_compile`。
- 新模块和任务执行器可以正常导入。
- SQLite 新表、索引和状态字段创建正确。
- 页面和 API 在鉴权后返回正常结果。

### 13.2 只读联调

- 三种作品范围得到正确作品集合。
- 图文和视频评论都能提取非本人用户的 `sec_uid`。
- 被动回复轮询期间，`creator` 与 `web` target 不互相导航。
- `dry_run` 扫描只生成候选，不打开私信会话，不发送消息。
- 风险检测使用当前真实页面检查验证码、频控和登录状态。

### 13.3 真实发送验收

1. 只运行扫描任务，确认候选和草稿。
2. 在审核页编辑并批准一个主人指定的测试用户。
3. 经主人确认私信原文后发送一条测试私信。
4. 在抖音页面确认真实消息气泡和会话预览更新。
5. 验证数据库为 `sent`，重复扫描不再入队。
6. 验证评论、回复评论、回复私信和发布任务仍可正常运行。
7. 模拟或实际遇到风险提示时，确认任务截图并熔断，不重复点击发送。

## 14. 上线顺序

1. 精确 target 管理和操作租约。
2. 数据表和状态机。
3. 自有作品与评论采集。
4. 业务策略和草稿生成。
5. 审核 API 与审核页面。
6. 单条发送和结果确认。
7. 真实账号单条验收。
8. 启用默认每日 3 人。

## 15. 验收标准

- 三种作品范围均能得到正确作品集合。
- 图文和视频评论均能提取非本人用户的 `sec_uid`。
- 候选与任务选择的业务项目一致。
- 未审核候选绝不发送。
- 已发送用户不会再次进入候选。
- 陌生人提示被识别并记录。
- 只有真实消息气泡出现后才标记成功。
- `uncertain` 不自动重试。
- 验证码或风险提示触发截图和熔断。
- 主动私信任务不抢占现有抖音任务的 CDP target。
