"""M8 排期领机路由：排期归一化、路程/电量/容量联合判定与人工兜底。"""

import json
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread
from unittest import TestCase
from urllib.request import Request, urlopen

from tests.fixtures_local import CatalogCase, SAMPLE
from loop_lending.contracts import Rejected, PersonalAudioKitReader
from loop_lending.server import Credentials, make_server
from loop_lending.show_routing import (
    build_inline_plan,
    parse_show_schedule,
    plan_routing,
)
from loop_lending.show_routing.schedule import parse_show_schedule as parse_schedule_doc

ROOT = Path(__file__).resolve().parents[1]
SCENARIO_DIR = ROOT / 'sample_data' / 'routing_scenarios'
NOW = 1796100000
OPENING_TIGHT = NOW + 180      # 距开场 3 分钟：远路偏厅赶不上
OPENING_RELAXED = NOW + 900    # 距开场 15 分钟：偏厅路程可覆盖
MAIN_SECONDS = 9000            # 正场 150 分钟
ENCORE_HORIZON = 1800          # 加演结束时间未定，按 30 分钟保守余量核对

RULES = {
    'venue_coverage': ['studio'],
    'venue_default': 'studio',
    'measurement_units': ['units'],
    'minimum_coverage': 0.5,
    'recall_limit': 100,
    'inspection_age': 1200,
    'readiness_min': 25,
    'readiness_max': 100,
    'return_buffer': 300,
    'encore_planning_seconds': 1800,
    'plan_borrowing_sources': ['field-log', 'publisher-register'],
    'plan_borrowing_stations': ['loop_lending-office', 'loop_lending-satellite'],
    'receiver_pickup_need_aliases': {'neckloop': 'induction receiver'},
    'lend_handoff_directory': {
        'stop-sale': {'team': '无障碍前台', 'action': '设备停借，转人工。'},
        'insufficient-available-units': {'team': '无障碍前台', 'action': '容量不足，转人工。'},
        'default': {'team': '无障碍前台', 'action': '无合格件，转人工，库存照旧。'},
    },
}


def kit_row(identifier, *, desk='main-desk', walk=60.0, charge=90.0, minutes=190.0,
            on_hand=6, reserved=1, quarantined=0, stop=False, title=None, **over):
    row = {
        'id': identifier,
        'area': 'studio',
        'assistive_channel_count': 4.0,
        'battery_charge_pct': charge,
        'collection_walk_seconds': walk,
        'desk': desk,
        'duration_charge_minutes': minutes,
        'fulfillment': 'enabled',
        'kit_life': 'open',
        'location': [120, 40],
        'on_hand': on_hand,
        'personal_audio_kit_facets': ['induction receiver', 'accessible', 'walk-up'],
        'personal_audio_kit_live_from': 1796013600,
        'personal_audio_kit_live_until': 1796121600,
        'personal_audio_kit_publisher': 'operations',
        'personal_audio_kit_terms': ['induction receiver', 'neckloop'],
        'pickup_counter': 'field-log',
        'pickup_modes': ['staffed', 'locker'],
        'receiver_standard': 'loop_lending-office',
        'receiver_title': title or f'Induction Receiver · {identifier}',
        'reserved': reserved,
        'safe_until': 1796120000,
        'stop_sale': stop,
    }
    row.update(over)
    return row


def schedule_doc(*, opening=OPENING_TIGHT, main_seconds=MAIN_SECONDS,
                 horizon=ENCORE_HORIZON, encore_end=None, status='possible', records=None):
    doc = {
        'main_show': {'start_at': opening, 'end_at': opening + main_seconds},
        'encore': {'status': status, 'start_at': opening + main_seconds, 'end_at': encore_end},
    }
    if encore_end is None and status not in ('cancelled',):
        doc['encore']['horizon_seconds'] = horizon
    if records is not None:
        doc['records'] = records
    return doc


