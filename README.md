> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 剧场助听设备预借召回

演出无障碍服务前台维护听辅设备可借台账，生成经场次与配件校验的预借候选单。无障碍前台在演出开始前查询颈环和听辅设备。系统按场次、可借数量、可选领取方式和电池工作时长生成候选。

## 快速运行

在工程根目录执行以下命令。Python 使用 3.11，运行只需要标准库。

```sh
PYTHONPATH=src python3 -m loop_lending demo
PYTHONPATH=src python3 -m loop_lending seed
PYTHONPATH=src python3 -m loop_lending request sample_data/request.json
PYTHONPATH=src python3 -m loop_lending routing-demo
PYTHONPATH=src python3 -m loop_lending plan sample_data/routing_scenarios/routing_scenario_1_main_hall.json
PYTHONPATH=src python3 -m unittest
```

`demo` 单次输出正常请求、增量变更、异常结果和回滚结果，使用临时目录。演示查询为 `neckloop`。前台停用配套包后，返回人工联系建议；库存可借数量没有被改写。

### 排期领机路由（M8）

长场观众的预借候选单额外结合演出排期与领机时间，在订单上给出**去哪领、能听完哪一段**：

- 电池可听时长沿用 M5 口径并先扣取机路程：`usable_minutes = battery_charge_pct * duration_charge_minutes / 100 - collection_walk_seconds / 60`；扣程后仍不少于正场时长的器材才可能入选。
- 领机时间预算为 `at + collection_walk_seconds(+ options.pickup_buffer_seconds) <= 开场 start_at`；绕去偏厅却赶不上开场的备机即使电量有加上演余量也不下单。
- `stop_sale`/停用、有效窗、区域、暂停与 `on_hand - reserved - quarantined < 需要件数` 等借用闸门优先于电量；任何一行不达标都按原因逐条掩码。
- 晚到排期记录按 `at <= received_at <= at(请求时刻)` 对齐；`encore.end_at` 为空表示加演结束时间未定，只按 `encore.horizon_seconds`（或发布设置 `encore_planning_seconds`，默认 1800 秒）承诺保守余量，并回显 `encore_end_known=false`。
- 有合格路线时 `state=preloan-offered`，`decision` 给出 `pickup_desk`、`receiver_locker`、`covered_segment`（`main` 或 `main-encore`）、`covered_until` 与到达/开场时间；无合格件时 `state=contact-front-desk` 并附 `handoff`，规划只读，`inventory` 为原样快照且 `inventory_reserved=false`。

自包含演练（内联器材与排期，不依赖数据库）：

```sh
PYTHONPATH=src python3 -m loop_lending routing-demo
```

三个场景分别是：紧开场时主大厅快机只保证正场（`routing_scenario_1_main_hall.json`）、开场时间充裕时偏厅加演备机中选（`routing_scenario_2_side_encore.json`）、停借与容量不足导致转人工（`routing_scenario_3_manual.json`）。对已 `seed` 的样例目录可运行 `PYTHONPATH=src python3 -m loop_lending plan sample_data/schedule_plan_request.json`。同一规划也可经 `POST /api/show/plan` 调用；在 `/api/receivers/reservable` 请求的 `options.schedule`（或请求顶层 `schedule`）中放入排期文档时，回执会附加 `schedule_plan`。

容器启动后可查看服务状态及当前发布版。

```sh
docker compose up -d --build
curl -sf http://127.0.0.1:18202/healthz
curl -sf http://127.0.0.1:18202/routes
curl -sf http://127.0.0.1:18202/api/receivers/reservable \
  -H 'Content-Type: application/json' --data-binary @sample_data/request.json
curl -sf http://127.0.0.1:18202/api/show/plan \
  -H 'Content-Type: application/json' --data-binary @sample_data/routing_scenarios/routing_scenario_1_main_hall.json
```

`seed`、`request`、`publish`、`rollback`、`health`、`routes`、`serve` 可通过 `python3 -m loop_lending --help` 查看。`--db` 指定持久化位置，默认 `var/catalog.json`。Compose 数据存放在命名卷中，重建服务容器后仍有效。支持具备 pytest 的环境直接执行 `pytest -q`。

## 使用说明

- [接口、数据和发布约定](docs/SPEC.md)
- [业务模块与边界操作](docs/DEPTH.md)
- [实际演练步骤](docs/OPERATIONS.md)
- [维护时的隐私与权限约定](docs/ACCESS.md)
