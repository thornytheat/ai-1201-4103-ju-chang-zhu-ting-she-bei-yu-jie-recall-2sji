"""排期与领机时间联合的场次覆盖决策（M8）。

前台从预借入口为长场观众生成候选清单后，本模块把晚到的排期记录
（正场固定结束、可能加演且结束时间未定）与每个领机点的取机路程、
可借容量和扣减路程后的电池工作时长放在一起核对，给出订单上的
领取地点与可听完的段落。

所有判定都是只读的：规划不会改写台账库存，无合格件时由调用方转人工。
"""

from dataclasses import dataclass, field
from typing import Any

# 段落标识
MAIN_SEGMENT = 'main-show'
ENCORE_SEGMENT = 'encore'

# 订单可证实的覆盖档位
COVERAGE_MAIN = 'main'
COVERAGE_MAIN_ENCORE = 'main-encore'

# 规划状态沿用预借回执的词汇，便于前台与既有回执对账
STATE_OFFERED = 'preloan-offered'
STATE_MANUAL = 'contact-front-desk'

PLAN_STATE_DECIDED = 'order-decided'
PLAN_STATE_MANUAL = 'manual-handoff'

# 规则版本：覆盖算法的算术口径与 M5 的 usable_minutes 保持一致
ROUTING_RULES_REVISION = 'show-routing-1'

# 排期/路由原因码（ canonical  eligibility 码直接复用 borrowing_limits ）
SCHEDULE_REQUIRED = 'schedule-required'
INVALID_SCHEDULE = 'invalid-schedule'
SCHEDULE_RECORD_FUTURE = 'schedule-record-from-future'
SHOW_ALREADY_STARTED = 'show-already-started'
MISSES_OPENING = 'misses-opening'
MAIN_RUNTIME_SHORTFALL = 'main-runtime-shortfall'
BATTERY_RUNTIME_UNVERIFIED = 'battery-runtime-unverified'
MALFORMED_WALK = 'malformed-collection-walk'
NO_QUALIFIED_ROUTE = 'no-qualified-pickup-route'

DEFAULT_ENCORE_HORIZON_SECONDS = 1800
MAX_ENCORE_HORIZON_SECONDS = 86400
MAX_PICKUP_BUFFER_SECONDS = 1800


@dataclass(frozen=True)
class ShowSegment:
    """一个演出段落的时间窗与需要被电池覆盖的时长。"""

    code: str
    label: str
    start_at: int
    end_at: int | None
    duration_seconds: int
    end_known: bool
    status: str  # scheduled / possible / confirmed / cancelled

    def as_dict(self) -> dict[str, Any]:
        return {
            'segment': self.code,
            'label': self.label,
            'start_at': self.start_at,
            'end_at': self.end_at,
            'duration_seconds': self.duration_seconds,
            'duration_minutes': round(self.duration_seconds / 60, 3),
            'end_known': self.end_known,
            'status': self.status,
        }


@dataclass(frozen=True)
class ShowSchedule:
    """归一化后的排期：正场必选，加演可选且结束时间可能未定。"""

    main: ShowSegment
    encore: ShowSegment | None = None
    record_provenance: tuple[dict[str, Any], ...] = ()
    future_record_count: int = 0
    schedule_updated_at: int | None = None

    @property
    def opening_at(self) -> int:
        return self.main.start_at

    @property
    def main_duration_seconds(self) -> int:
        return self.main.duration_seconds

    @property
    def encore_active(self) -> bool:
        return self.encore is not None and self.encore.status != 'cancelled'

    @property
    def full_evening_seconds(self) -> int:
        """听完正场加加演规划余量所需的秒数。"""
        total = self.main.duration_seconds
        if self.encore_active:
            total += self.encore.duration_seconds
        return total

    def as_dict(self) -> dict[str, Any]:
        return {
            'main_show': self.main.as_dict(),
            'encore': self.encore.as_dict() if self.encore is not None else None,
            'full_evening_required_seconds': self.full_evening_seconds,
            'full_evening_required_minutes': round(self.full_evening_seconds / 60, 3),
            'encore_end_known': self.encore.end_known if self.encore is not None else None,
            'schedule_records': list(self.record_provenance),
            'future_schedule_records_excluded': self.future_record_count,
            'schedule_updated_at': self.schedule_updated_at,
        }


