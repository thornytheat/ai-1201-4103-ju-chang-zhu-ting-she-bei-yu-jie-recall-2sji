"""单路线判定与订单选择（纯领域逻辑，不触碰持久化）。

判定顺序对应业务口径：

1. 停借 / 有效窗 / 区域 / 暂停 / 容量等借用闸门由
   ``borrowing_limits`` 给出 canonical 结论；闸门不过，电再足也不入选。
2. 取机路程是领机时间预算：``now + walk + buffer <= 开场`` 才赶得上开场；
   绕远路的偏厅备机即使电池有余量，也会因错过开场被挡在订单之外。
3. 电池工作时长沿用 M5 的扣程口径
   ``usable_minutes = charge% * full_minutes/100 - walk_seconds/60``，
   扣掉取机路程后仍需 >= 正场时长，才能进入候选清单。
4. 在可执行路线中优先覆盖更长的段落（正场+加演余量），同档按路程、
   业务分与稳定 id 确定性打破并列。
"""

from collections import Counter
from typing import Any

from ..battery_readiness.observations import calculate_run_time
from ..contracts import Rejected, finite
from .contracts import (
    BATTERY_RUNTIME_UNVERIFIED,
    COVERAGE_MAIN,
    COVERAGE_MAIN_ENCORE,
    ENCORE_SEGMENT,
    MAIN_SEGMENT,
    MALFORMED_WALK,
    MISSES_OPENING,
    MAIN_RUNTIME_SHORTFALL,
    NO_QUALIFIED_ROUTE,
    SHOW_ALREADY_STARTED,
    RouteFact,
    RouteVerdict,
    ShowSchedule,
)

WALK_MAX_SECONDS = 1800.0


def safe_walk_seconds(record: dict[str, Any]) -> float | None:
    raw = record.get('collection_walk_seconds', 0)
    try:
        return finite(raw, 'collection_walk_seconds', 0.0, WALK_MAX_SECONDS)
    except Rejected:
        return None


def proven_runtime_minutes(record: dict[str, Any], now: int) -> tuple[float | None, str | None]:
    """按 M5 同一公式计算扣程后的可听分钟数。

    晚于请求时刻的周转时间戳不得抬高当前电量（TRAP-42 同构）；
    损坏的测量字段按行掩码，返回不可证实而不是抛穿整个候选清单。
    """
    stamp = record.get('plan_borrowing_updated_at')
    if type(stamp) is int and stamp > now:
        return None, 'future-business-reading'
    try:
        return round(calculate_run_time(record, None), 3), None
    except Rejected as exc:
        return None, 'malformed-' + exc.code.removeprefix('invalid-')


def evaluate_route(fact: RouteFact, schedule: ShowSchedule, now: int,
                   required_units: int, pickup_buffer_seconds: float = 0.0) -> RouteVerdict:
    record = fact.record
    reasons: list[str] = []
    gaps: list[str] = []

    # 1) 借用闸门：停借、容量不足等优先于一切电池与路程考量。
    lending_code = fact.lending_code
    if lending_code:
        reasons.append(lending_code)
    quantity = fact.available_quantity
    if quantity is not None and quantity < required_units:
        code = 'insufficient-available-units'
        if code not in reasons:
            reasons.append(code)

    # 2) 领机时间 vs 开场。
    walk = safe_walk_seconds(record)
    if walk is None:
        reasons.append(MALFORMED_WALK)
        travel = arrive = None
        timing_ok = False
    else:
        travel = round(walk, 3)
        arrive = round(now + walk + pickup_buffer_seconds, 3)
        opening = schedule.opening_at
        if now >= opening:
            timing_ok = False
            reasons.append(SHOW_ALREADY_STARTED)
        elif now + walk + pickup_buffer_seconds > opening:
            timing_ok = False
            reasons.append(MISSES_OPENING)
        else:
            timing_ok = True

    # 3) 扣程后的电池时长能否撑完正场。
    usable = fact.usable_minutes
    if usable is None:
        usable_seconds = None
        main_ok = False
        encore_ok = False
        reasons.append(BATTERY_RUNTIME_UNVERIFIED)
    else:
        usable_seconds = round(usable * 60, 3)
        main_ok = usable_seconds + 1e-9 >= schedule.main_duration_seconds
        if not main_ok:
            reasons.append(MAIN_RUNTIME_SHORTFALL)
        encore_ok = schedule.encore_active and usable_seconds + 1e-9 >= schedule.full_evening_seconds
        if schedule.encore_active and main_ok and not encore_ok:
            gaps.append('encore-runtime-shortfall')

    # 仅从电池角度能覆盖的最高档位（即使领机时间不可行也如实记录）。
    runtime_coverage: str | None = None
    if usable is not None and main_ok:
        runtime_coverage = COVERAGE_MAIN_ENCORE if encore_ok else COVERAGE_MAIN

    orderable = not reasons
    order_coverage = runtime_coverage if orderable else None
    return RouteVerdict(
        key=record['id'], record=record, lending_code=lending_code,
        available_quantity=quantity, required_units=required_units,
        walk_seconds=walk, travel_seconds=travel, arrive_at=arrive,
        opening_at=schedule.opening_at, timing_ok=timing_ok,
        usable_minutes=usable, usable_seconds=usable_seconds,
        main_runtime_ok=main_ok, encore_runtime_ok=encore_ok,
        orderable=orderable, runtime_coverage=runtime_coverage,
        order_coverage=order_coverage, score=float(fact.score or 0.0),
        reasons=tuple(dict.fromkeys(reasons)), coverage_gaps=tuple(gaps),
        checks=fact.eligibility_checks,
    )