def run_plan(records, doc=None, *, options=None, rules=None, now=NOW):
    return plan_routing(records, doc or schedule_doc(), now=now,
                        options=options or {'venue': 'studio', 'minimum': 2, 'pickup_mode': 'staffed'},
                        rules=rules or RULES)


MAIN_HALL = kit_row('main-hall-a', desk='main-desk', walk=60.0, charge=90.0, minutes=190.0,
                    on_hand=6, reserved=1)  # 扣程后 170 分钟：够正场 150，不够 150+30
SIDE_HALL = kit_row('side-hall-b', desk='side-hall-desk', walk=600.0, charge=95.0, minutes=240.0,
                    on_hand=8, reserved=2, receiver_standard='loop_lending-satellite',
                    pickup_counter='publisher-register', location=[300, 120])  # 扣程后 218 分钟


class TestScheduleNormalization(TestCase):
    def test_unknown_encore_end_uses_bounded_horizon(self):
        schedule = parse_show_schedule(schedule_doc(), now=NOW, rules=RULES)
        self.assertEqual(schedule.main.duration_seconds, MAIN_SECONDS)
        self.assertFalse(schedule.encore.end_known)
        self.assertEqual(schedule.encore.duration_seconds, ENCORE_HORIZON)
        self.assertTrue(schedule.encore_active)
        self.assertEqual(schedule.full_evening_seconds, MAIN_SECONDS + ENCORE_HORIZON)

    def test_known_encore_end_is_used_exactly(self):
        end = OPENING_TIGHT + MAIN_SECONDS + 2400
        schedule = parse_schedule_doc(schedule_doc(encore_end=end), now=NOW, rules=RULES)
        self.assertTrue(schedule.encore.end_known)
        self.assertEqual(schedule.encore.duration_seconds, 2400)
        self.assertEqual(schedule.full_evening_seconds, MAIN_SECONDS + 2400)

    def test_cancelled_encore_does_not_extend_requirement(self):
        schedule = parse_show_schedule(schedule_doc(status='cancelled'), now=NOW, rules=RULES)
        self.assertFalse(schedule.encore_active)
        self.assertEqual(schedule.full_evening_seconds, MAIN_SECONDS)

    def test_future_schedule_record_is_masked_and_late_record_kept(self):
        records = [
            {'at': NOW - 10, 'received_at': NOW + 5, 'source': 'late-feed'},   # 请求后才到
            {'at': NOW - 200, 'received_at': NOW - 40, 'source': 'schedule-feed'},  # 晚到但已接收
        ]
        schedule = parse_show_schedule(schedule_doc(records=records), now=NOW, rules=RULES)
        self.assertEqual(schedule.future_record_count, 1)
        self.assertEqual(len(schedule.record_provenance), 1)
        self.assertEqual(schedule.record_provenance[0]['source'], 'schedule-feed')
        self.assertEqual(schedule.schedule_updated_at, NOW - 40)

    def test_invalid_schedule_is_rejected(self):
        with self.assertRaises(Rejected) as fault:
            parse_show_schedule({'main_show': {'start_at': NOW}}, now=NOW, rules=RULES)
        self.assertEqual(fault.exception.code, 'invalid-schedule')
        with self.assertRaises(Rejected) as fault:
            build_inline_plan({'query': 'neckloop', 'at': NOW, 'options': {}, 'records': []})
        self.assertEqual(fault.exception.code, 'schedule-required')


