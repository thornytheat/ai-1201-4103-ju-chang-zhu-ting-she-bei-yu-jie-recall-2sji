# 剧场助听设备预借召回业务模块和回归

- 领域为 AI/ML - 搜索与推荐。
- 演出无障碍服务前台由听辅设备可借台账生成经场次与配件校验的预借候选单。
- 状态路径为 器材批次 → 双路召回 → 锁单和停用 → 电池状态 → 预借候选 → 排期领机路由。

## 功能模块

| 模块 | 工作内容 | 入口 | 核心文件 | 测试 |
| --- | --- | --- | --- | --- |
| M1 器材变更簿 | 器材变更簿 | `/api/receivers/reservable` | `src/loop_lending/receiver_movements/contracts.py` `src/loop_lending/receiver_movements/index_storage.py` `src/loop_lending/receiver_movements/service.py` | `tests/test_receiver_movements.py` |
| M2 预借规格 | 预借规格 | `/api/receivers/reservable` | `src/loop_lending/pickup_intake/contracts.py` `src/loop_lending/pickup_intake/formulation.py` `src/loop_lending/pickup_intake/service.py` | `tests/test_pickup_intake.py` |
| M3 场务双路召回 | 场务双路召回 | `/api/receivers/reservable` | `src/loop_lending/kit_channels/contracts.py` `src/loop_lending/kit_channels/matching.py` `src/loop_lending/kit_channels/service.py` | `tests/test_kit_channels.py` |
| M4 可借与停用核验 | 可借与停用核验 | `/api/receivers/reservable` | `src/loop_lending/borrowing_limits/contracts.py` `src/loop_lending/borrowing_limits/conditions.py` `src/loop_lending/borrowing_limits/service.py` | `tests/test_borrowing_limits.py` |
| M5 电池与周转特征 | 电池与周转特征 | `/api/receivers/reservable` | `src/loop_lending/battery_readiness/contracts.py` `src/loop_lending/battery_readiness/observations.py` `src/loop_lending/battery_readiness/service.py` | `tests/test_battery_readiness.py` |
| M6 大厅优先安排 | 大厅优先安排 | `/api/receivers/reservable` | `src/loop_lending/foyer_queue/contracts.py` `src/loop_lending/foyer_queue/selection.py` `src/loop_lending/foyer_queue/service.py` | `tests/test_foyer_queue.py` |
| M7 预借回执 | 预借回执 | `/api/receivers/reservable` | `src/loop_lending/loan_ticket/contracts.py` `src/loop_lending/loan_ticket/receipt.py` `src/loop_lending/loan_ticket/service.py` | `tests/test_loan_ticket.py` |
| M8 排期领机路由 | 结合排期与领机时间决定订单领取点和可听段落 | `/api/show/plan`、`/api/receivers/reservable` 的 `options.schedule`、`python -m loop_lending plan`、`python -m loop_lending routing-demo` | `src/loop_lending/show_routing/contracts.py` `src/loop_lending/show_routing/schedule.py` `src/loop_lending/show_routing/routing.py` `src/loop_lending/show_routing/service.py` | `tests/test_show_routing.py` |

## 边界条件与证据

| 类型 | 触发 | 影响 | 处理 | 处理位置 | 测试 |
| --- | --- | --- | --- | --- | --- |
| TRAP-54 | 发布版本与倒排错配 | 变更后历史版误用新倒排 | 按历史版本读取索引并验证回滚 | `src/loop_lending/receiver_movements/index_storage.py` | `tests/test_receiver_movements.py::TestReleaseLedger::test_release_restores_previous_postings` |
| TRAP-45 | Unicode 展开偏移 | 用归一化字符位置切原文 | 保留原始字符区间 | `src/loop_lending/pickup_intake/formulation.py` | `tests/test_pickup_intake.py::TestQueryIntake::test_offsets_point_back_to_original_input` |
| TRAP-53 | 批次内输入顺序变化 | 同一个检索被同批其他记录影响 | 按独立查询评分并确定性打破并列 | `src/loop_lending/kit_channels/matching.py` | `tests/test_kit_channels.py::TestRetrieval::test_permuting_visible_records_keeps_same_order` |
| TRAP-44 | 异常行污染候选 | 无效时钟越过资格筛选 | 逐条掩码和记录原因 | `src/loop_lending/borrowing_limits/conditions.py` | `tests/test_borrowing_limits.py::TestEligibility::test_malformed_dates_are_masked_independently` |
| TRAP-42 | 观察数据发生在请求以后 | 未来记录抬高线上值 | 观测和接收时间同时对齐 | `src/loop_lending/battery_readiness/observations.py` | `tests/test_battery_readiness.py::TestOperationalSignals::test_invalid_source_clock_is_excluded` |
| TRAP-32 | 无效排序数值 | NaN 破坏顺序和 JSON | 在排序前拦截非有限值 | `src/loop_lending/foyer_queue/selection.py` | `tests/test_foyer_queue.py::TestLiveSelection::test_irrelevant_numeric_outlier_does_not_propagate` |
| TRAP-19 | 异常发布中的业务前置条件 | 按正常流程继续下发项目 | 输出领域兜底或对应经核验的备用估算 | `src/loop_lending/loan_ticket/receipt.py` | `tests/test_loan_ticket.py::TestIssuedResult::test_malformed_input_yields_an_auditable_fallback` |
| TRAP-61 | 加演结束时间未定 | 把未知结束当作无限时长或直接承诺全场 | 只按 `horizon_seconds`/`encore_planning_seconds` 给出保守覆盖边界并回显 `encore_end_known=false` | `src/loop_lending/show_routing/schedule.py` `src/loop_lending/show_routing/routing.py` | `tests/test_show_routing.py::TestScheduleNormalization::test_unknown_encore_end_uses_bounded_horizon` |
| TRAP-62 | 偏厅备机电量有余量但绕路超时 | 只看电量把远路备机写进订单 | 领机时间 `now+walk+buffer<=开场` 为硬闸门，失败记 `misses-opening`，电量覆盖仅作 `runtime_coverage` 证据 | `src/loop_lending/show_routing/routing.py` | `tests/test_show_routing.py::TestRouteDecisionMatrix::test_tight_window_picks_fast_main_hall_for_main_segment` |
| TRAP-63 | 停借或容量不足但电量满格 | 被电池分数抬高后仍下发 | 借用闸门先于电量/路程，canonical 原因码直接决定不可下单 | `src/loop_lending/show_routing/service.py` | `tests/test_show_routing.py::TestRouteDecisionMatrix::test_stopped_device_is_refused_even_with_full_battery` |
| TRAP-64 | 晚到排期记录时钟越界 | 请求后到达的加演记录改写排期 | 排期记录与观测同样按 `at<=received_at<=now` 对齐，越界计数并掩码 | `src/loop_lending/show_routing/schedule.py` | `tests/test_show_routing.py::TestScheduleNormalization::test_future_schedule_record_is_masked_and_late_record_kept` |
| TRAP-65 | 规划结果被误当作锁单 | 规划后扣减库存或推进发布版本 | 规划全程只读，回读库存快照并标注 `inventory_reserved=false`；无合格件走 `contact-front-desk` 人工交接 | `src/loop_lending/show_routing/service.py` | `tests/test_show_routing.py::TestCatalogIntegration::test_seed_catalog_picks_reachable_encore_route` |
