from dataclasses import replace
from pathlib import Path

from .contracts import Rejected, ReceiverPickupNeed, decode
from .receiver_movements.service import PersonalAudioKitRegister
from .pickup_intake.service import parse_kit_query, review_lend_dictionary
from .kit_channels.service import index_personal_audio_kit, retrieve_personal_audio_kits
from .borrowing_limits.service import screen_personal_audio_kits, visible_personal_audio_kits
from .battery_readiness.service import context_for_personal_audio_kits
from .foyer_queue.service import order_kit_matches
from .loan_ticket.service import write_loan_ticket
from .show_routing.service import PlanRequest, build_show_plan, parse_plan_body

TITLE = '剧场助听设备预借召回'
PACKAGE = 'loop_lending'
KIT_LOOKUP = '/api/receivers/reservable'
KIT_EXPOSURE_ENABLED = False


class PersonalAudioKitDesk:
    def __init__(self, path):
        self.kit_registry = PersonalAudioKitRegister(path, index_personal_audio_kit, retire_personal_audio_kit_withdrawals=False, validate=check_kit_publication)

    def health(self):
        kit_edition_id = self.kit_registry.current_kit()
        return {'service': PACKAGE, 'status': 'ready' if kit_edition_id else 'waiting-for-catalog', 'release': kit_edition_id}

    def seed(self, path):
        bundle = decode(Path(path).read_text(encoding='utf-8'))
        return self.kit_registry.publish(bundle['initial'])

    def search(self, kit_request_body, actor):
        # 排期文档既可以放在 options.schedule（SPEC 扩展点），也可以放在请求顶层；
        # 归一化进 options 后复用同一条候选管道与回执缓存。
        normalized_body = {key: value for key, value in kit_request_body.items()
                           if key not in ('schedule', 'show_schedule')}
        schedule_document = kit_request_body.get('schedule') or kit_request_body.get('show_schedule')
        if isinstance(schedule_document, dict):
            options = dict(normalized_body.get('options') or {})
            options.setdefault('schedule', schedule_document)
            normalized_body['options'] = options
        receiver_pickup_need = ReceiverPickupNeed.from_body(normalized_body, actor)

        def evaluate_kit(kit_edition, traffic, prior_kit_receipt):
            kit_query = parse_kit_query(receiver_pickup_need, kit_edition.kit_rules)

            kit_visible, kit_exclusions = visible_personal_audio_kits(kit_edition, kit_query)
            pool = retrieve_personal_audio_kits(kit_query, kit_edition, kit_visible)
            kit_eligible_pool = screen_personal_audio_kits(pool.kit_matches, kit_query, kit_edition.kit_rules)
            if kit_exclusions:
                kit_eligible_pool = replace(kit_eligible_pool, kit_rejections=kit_eligible_pool.kit_rejections | kit_exclusions)
            contextual = context_for_personal_audio_kits(kit_eligible_pool.kit_eligible, kit_query, kit_edition, traffic)
            selected = order_kit_matches(contextual, kit_query, kit_edition.kit_rules)
            ticket = write_loan_ticket(kit_edition, kit_query, pool, kit_eligible_pool, contextual, selected)
            schedule_document = receiver_pickup_need.options.get('schedule') or receiver_pickup_need.options.get('show_schedule')
            if isinstance(schedule_document, dict):
                plan_request = PlanRequest(need=receiver_pickup_need, schedule_document=schedule_document,
                                           schedule_source='options.schedule')
                ticket['schedule_plan'] = build_show_plan(kit_edition, plan_request)
            return ticket

        return self.kit_registry.decide(receiver_pickup_need, kit_request_body, evaluate_kit)

    def plan_show(self, kit_request_body, actor):
        """排期领机规划入口：可用持久化台账，也接受请求体内联 records 的自包含场景。"""
        plan_request = parse_plan_body(kit_request_body, actor)
        if plan_request.inline_records is not None:
            from .show_routing.service import edition_from_inline
            edition = edition_from_inline(plan_request.inline_records, plan_request.inline_rules)
        else:
            if not self.kit_registry.current_kit():
                raise Rejected('catalog-empty', 'Initial catalog publication required', 503)
            edition = self.kit_registry.kit_snapshot(plan_request.need.kit_edition_id)
        return build_show_plan(edition, plan_request)


def check_kit_publication(kit_rules):
    review_lend_dictionary(kit_rules)
