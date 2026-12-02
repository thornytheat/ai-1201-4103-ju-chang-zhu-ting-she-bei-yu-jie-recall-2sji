"""排期记录的解析与归一化。

排期全部使用 Unix 秒。晚到的排期记录和电池观测一样受请求时刻对齐：
``at <= received_at <= now`` 的记录才进入证据；发生在请求之后的记录
只能计入 ``future_record_count``，不得抬高或改写当前决策。
"""

from typing import Any

from ..contracts import Rejected, integer
from .contracts import (
    DEFAULT_ENCORE_HORIZON_SECONDS,
    ENCORE_SEGMENT,
    MAIN_SEGMENT,
    MAX_ENCORE_HORIZON_SECONDS,
    ShowSchedule,
    ShowSegment,
)

ENCORE_STATUSES = {'possible', 'confirmed', 'cancelled', 'pending'}


def _time(value: Any, label: str, *, required: bool = True) -> int | None:
    if value is None:
        if required:
            raise Rejected('invalid-schedule', f'schedule.{label} is required')
        return None
    return integer(value, f'schedule.{label}', maximum=4_102_444_800)


def _duration_seconds(document: dict[str, Any], start_at: int, label: str) -> tuple[int, int | None, bool]:
    """返回 (时长秒, 已知结束时间或 None, 结束是否已知)。"""
    end_at = document.get('end_at')
    if end_at is not None:
        end = _time(end_at, f'{label}.end_at')
        if end <= start_at:
            raise Rejected('invalid-schedule', f'schedule.{label}.end_at must be after start_at')
        return end - start_at, end, True
    duration = document.get('duration_seconds')
    if duration is not None:
        return integer(duration, f'schedule.{label}.duration_seconds', kit_minimum=1, maximum=4_102_444_800), None, False
    horizon = document.get('horizon_seconds') or document.get('planning_seconds') or document.get('max_duration_seconds')
    if horizon is not None:
        return integer(horizon, f'schedule.{label}.horizon_seconds', kit_minimum=1,
                       maximum=MAX_ENCORE_HORIZON_SECONDS), None, False
    raise Rejected('invalid-schedule', f'schedule.{label} must provide end_at, duration_seconds or a planning horizon')


def _segment(document: Any, *, code: str, label: str, now: int, rules: dict[str, Any] | None,
             default_horizon: int | None = None) -> ShowSegment:
    if not isinstance(document, dict):
        raise Rejected('invalid-schedule', f'schedule.{code} must be an object')
    start_at = _time(document.get('start_at'), f'{code}.start_at')
    if start_at is None:  # pragma: no cover - _time(required=True) never returns None
        raise Rejected('invalid-schedule', f'schedule.{code}.start_at is required')
    status = document.get('status', 'scheduled' if code == MAIN_SEGMENT else 'possible')
    if not isinstance(status, str) or not status.strip():
        raise Rejected('invalid-schedule', f'schedule.{code}.status must be a nonblank string')
    status = status.strip().casefold()
    if code == ENCORE_SEGMENT and status not in ENCORE_STATUSES:
        raise Rejected('invalid-schedule', 'encore.status must be possible, confirmed, pending or cancelled')
    if code == MAIN_SEGMENT:
        duration, end_at, end_known = _duration_seconds(document, start_at, code)
        return ShowSegment(code, label, start_at, end_at, duration, end_known, status)

    # 加演段落：取消时不要求时长；结束时间已知则精确计算，否则用规划余量。
    if status == 'cancelled':
        end_at = _time(document.get('end_at'), f'{code}.end_at', required=False)
        duration = integer(document.get('duration_seconds', 0), f'{code}.duration_seconds',
                           kit_minimum=0, maximum=4_102_444_800)
        if duration == 0 and end_at is not None:
            duration = max(0, end_at - start_at)
        return ShowSegment(code, label, start_at, end_at, duration, end_at is not None, status)
    end_at = _time(document.get('end_at'), f'{code}.end_at', required=False)
    if end_at is not None:
        if end_at <= start_at:
            raise Rejected('invalid-schedule', f'schedule.{code}.end_at must be after start_at')
        duration = end_at - start_at
        end_known = True
    else:
        duration = _encore_horizon(document, rules, default_horizon)
        end_known = False
    return ShowSegment(code, label, start_at, end_at, duration, end_known, status)