class TestRouteDecisionMatrix(TestCase):
    def test_tight_window_picks_fast_main_hall_for_main_segment(self):
        plan = run_plan([MAIN_HALL, SIDE_HALL], schedule_doc(opening=OPENING_TIGHT))
        self.assertEqual(plan['state'], 'preloan-offered')
        self.assertEqual(plan['routing_state'], 'order-decided')
        decision = plan['decision']
        self.assertEqual(decision['receiver_locker'], 'main-hall-a')
        self.assertEqual(decision['pickup_desk'], 'main-desk')
        self.assertTrue(decision['makes_opening'])
        self.assertEqual(decision['covered_segment'], 'main')
        self.assertEqual(decision['covered_until'], OPENING_TIGHT + MAIN_SECONDS)
        self.assertEqual(decision['covered_segments'], ['main-show'])

        side = next(c for c in plan['candidates'] if c['receiver_locker'] == 'side-hall-b')
        self.assertFalse(side['orderable'])
        self.assertIn('misses-opening', side['reasons'])
        # 偏厅电池确实有余量：仅从电量看能覆盖正场+加演，输在路程时间。
        self.assertEqual(side['runtime_coverage'], 'main-encore')
        self.assertEqual(plan['reasons']['misses-opening'], 1)

    def test_relaxed_window_routes_to_side_hall_for_main_and_encore(self):
        plan = run_plan([MAIN_HALL, SIDE_HALL], schedule_doc(opening=OPENING_RELAXED))
        decision = plan['decision']
        self.assertEqual(decision['receiver_locker'], 'side-hall-b')
        self.assertEqual(decision['pickup_desk'], 'side-hall-desk')
        self.assertEqual(decision['covered_segment'], 'main-encore')
        self.assertEqual(decision['covered_segments'], ['main-show', 'encore'])
        # 加演结束时间未定：只承诺正场结束 + 规划余量的保守边界。
        self.assertFalse(decision['encore_end_known'])
        self.assertEqual(decision['covered_until'], OPENING_RELAXED + MAIN_SECONDS + ENCORE_HORIZON)
        self.assertGreaterEqual(decision['timing_slack_seconds'], 300)

    def test_stopped_device_is_refused_even_with_full_battery(self):
        stopped = kit_row('stopped-full', stop=True, walk=10.0, charge=100.0, minutes=300.0)
        plan = run_plan([stopped, MAIN_HALL], schedule_doc(opening=OPENING_TIGHT))
        self.assertEqual(plan['decision']['receiver_locker'], 'main-hall-a')
        blocked = next(c for c in plan['candidates'] if c['receiver_locker'] == 'stopped-full')
        self.assertFalse(blocked['orderable'])
        self.assertEqual(blocked['lending_code'], 'stop-sale')
        self.assertIn('stop-sale', plan['reasons'])

    def test_capacity_shortfall_is_refused_regardless_of_battery(self):
        empty = kit_row('no-cap', walk=120.0, charge=100.0, minutes=300.0,
                        on_hand=3, reserved=3, quarantined=0)
        plan = run_plan([empty], schedule_doc(opening=OPENING_TIGHT))
        self.assertEqual(plan['state'], 'contact-front-desk')
        self.assertIsNone(plan['decision'])
        self.assertIsNotNone(plan['handoff'])
        blocked = plan['candidates'][0]
        self.assertEqual(blocked['lending_code'], 'insufficient-available-units')
        self.assertIn('insufficient-available-units', plan['reasons'])
        # 库存数照旧：规划结果只回读台账，不产生预留或扣减。
        self.assertEqual(plan['inventory']['no-cap']['on_hand'], 3)
        self.assertEqual(plan['inventory']['no-cap']['available'], 0)
        self.assertFalse(plan['inventory_reserved'])

    def test_malformed_battery_row_is_masked_not_poisoning(self):
        broken = kit_row('broken-battery', battery_charge_pct='unreadable')
        good = kit_row('good-one', walk=30.0, charge=90.0, minutes=190.0)
        plan = run_plan([broken, good], schedule_doc(opening=OPENING_TIGHT))
        self.assertEqual(plan['decision']['receiver_locker'], 'good-one')
        broken_view = next(c for c in plan['candidates'] if c['receiver_locker'] == 'broken-battery')
        self.assertFalse(broken_view['orderable'])
        self.assertIn('battery-runtime-unverified', broken_view['reasons'])
        self.assertIn('malformed-number', plan['reasons'])

    def test_pickup_buffer_is_a_hard_timing_boundary(self):
        doc = schedule_doc(opening=OPENING_TIGHT)  # 主厅路程 60s
        on_boundary = run_plan([MAIN_HALL], doc,
                               options={'venue': 'studio', 'minimum': 1, 'pickup_mode': 'staffed',
                                        'pickup_buffer_seconds': 120})
        self.assertEqual(on_boundary['decision']['receiver_locker'], 'main-hall-a')
        too_much_buffer = run_plan([MAIN_HALL], doc,
                                   options={'venue': 'studio', 'minimum': 1, 'pickup_mode': 'staffed',
                                            'pickup_buffer_seconds': 121})
        self.assertEqual(too_much_buffer['state'], 'contact-front-desk')
        self.assertIn('misses-opening', too_much_buffer['reasons'])

    def test_permuting_records_keeps_the_same_decision_and_order(self):
        doc = schedule_doc(opening=OPENING_RELAXED)
        first = run_plan([MAIN_HALL, SIDE_HALL], doc)
        second = run_plan([SIDE_HALL, MAIN_HALL], doc)
        self.assertEqual([c['receiver_locker'] for c in first['candidates']],
                         [c['receiver_locker'] for c in second['candidates']])
        self.assertEqual(first['decision']['receiver_locker'], second['decision']['receiver_locker'])
        self.assertEqual(first['receipt'], second['receipt'])

    def test_plan_does_not_mutate_input_records(self):
        records = [dict(MAIN_HALL)]
        run_plan(records, schedule_doc())
        self.assertEqual(records[0]['on_hand'], 6)
        self.assertNotIn('_revision', records[0])


