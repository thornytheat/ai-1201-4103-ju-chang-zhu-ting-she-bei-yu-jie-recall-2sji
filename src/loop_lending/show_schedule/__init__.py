"""Alias package for show-schedule coverage planning.

Canonical implementation: :mod:`loop_lending.show_routing`.
"""

import sys

from loop_lending.show_routing import contracts as _contracts
from loop_lending.show_routing import routing as _routing
from loop_lending.show_routing import schedule as _schedule
from loop_lending.show_routing import service as _service
from loop_lending.show_routing import (  # noqa: F401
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
    select_order,
)

service = _service
routing = _routing
schedule = _schedule
contracts = _contracts

for _name, _module in (('service', _service), ('routing', _routing),
                       ('schedule', _schedule), ('contracts', _contracts)):
    sys.modules[f'{__name__}.{_name}'] = _module

plan_show = plan_routing
plan_show_order = build_show_plan
resolve_schedule = parse_show_schedule

__all__ = [
    'service', 'routing', 'schedule', 'contracts',
    'plan_routing', 'plan_show', 'build_inline_plan', 'build_show_plan',
    'plan_show_order', 'parse_show_schedule', 'resolve_schedule',
    'parse_plan_body', 'edition_from_inline', 'evaluate_route', 'select_order',
    'rank_verdicts', 'decision_payload', 'proven_runtime_minutes',
    'PlanRequest', 'RouteFact', 'RouteVerdict', 'ShowPlan', 'ShowSchedule',
    'ShowSegment',
]