def _encore_horizon(document: dict[str, Any], rules: dict[str, Any] | None, default: int | None) -> int:
    for key in ('horizon_seconds', 'planning_seconds', 'max_duration_seconds', 'duration_seconds'):
        value = document.get(key)
        if value is not None:
            return integer(value, f'encore.{key}', kit_minimum=1, maximum=MAX_ENCORE_HORIZON_SECONDS)
    if rules and rules.get('encore_planning_seconds') is not None:
        return integer(rules['encore_planning_seconds'], 'encore_planning_seconds',
                       kit_minimum=1, maximum=MAX_ENCORE_HORIZON_SECONDS)
    if default is not None:
        return integer(default, 'encore_planning_seconds', kit_minimum=1, maximum=MAX_ENCORE_HORIZON_SECONDS)
    return DEFAULT_ENCORE_HORIZON_SECONDS


def _schedule_records(document: dict[str, Any], now: int) -> tuple[tuple[dict[str, Any], ...], int, int | None]:
    raw_records = document.get('records', [])
    if raw_records is None:
        return (), 0, None
    if not isinstance(raw_records, list) or len(raw_records) > 256:
        raise Rejected('invalid-schedule', 'schedule.records must be a list of at most 256 records')
    accepted: list[dict[str, Any]] = []
    future = 0
    latest_received: int | None = None
    for entry in raw_records:
        if not isinstance(entry, dict):
            raise Rejected('invalid-schedule', 'each schedule record must be an object')
        try:
            recorded_at = integer(entry.get('at'), 'schedule record at')
            received_at = integer(entry.get('received_at', recorded_at), 'schedule record received_at')
        except Rejected:
            # 时钟字段损坏的排期记录按条掩码，不污染整体规划（TRAP-44 同构）。
            future += 1
            continue
        if not recorded_at <= received_at <= now:
            future += 1
            continue
        provenance = {'at': recorded_at, 'received_at': received_at}
        if isinstance(entry.get('source'), str) and entry['source'].strip():
            provenance['source'] = entry['source'].strip()[:80]
        if isinstance(entry.get('note'), str) and entry['note'].strip():
            provenance['note'] = entry['note'].strip()[:200]
        accepted.append(provenance)
        latest_received = received_at if latest_received is None else max(latest_received, received_at)
    accepted.sort(key=lambda item: (item['received_at'], item['at']))
    return tuple(accepted), future, latest_received


def parse_show_schedule(document: Any, *, now: int, rules: dict[str, Any] | None = None) -> ShowSchedule:
    """把请求中的 schedule 文档归一化为 :class:`ShowSchedule`。"""
    if not isinstance(document, dict):
        raise Rejected('invalid-schedule', 'schedule must be an object')
    main_doc = document.get('main_show', document.get('main'))
    if main_doc is None:
        raise Rejected('invalid-schedule', 'schedule.main_show is required')
    main = _segment(main_doc, code=MAIN_SEGMENT, label='正场', now=now, rules=rules)

    encore_doc = document.get('encore', document.get('extra_show'))
    encore = None
    if encore_doc is not None:
        encore = _segment(encore_doc, code=ENCORE_SEGMENT, label='加演', now=now, rules=rules,
                          default_horizon=document.get('encore_horizon_seconds'))
        # 加演默认接在正场结束之后；若只给了 start_at 则尊重显式值。
        if encore.start_at < main.start_at:
            raise Rejected('invalid-schedule', 'encore.start_at must not precede the main show start')

    records, future_count, updated_at = _schedule_records(document, now)
    return ShowSchedule(main=main, encore=encore, record_provenance=records,
                         future_record_count=future_count, schedule_updated_at=updated_at)