class TestShippedScenarioFiles(TestCase):
    def test_three_narrative_scenarios_match_the_story(self):
        first = build_inline_plan(json.loads((SCENARIO_DIR / 'routing_scenario_1_main_hall.json').read_text(encoding='utf-8')))
        self.assertEqual(first['state'], 'preloan-offered')
        self.assertEqual(first['decision']['receiver_locker'], 'main-hall-a')
        self.assertEqual(first['decision']['covered_segment'], 'main')
        self.assertIn('misses-opening', first['reasons'])

        second = build_inline_plan(json.loads((SCENARIO_DIR / 'routing_scenario_2_side_encore.json').read_text(encoding='utf-8')))
        self.assertEqual(second['decision']['receiver_locker'], 'side-hall-b')
        self.assertEqual(second['decision']['covered_segment'], 'main-encore')

        third = build_inline_plan(json.loads((SCENARIO_DIR / 'routing_scenario_3_manual.json').read_text(encoding='utf-8')))
        self.assertEqual(third['state'], 'contact-front-desk')
        self.assertIsNone(third['decision'])
        self.assertTrue(third['handoff']['team'])
        self.assertIn('stop-sale', third['reasons'])
        self.assertIn('insufficient-available-units', third['reasons'])


class TestCatalogIntegration(CatalogCase):
    def catalog_schedule(self, *, opening=1796100300, main_end=1796109300, horizon=1200):
        return {
            'main_show': {'start_at': opening, 'end_at': main_end},
            'encore': {'status': 'possible', 'start_at': main_end, 'end_at': None,
                       'horizon_seconds': horizon},
            'records': [{'at': self.kit_as_of - 100, 'received_at': self.kit_as_of - 30,
                         'source': 'schedule-feed'}],
        }

    def test_seed_catalog_picks_reachable_encore_route(self):
        body = self.kit_request_body()
        body['request_id'] = 'schedule-catalog-test'
        body['schedule'] = self.catalog_schedule()
        plan = self.portal.plan_show(body, self.reader)
        self.assertEqual(plan['release'], 1)
        self.assertEqual(plan['state'], 'preloan-offered')
        self.assertEqual(plan['decision']['receiver_locker'], 'loop-clip-b')
        self.assertEqual(plan['decision']['pickup_desk'], 'support-desk')
        self.assertEqual(plan['decision']['covered_segment'], 'main-encore')
        booth = next(c for c in plan['candidates'] if c['receiver_locker'] == 'loop-booth-c')
        self.assertIn('misses-opening', booth['reasons'])
        # 库存数照旧：规划后重新读快照，数量与发布行一致，版本未推进。
        fresh = self.portal.kit_registry.kit_snapshot()
        self.assertEqual(fresh.kit_head_version, 1)
        desk_a = next(r for r in fresh.personal_audio_kit_records if r['id'] == 'loop-desk-a')
        self.assertEqual((desk_a['on_hand'], desk_a['reserved'], desk_a['quarantined']), (8, 3, 0))
        self.assertEqual(plan['inventory']['loop-desk-a']['available'], 5)

    def test_tight_catalog_schedule_falls_back_to_main_desk_for_main(self):
        body = self.kit_request_body()
        body['schedule'] = self.catalog_schedule(opening=1796100180, main_end=1796109180, horizon=1800)
        plan = self.portal.plan_show(body, self.reader)
        self.assertEqual(plan['decision']['receiver_locker'], 'loop-desk-a')
        self.assertEqual(plan['decision']['pickup_desk'], 'main-desk')
        self.assertEqual(plan['decision']['covered_segment'], 'main')

    def test_incident_publication_drives_manual_handoff(self):
        self.portal.kit_registry.publish(self.sample['incident'])
        body = self.kit_request_body()
        body['schedule'] = self.catalog_schedule()
        plan = self.portal.plan_show(body, self.reader)
        self.assertEqual(plan['state'], 'contact-front-desk')
        self.assertIsNone(plan['decision'])
        self.assertIsNotNone(plan['handoff'])

    def test_schedule_is_attached_to_reservable_response(self):
        ticket = self.perform(request_id='embed-schedule-plan',
                              options={'schedule': self.catalog_schedule()})
        self.assertEqual(ticket['state'], 'preloan-offered')
        self.assertIn('schedule_plan', ticket)
        self.assertEqual(ticket['schedule_plan']['decision']['receiver_locker'], 'loop-clip-b')
        # 不带排期的既有请求不附加规划块，保持原回执形状。
        plain = self.perform(request_id='without-schedule-plan')
        self.assertNotIn('schedule_plan', plain)