def route_sort_key(verdict: RouteVerdict) -> tuple:
    """候选清单的确定性排序：可下单优先，覆盖长段优先，路程短优先，分高优先，id 兜底。"""
    orderable_flag = 0 if verdict.orderable else 1
    coverage_rank = {COVERAGE_MAIN_ENCORE: 2, COVERAGE_MAIN: 1}.get(verdict.order_coverage or verdict.runtime_coverage or '', 0)
    walk = verdict.walk_seconds if verdict.walk_seconds is not None else 1_000_000.0
    return (orderable_flag, -coverage_rank, walk, -verdict.score, verdict.key)


def rank_verdicts(verdicts: list[RouteVerdict] | tuple[RouteVerdict, ...]) -> list[RouteVerdict]:
    return sorted(verdicts, key=route_sort_key)


def select_order(verdicts: list[RouteVerdict] | tuple[RouteVerdict, ...]) -> RouteVerdict | None:
    ranked = rank_verdicts(verdicts)
    if not ranked or not ranked[0].orderable:
        return None
    return ranked[0]


def reason_counts(verdicts: list[RouteVerdict] | tuple[RouteVerdict, ...],
                  extra: dict[str, int] | Counter | None = None) -> dict[str, int]:
    counts = Counter()
    for verdict in verdicts:
        for code in verdict.reasons:
            counts[code] += 1
    if extra:
        for code, count in dict(extra).items():
            counts[code] += int(count)
    return dict(sorted(counts.items()))


def decision_payload(verdict: RouteVerdict, schedule: ShowSchedule, *, position: int = 1,
                     required_units: int) -> dict[str, Any]:
    """把中选路线转成订单上的领取地点与可听段落。"""
    record = verdict.record
    coverage = verdict.order_coverage or COVERAGE_MAIN
    if coverage == COVERAGE_MAIN_ENCORE and schedule.encore is not None and schedule.encore.end_known:
        covered_until = schedule.encore.end_at
        encore_end_known = True
    elif coverage == COVERAGE_MAIN_ENCORE and schedule.encore is not None:
        # 加演结束时间未定：只承诺到规划余量的保守边界，并显式标注未定。
        covered_until = schedule.main.end_at
        if covered_until is None:
            covered_until = schedule.main.start_at + schedule.main.duration_seconds
        covered_until = covered_until + schedule.encore.duration_seconds
        encore_end_known = False
    else:
        covered_until = schedule.main.end_at
        if covered_until is None:
            covered_until = schedule.main.start_at + schedule.main.duration_seconds
        encore_end_known = schedule.encore.end_known if schedule.encore is not None else None

    segments = [MAIN_SEGMENT]
    if coverage == COVERAGE_MAIN_ENCORE:
        segments.append(ENCORE_SEGMENT)
    return {
        'status': 'decided',
        'position': position,
        'receiver_locker': verdict.key,
        'device_id': verdict.key,
        'receiver_title': record.get('receiver_title'),
        'row_version': record.get('_revision', 1),
        'pickup_desk': record.get('desk'),
        'desk': record.get('desk'),
        'pickup_counter': record.get('pickup_counter'),
        'pickup_area': record.get('area'),
        'pickup_location': record.get('location'),
        'location': record.get('location'),
        'available_quantity': verdict.available_quantity,
        'required_units': required_units,
        'travel_seconds': verdict.travel_seconds,
        'collection_walk_seconds': record.get('collection_walk_seconds'),
        'arrive_at': verdict.arrive_at,
        'opening_at': schedule.opening_at,
        'opening_made': verdict.timing_ok,
        'makes_opening': verdict.timing_ok,
        'timing_slack_seconds': (round(schedule.opening_at - verdict.arrive_at, 3)
                                  if verdict.arrive_at is not None else None),
        'covered_segment': coverage,
        'coverage': coverage,
        'segment': segments[-1],
        'covered_segments': segments,
        'covered_until': covered_until,
        'encore_end_known': encore_end_known,
        'usable_minutes': verdict.usable_minutes,
        'main_required_minutes': round(schedule.main_duration_seconds / 60, 3),
        'encore_planning_minutes': (round(schedule.encore.duration_seconds / 60, 3)
                                    if schedule.encore_active and schedule.encore is not None else 0.0),
        'checks': list(verdict.checks),
        'reason_codes': list(verdict.reasons),
    }
