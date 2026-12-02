"""剧场助听设备：排期领机路由（M8）。

结合演出排期（正场与可能加演）、取机路程、可借容量与扣程电池时长，
在预借候选单上给出唯一的领机地点与可听完的段落；无合格件时输出
人工交接建议，且不改动库存台账。

公开入口：

- :func:`plan_routing`：以内联器材记录 + 排期文档直接规划（测试/脚本）。
- :func:`build_inline_plan`：运行一个完整的自包含规划请求文档。
- :func:`build_show_plan`：接到已发布的 :class:`PersonalAudioKitEdition`。
- :class:`~loop_lending.show_routing.contracts.ShowSchedule` 等领域对象。
"""

from .contracts import (
    COVERAGE_MAIN,
    COVERAGE_MAIN_ENCORE,
    ENCORE_SEGMENT,
    MAIN_SEGMENT,
    PLAN_STATE_DECIDED,
    PLAN_STATE_MANUAL,
    ROUTING_RULES_REVISION,
    STATE_MANUAL,
    STATE_OFFERED,
    RouteFact,
    RouteVerdict,
    ShowPlan,
    ShowSchedule,
    ShowSegment,
)
from .routing import (
    decision_payload,
    evaluate_route,
    rank_verdicts,
    route_sort_key,
    select_order,
    proven_runtime_minutes,
)
from .schedule import parse_show_schedule
from .service import (
    PlanRequest,
    build_inline_plan,
    build_show_plan,
    edition_from_inline,
    parse_plan_body,
    plan_routing,
    routing_demo_directory,
)

__all__ = [
    'COVERAGE_MAIN', 'COVERAGE_MAIN_ENCORE', 'ENCORE_SEGMENT', 'MAIN_SEGMENT',
    'PLAN_STATE_DECIDED', 'PLAN_STATE_MANUAL', 'ROUTING_RULES_REVISION',
    'STATE_MANUAL', 'STATE_OFFERED', 'RouteFact', 'RouteVerdict', 'ShowPlan',
    'ShowSchedule', 'ShowSegment',
    'decision_payload', 'evaluate_route', 'rank_verdicts', 'route_sort_key',
    'select_order', 'proven_runtime_minutes',
    'parse_show_schedule',
    'PlanRequest', 'build_inline_plan', 'build_show_plan', 'edition_from_inline',
    'parse_plan_body', 'plan_routing', 'routing_demo_directory',
]

# 面向不同调用习惯的语义别名（同一实现，便于前台脚本与外部集成引用）。
decide_pickup = plan_routing
recommend_pickup_route = plan_routing
plan_show_order = build_show_plan
resolve_show_schedule = parse_show_schedule
