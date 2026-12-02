"""排期领机规划的服务装配层。

把规划核心接到既有台账管道：复用 M2 的查询解析、M3 的双路召回、
M4 的可借/停用核验与 M7 的人工交接目录，自身只增加排期时间与
段落覆盖判定。规划只读，不发布、不预留、不改写库存。
"""

from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import json
import math
from typing import Any

from ..contracts import (
    PersonalAudioKitEdition,
    PersonalAudioKitReader,
    ReceiverPickupNeed,
    Rejected,
    encode,
    finite,
    object_value,
)
from ..borrowing_limits.conditions import check_kit_eligibility
from ..borrowing_limits.service import visible_personal_audio_kits
from ..kit_channels.service import index_personal_audio_kit, retrieve_personal_audio_kits
from ..loan_ticket.receipt import handoff_note
from ..pickup_intake.service import parse_kit_query
from .contracts import (
    MAX_PICKUP_BUFFER_SECONDS,
    PLAN_STATE_DECIDED,
    PLAN_STATE_MANUAL,
    ROUTING_RULES_REVISION,
    SCHEDULE_REQUIRED,
    STATE_MANUAL,
    STATE_OFFERED,
    RouteFact,
    ShowPlan,
)
from .routing import (
    decision_payload,
    evaluate_route,
    proven_runtime_minutes,
    rank_verdicts,
    reason_counts,
    select_order,
)
from .schedule import parse_show_schedule

DEFAULT_MANUAL_HANDOFF = {
    'team': '无障碍前台',
    'action': '暂无满足排期与领机时间的可借助听设备，请转人工处理；台账库存保持原样。',
}


@dataclass(frozen=True)
class PlanRequest:
    need: ReceiverPickupNeed
    schedule_document: dict[str, Any]
    inline_records: tuple[dict[str, Any], ...] | None = None
    inline_rules: dict[str, Any] = None  # type: ignore[assignment]
    schedule_source: str = 'schedule'