@dataclass(frozen=True)
class RouteFact:
    """路由判定所需的一行器材事实，由服务层从台账与既有核验管道装配。"""

    record: dict[str, Any]
    lending_code: str | None
    available_quantity: float | None
    usable_minutes: float | None
    score: float = 0.0
    eligibility_checks: tuple[str, ...] = ()


@dataclass(frozen=True)
class RouteVerdict:
    """单个领机点/器材行在当前排期下的可执行性与覆盖档位。"""

    key: str
    record: dict[str, Any]
    lending_code: str | None
    available_quantity: float | None
    required_units: int
    walk_seconds: float | None
    travel_seconds: float | None
    arrive_at: float | None
    opening_at: int
    timing_ok: bool
    usable_minutes: float | None
    usable_seconds: float | None
    main_runtime_ok: bool
    encore_runtime_ok: bool
    orderable: bool
    runtime_coverage: str | None
    order_coverage: str | None
    score: float
    reasons: tuple[str, ...]
    coverage_gaps: tuple[str, ...]
    checks: tuple[str, ...] = ()

    def as_dict(self, position: int | None = None) -> dict[str, Any]:
        row = self.record
        result: dict[str, Any] = {
            'position': position,
            'receiver_locker': self.key,
            'device_id': self.key,
            'receiver_title': row.get('receiver_title'),
            'row_version': row.get('_revision', 1),
            'desk': row.get('desk'),
            'pickup_desk': row.get('desk'),
            'pickup_counter': row.get('pickup_counter'),
            'pickup_area': row.get('area'),
            'area': row.get('area'),
            'pickup_location': row.get('location'),
            'location': row.get('location'),
            'available_quantity': self.available_quantity,
            'required_units': self.required_units,
            'collection_walk_seconds': row.get('collection_walk_seconds'),
            'travel_seconds': self.travel_seconds,
            'arrive_at': self.arrive_at,
            'opening_at': self.opening_at,
            'makes_opening': self.timing_ok,
            'timing_ok': self.timing_ok,
            'usable_minutes': self.usable_minutes,
            'usable_seconds': round(self.usable_seconds, 3) if self.usable_seconds is not None else None,
            'main_runtime_ok': self.main_runtime_ok,
            'encore_runtime_ok': self.encore_runtime_ok,
            'lending_ok': self.lending_code is None,
            'lending_code': self.lending_code,
            'orderable': self.orderable,
            'runtime_coverage': self.runtime_coverage,
            'covered_segment': self.order_coverage,
            'coverage': self.order_coverage,
            'reasons': list(self.reasons),
            'coverage_gaps': list(self.coverage_gaps),
            'checks': list(self.checks),
        }
        return {key: value for key, value in result.items() if value is not None or key in (
            'position', 'covered_segment', 'coverage', 'order_coverage', 'lending_code',
            'usable_minutes', 'arrive_at', 'travel_seconds')}


@dataclass(frozen=True)
class ShowPlan:
    """一次排期领机规划的完整结果（序列化为 JSON 友好字典）。"""

    state: str
    routing_state: str
    plan: dict[str, Any] = field(default_factory=dict)
    candidates: tuple[dict[str, Any], ...] = ()
    reasons: dict[str, int] = field(default_factory=dict)
    handoff: dict[str, str] | None = None
    inventory: dict[str, dict[str, Any]] = field(default_factory=dict)
    decision: dict[str, Any] | None = None
    receipt: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            'state': self.state,
            'routing_state': self.routing_state,
            'decision': self.decision,
            'order': self.decision,
            'candidates': list(self.candidates),
            'reasons': dict(sorted(self.reasons.items())),
            'handoff': self.handoff,
            'inventory': self.inventory,
            'inventory_reserved': False,
            **self.plan,
            'receipt': self.receipt,
        }
