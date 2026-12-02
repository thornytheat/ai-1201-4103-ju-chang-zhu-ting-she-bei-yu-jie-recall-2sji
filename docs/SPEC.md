# 剧场助听设备预借召回接口与数据

文本和配件标签按名次合并，窗口只使用请求前接收的电池观测。

## 请求与回复

`POST /api/receivers/reservable` 传入 `query`、整数 Unix 秒 `at`、可选 `request_id`、`limit`、`revision`、`previous` 和 `options`。`venue` 选择查询区，示例用 `studio`。`options.receiver_pickup_need` 可加边界条件。`receiver_standard_filter` 只能选择发布配置登记的来源。完整可运行请求在 `sample_data/request.json`。

输出结果包含判定时刻、发布版、当前生效版、状态、候选脱落原因与结果凭据。每个 `receiver_locker` 都指向明确的行版本。业务测量字段可随记录携带 `battery_charge_pct`、`duration_charge_minutes`、`assistive_channel_count`、`collection_walk_seconds`。额外计算值 `usable_minutes` 的单位是 `minutes`，并注明规则版本和参与计算的观察批次。

搜索尽量使用发布版与请求时刻确定的输入。相同请求标识携带不同内容或跨当前版本重放时返回 409。分页游标随目录版本失效。问答引用以 Unicode 字符位置切取原文。

## 排期领机路由（M8）

`POST /api/show/plan` 接受与查询相同的请求外壳（`query`、整数 Unix 秒 `at`、可选 `request_id`、`limit`、`revision`、`options`），并在顶层或 `options` 内携带 `schedule`；也支持请求体内联 `records` 与 `settings` 的自包含场景（不读取持久化目录）。排期文档含 `main_show`（`start_at` 与 `end_at` 或 `duration_seconds`）和可选 `encore`（`status` 为 `possible/confirmed/pending/cancelled`，`end_at` 可为 `null`，此时以 `horizon_seconds` 或发布设置 `encore_planning_seconds` 作为保守余量）。`schedule.records` 按 `at <= received_at <= at(请求时刻)` 对齐。

规划对每个召回行先过 M4 借用闸门（停借、容量 `on_hand-reserved-quarantined` 不足等），再用 M5 扣程口径计算 `usable_minutes`，并核对领机时间 `at + collection_walk_seconds + pickup_buffer_seconds <= main_show.start_at`。输出 `state`（`preloan-offered` 或 `contact-front-desk`）、`decision`（`pickup_desk`/`receiver_locker`/`covered_segment` 为 `main` 或 `main-encore`/`covered_until`/到达与开场时间）、全量 `candidates` 与 `qualified_candidates`（含逐行 `reasons`）、`schedule` 归一化回声、`handoff`、只读 `inventory` 快照与 `receipt`。规划不发布、不预留、不改写库存。`/api/receivers/reservable` 请求在 `options.schedule`（或顶层 `schedule`）携带排期时，回执额外包含同构的 `schedule_plan`。CLI 入口为 `python -m loop_lending plan <json>`（`route`/`show-plan`/`schedule-plan` 为别名）与 `python -m loop_lending routing-demo`。

## 发布与查询状态

持久化采用加锁、写入临时文件并同步后原子替换的 JSON。`base` 控制预期版本，`operation_id` 使写入可重试。`upsert` 写入完整行，`remove` 从目录中撤下，`ban` 是不可由回滚恢复的撤销。`settings` 是合并进版本配置的完整顶层字段集合。普通有效窗口统一使用左闭右开区间。`POST /api/rollbacks` 需要 `base`、`to` 与 `operation_id`，回滚生成新版本。

`GET /healthz` 返回就绪状态和版本。`GET /routes` 返回已启用接口。读取请求须用 `application/json`，变更通过环境变量配置的操作员凭据授权。成功为 200，校验错误包含 `error` 与 `message`，过期游标和状态冲突为 409。
