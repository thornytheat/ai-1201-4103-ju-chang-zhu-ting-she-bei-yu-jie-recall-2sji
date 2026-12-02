"""Compatibility alias for :mod:`loop_lending.show_routing`.

The schedule-aware pickup routing capability is implemented in
``loop_lending.show_routing``; this module re-exports the same public API
under the shorter planner-style name used by operational scripts.
"""

from .show_routing import (  # noqa: F401
    COVERAGE_MAIN,
    COVERAGE_MAIN_ENCORE,
    ENCORE_SEGMENT,
    MAIN_SEGMENT,
    PLAN_STATE_DECIDED,
    PLAN_STATE_MANUAL,
    ROUTING_RULES_REVISION,
    STATE_MANUAL,
    STATE_OFFERED,
    PlanRequest,
    RouteFact,
    RouteVerdict,
    ShowPlan,
    ShowSchedule,
    ShowSegment,
    build_inline_plan,
    build_show_plan,
    decision_payload,
    edition_from_inline,
    evaluate_route,
    parse_plan_body,
    parse_show_schedule,
    plan_routing,
    proven_runtime_minutes,
    rank_verdicts,
    route_sort_key,
    routing_demo_directory,
    select_order,
)
from .show_routing.service import plan_routing as plan_schedule
from .show_routing.service import build_inline_plan as build_route_plan
from .show_routing.service import build_show_plan as decide_route

__all__ = [
    'plan_routing', 'plan_schedule', 'build_inline_plan', 'build_route_plan',
    'build_show_plan', 'decide_route', 'parse_show_schedule', 'parse_plan_body',
    'edition_from_inline', 'evaluate_route', 'select_order', 'rank_verdicts',
    'route_sort_key', 'decision_payload', 'proven_runtime_minutes',
    'PlanRequest', 'RouteFact', 'RouteVerdict', 'ShowPlan', 'ShowSchedule',
    'ShowSegment', 'routing_demo_directory',
    'COVERAGE_MAIN', 'COVERAGE_MAIN_ENCORE', 'MAIN_SEGMENT', 'ENCORE_SEGMENT',
    'STATE_OFFERED', 'STATE_MANUAL', 'PLAN_STATE_DECIDED', 'PLAN_STATE_MANUAL',
    'ROUTING_RULES_REVISION',
]