def extract_schedule_document(body: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    for key in ('schedule', 'show_schedule'):
        document = body.get(key)
        if document is not None:
            if not isinstance(document, dict):
                raise Rejected('invalid-schedule', f'{key} must be an object')
            return document, key
    options = body.get('options')
    if isinstance(options, dict):
        for key in ('schedule', 'show_schedule'):
            document = options.get(key)
            if document is not None:
                if not isinstance(document, dict):
                    raise Rejected('invalid-schedule', f'options.{key} must be an object')
                return document, f'options.{key}'
    return None, ''


def parse_plan_body(body: Any, actor: PersonalAudioKitReader | None = None) -> PlanRequest:
    document_body = object_value(body, 'plan request')
    actor = actor or PersonalAudioKitReader('show-routing-reader', ('public',))
    schedule_document, source = extract_schedule_document(document_body)
    if schedule_document is None:
        raise Rejected(SCHEDULE_REQUIRED, 'A show schedule (main show with start/end) is required', 422)
    need_body = {key: value for key, value in document_body.items()
                 if key not in ('schedule', 'show_schedule', 'records', 'catalog', 'settings')}
    need = ReceiverPickupNeed.from_body(need_body, actor)
    inline_records = document_body.get('records')
    if inline_records is None and isinstance(document_body.get('catalog'), list):
        inline_records = document_body['catalog']
    if inline_records is not None:
        if not isinstance(inline_records, list) or len(inline_records) > 3000:
            raise Rejected('invalid-rows', 'records must be a list of at most 3000 catalog rows')
        inline_records = tuple(inline_records)
    inline_rules = document_body.get('settings')
    if inline_rules is None:
        inline_rules = {}
    if not isinstance(inline_rules, dict):
        raise Rejected('invalid-settings', 'settings must be an object')
    return PlanRequest(need=need, schedule_document=schedule_document,
                       inline_records=inline_records, inline_rules=inline_rules,
                       schedule_source=source)


def edition_from_inline(records: tuple[dict[str, Any], ...] | list[dict[str, Any]],
                        rules: dict[str, Any] | None = None) -> PersonalAudioKitEdition:
    rows: list[dict[str, Any]] = []
    postings: dict[str, dict[str, int]] = {}
    for position, raw in enumerate(records, 1):
        if not isinstance(raw, dict):
            raise Rejected('invalid-rows', 'each catalog row must be an object')
        row = dict(raw)
        row.setdefault('_revision', 1)
        rows.append(row)
        for term, count in index_personal_audio_kit(row).items():
            postings.setdefault(term, {})[row['id']] = count
    rules = dict(rules or {})
    return PersonalAudioKitEdition(1, 1, rules, tuple(rows), postings, {}, dict(rules))


def pickup_buffer_seconds(options: dict[str, Any], rules: dict[str, Any]) -> float:
    if 'pickup_buffer_seconds' in options:
        return finite(options['pickup_buffer_seconds'], 'pickup_buffer_seconds', 0.0,
                      MAX_PICKUP_BUFFER_SECONDS)
    if 'pickup_buffer_seconds' in rules:
        return finite(rules['pickup_buffer_seconds'], 'pickup_buffer_seconds', 0.0,
                      MAX_PICKUP_BUFFER_SECONDS)
    return 0.0


def required_unit_count(query) -> int:
    return max(1, math.ceil(max(1.0, float(query.kit_minimum))))


def inventory_snapshot(edition: PersonalAudioKitEdition) -> dict[str, dict[str, Any]]:
    inventory: dict[str, dict[str, Any]] = {}
    for row in edition.personal_audio_kit_records:
        def as_int(key: str) -> int | None:
            value = row.get(key, 0)
            if type(value) is int and not isinstance(value, bool):
                return value
            return None
        on_hand = as_int('on_hand')
        reserved = as_int('reserved') or 0
        quarantined = as_int('quarantined') or 0
        available = None
        if on_hand is not None:
            available = on_hand - reserved - quarantined
            if available < 0:
                available = None
        inventory[row['id']] = {
            'on_hand': on_hand,
            'reserved': reserved,
            'quarantined': quarantined,
            'available': available,
            'unchanged': True,
        }
    return inventory


def resolve_handoff(edition: PersonalAudioKitEdition, query, reasons: dict[str, int]) -> dict[str, str] | None:
    action = handoff_note(edition, query, (), reasons)
    if action is not None:
        return dict(action)
    directory = edition.kit_rules.get('lend_handoff_directory')
    if isinstance(directory, dict) and 'default' in directory:
        default = directory['default']
        if isinstance(default, dict) and {'team', 'action'} <= set(default):
            return {'team': str(default['team']), 'action': str(default['action'])}
    return dict(DEFAULT_MANUAL_HANDOFF)


def build_show_plan(edition: PersonalAudioKitEdition, plan_request: PlanRequest) -> dict[str, Any]:
    need = plan_request.need
    now = need.kit_as_of
    rules = edition.kit_rules
    schedule = parse_show_schedule(plan_request.schedule_document, now=now, rules=rules)
    query = parse_kit_query(need, rules)
    buffer_seconds = pickup_buffer_seconds(need.options, rules)
    required_units = required_unit_count(query)

    visible, exclusions = visible_personal_audio_kits(edition, query)
    recall = retrieve_personal_audio_kits(query, edition, visible)

    verdicts = []
    runtime_codes: Counter[str] = Counter()
    for match in recall.kit_matches:
        record = match.personal_audio_kit
        clearance = check_kit_eligibility(record, query, rules)
        usable, runtime_code = proven_runtime_minutes(record, now)
        if runtime_code:
            runtime_codes[runtime_code] += 1
        fact = RouteFact(
            record=record,
            lending_code=None if clearance.usable else clearance.code,
            available_quantity=clearance.quantity if clearance.usable else None,
            usable_minutes=usable,
            score=float(match.kit_score),
            eligibility_checks=tuple(clearance.details or ()),
        )
        verdicts.append(evaluate_route(fact, schedule, now, required_units, buffer_seconds))

    ranked = rank_verdicts(verdicts)
    chosen = select_order(verdicts)
    positions = {verdict.key: index + 1 for index, verdict in enumerate(ranked)}
    candidates = tuple(verdict.as_dict(positions[verdict.key]) for verdict in ranked)

    extra: Counter[str] = Counter()
    extra.update(exclusions)
    extra.update(runtime_codes)
    if recall.malformed:
        extra['unindexable-label'] += recall.malformed
    if schedule.future_record_count:
        extra['schedule-record-from-future'] += schedule.future_record_count
    reasons = reason_counts(verdicts, extra)

    if chosen is not None:
        decision = decision_payload(chosen, schedule, position=positions[chosen.key],
                                   required_units=required_units)
        state, routing_state, handoff = STATE_OFFERED, PLAN_STATE_DECIDED, None
    else:
        decision = None
        state, routing_state = STATE_MANUAL, PLAN_STATE_MANUAL
        handoff = resolve_handoff(edition, query, reasons)
        if not reasons:
            reasons['no-qualified-pickup-route'] = 1
            reasons = dict(sorted(reasons.items()))

    plan_section = {
        'at': now,
        'request_id': need.kit_token,
        'release': edition.kit_edition_id,
        'live_release': edition.kit_head_version,
        'rules_revision': edition.kit_edition_id,
        'schedule': schedule.as_dict(),
        'routing_rules_revision': ROUTING_RULES_REVISION,
        'runtime_rule': 'usable_minutes = battery_charge_pct * duration_charge_minutes / 100 - collection_walk_seconds / 60',
        'pickup_buffer_seconds': buffer_seconds,
        'required_units': required_units,
        'venue': query.kit_area,
        'query': need.text,
        'matched_terms': list(query.kit_terms),
        'schedule_source': plan_request.schedule_source,
        'candidate_count': len(verdicts),
    }
    plan = ShowPlan(state=state, routing_state=routing_state, plan=plan_section,
                    candidates=candidates, reasons=reasons, handoff=handoff,
                    inventory=inventory_snapshot(edition), decision=decision)
    document = plan.as_dict()
    # 候选清单中的可下单条目（已通过停借/容量/路程/电量全部闸门）。
    document['qualified_candidates'] = [item for item in document['candidates'] if item['orderable']]
    receipt_body = {key: value for key, value in document.items() if key != 'receipt'}
    document['receipt'] = sha256(encode(receipt_body).encode('utf-8')).hexdigest()[:24]
    return document


def build_inline_plan(body: Any, actor: PersonalAudioKitReader | None = None) -> dict[str, Any]:
    plan_request = parse_plan_body(body, actor)
    records = plan_request.inline_records or ()
    edition = edition_from_inline(records, plan_request.inline_rules)
    return build_show_plan(edition, plan_request)


def plan_routing(records: list[dict[str, Any]] | tuple[dict[str, Any], ...],
                 schedule_document: dict[str, Any], *, now: int, query: str = 'neckloop',
                 options: dict[str, Any] | None = None, rules: dict[str, Any] | None = None,
                 actor: PersonalAudioKitReader | None = None,
                 request_id: str = 'routing-direct') -> dict[str, Any]:
    """供测试与脚本直接使用的纯台账入口：记录内联，不依赖持久化目录。"""
    body = {
        'query': query, 'at': now, 'request_id': request_id,
        'options': options or {'venue': 'studio', 'minimum': 1},
        'schedule': schedule_document,
        'records': list(records),
        'settings': rules or {},
    }
    return build_inline_plan(body, actor)


def routing_demo_directory(directory: str | Path) -> dict[str, Any]:
    """运行目录下全部 ``routing_scenario_*.json`` 自包含演练单。"""
    root = Path(directory)
    reports = []
    for path in sorted(root.glob('routing_scenario_*.json')):
        body = json.loads(path.read_text(encoding='utf-8'))
        plan = build_inline_plan(body)
        reports.append({
            'file': path.name,
            'state': plan['state'],
            'routing_state': plan['routing_state'],
            'decision': plan['decision'],
            'handoff': plan['handoff'],
            'reasons': plan['reasons'],
        })
    return {'routing_demo': reports}
