"""Alias package for the schedule pickup routing module.

Canonical implementation lives in :mod:`loop_lending.show_routing`; this
package exposes the same ``service`` / ``routing`` / ``schedule`` /
``contracts`` submodules so integrations written against the
``schedule_routing`` naming can import them unchanged.
"""

import sys

from loop_lending.show_routing import contracts as _contracts
from loop_lending.show_routing import routing as _routing
from loop_lending.show_routing import schedule as _schedule
from loop_lending.show_routing import service as _service
from loop_lending.show_routing import (  # noqa: F401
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

service = _service
routing = _routing
schedule = _schedule
contracts = _contracts

for _name, _module in (('service', _service), ('routing', _routing),
                       ('schedule', _schedule), ('contracts', _contracts)):
    sys.modules[f'{__name__}.{_name}'] = _module

plan_schedule = parse_show_schedule
decide_pickup = plan_routing
recommend_pickup = plan_routing

__all__ = [
    'service', 'routing', 'schedule', 'contracts',
    'plan_routing', 'plan_schedule', 'decide_pickup', 'recommend_pickup',
    'build_inline_plan', 'build_show_plan', 'parse_show_schedule', 'parse_plan_body',
    'edition_from_inline', 'evaluate_route', 'select_order', 'rank_verdicts',
    'route_sort_key', 'decision_payload', 'proven_runtime_minutes',
    'PlanRequest', 'RouteFact', 'RouteVerdict', 'ShowPlan', 'ShowSchedule',
    'ShowSegment', 'routing_demo_directory',
    'COVERAGE_MAIN', 'COVERAGE_MAIN_ENCORE', 'MAIN_SEGMENT', 'ENCORE_SEGMENT',
    'STATE_OFFERED', 'STATE_MANUAL', 'PLAN_STATE_DECIDED', 'PLAN_STATE_MANUAL',
    'ROUTING_RULES_REVISION',
]
