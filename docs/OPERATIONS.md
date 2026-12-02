# 剧场助听设备预借召回运行演练

当演出无障碍服务前台验证一次变更时，先用命令行运行 `PYTHONPATH=src python3 -m loop_lending demo`，核对初始回执和异常回执的 `release` 与 `state`。正常请求为 `neckloop`。前台停用配套包后，返回人工联系建议；库存可借数量没有被改写。

随后启动容器并调用 `/api/receivers/reservable`。用样例请求确认当前版本和 `receiver_locker`，再用管理员凭据发布 `sample_data/amendment.json`。正常场景返回 `preloan-offered`。样例事故后预期状态为 `contact-front-desk`，恢复请求预期为 `preloan-offered`。

完成时，检查正常与事故状态的原因和观测版本都能对账。重新启动同一数据目录，确认服务继续读取最后版本。遇到 409 时先读取 `/healthz`，审查操作的版本与标识再决定重试。

## 排期领机演练（M8）

先执行 `PYTHONPATH=src python3 -m loop_lending routing-demo`，核对三个自包含场景的订单：紧开场时 `routing_scenario_1_main_hall.json` 中主大厅 `main-hall-a` 中选、`covered_segment=main`，偏厅 `side-hall-b` 虽有加上演余量但带 `misses-opening`；`routing_scenario_2_side_encore.json` 把开场提前量放宽后改为 `side-hall-b` 中选、`covered_segment=main-encore`，且 `encore_end_known=false`、`covered_until` 只到正场结束加规划余量；`routing_scenario_3_manual.json` 全部器材停借或容量为零时返回 `contact-front-desk` 与中文 `handoff`，`inventory` 数值不变。

对已 `seed sample_data/field_catalog.json` 的默认目录执行 `PYTHONPATH=src python3 -m loop_lending plan sample_data/schedule_plan_request.json`，应得到 `loop-clip-b`（`support-desk`）覆盖 `main-encore`，而 `loop-booth-c` 因 315 秒路程使到达时间晚于开场 15 秒被记 `misses-opening`，`loop-desk-a` 以 169.7 扣程分钟只覆盖正场。服务运行时可用 `POST /api/show/plan` 提交任一 `sample_data/routing_scenarios/*.json` 复核。