class TestPlanHttpRoute(CatalogCase):
    def setUp(self):
        super().setUp()
        authority = Credentials('plan-route-key', ())
        self.http = make_server(self.portal, credentials=authority)
        thread = Thread(target=self.http.serve_forever, kwargs={'poll_interval': .01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 1)
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)
        self.origin = f'http://127.0.0.1:{self.http.server_port}'

    def test_plan_endpoint_serves_scenario_file(self):
        body = (SCENARIO_DIR / 'routing_scenario_1_main_hall.json').read_text(encoding='utf-8')
        request = Request(self.origin + '/api/show/plan', data=body.encode('utf-8'),
                          headers={'Content-Type': 'application/json'})
        with urlopen(request, timeout=3) as response:
            self.assertEqual(response.status, 200)
            result = json.load(response)
        self.assertEqual(result['state'], 'preloan-offered')
        self.assertEqual(result['decision']['receiver_locker'], 'main-hall-a')

    def test_plan_endpoint_rejects_missing_schedule(self):
        connection = HTTPConnection('127.0.0.1', self.http.server_port, timeout=3)
        self.addCleanup(connection.close)
        connection.request('POST', '/api/show/plan',
                           body=json.dumps({'query': 'neckloop', 'at': NOW}).encode(),
                           headers={'Content-Type': 'application/json'})
        response = connection.getresponse()
        self.assertEqual(response.status, 422)
        self.assertEqual(json.load(response)['error'], 'schedule-required')
