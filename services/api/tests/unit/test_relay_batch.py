# SPDX-License-Identifier: Apache-2.0
"""Readings from the MQTT bridge in batches: stored once, acknowledged only when stored."""
import json
import hmac
import hashlib
import base64
import importlib.util
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

import pytest

SERVICES = Path(__file__).resolve().parents[3]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


relay = load('relay_ingest_under_test', SERVICES / 'api' / 'api' / 'services' / 'relay_ingest.py')


class Collection:
    def __init__(self, documents=()):
        self.documents = list(documents)
        self.lookup_error = None

    def find(self, query):
        def match(document):
            return all(document.get(field) in rule['$in'] if '$in' in rule else document[field] >= rule['$gte']
                       for field, rule in query.items())
        return [document for document in self.documents if match(document)]

    def find_one(self, query, sort=None, max_time_ms=None):
        if self.lookup_error:
            raise self.lookup_error
        def holds(document, field, rule):
            if field == '$or':
                return any(all(holds(document, f, r) for f, r in option.items()) for option in rule)
            if isinstance(rule, dict) and '$exists' in rule:
                return (field in document) == rule['$exists']
            return document.get(field) == rule
        rows = [document for document in self.documents
                if all(holds(document, field, rule) for field, rule in query.items())]
        if sort:  # all descending; of equal times the one stored last comes first
            rows = sorted(reversed(rows), key=lambda document: [document[field] for field, _ in sort], reverse=True)
        return rows[0] if rows else None

    def insert_many(self, documents, ordered=True):
        self.documents.extend(documents)

    def create_index(self, *args, **kwargs):
        pass

    def delete_many(self, query):
        gone = self.find(query)
        self.documents = [document for document in self.documents if document not in gone]

    def update_many(self, query, change):
        for document in self.find(query):
            for field in change['$unset']:
                document.pop(field, None)


class Database:
    def __init__(self):
        self.devices = Collection([{'device_id': 'a', 'organization_id': 'o1'},
                                   {'device_id': 'other', 'organization_id': 'o2'}])
        self.telemetry = Collection()


class Series:
    def __init__(self):
        self.rows, self.down = [], False

    def __call__(self, rows):
        if self.down:
            raise RuntimeError('not available')
        outcomes = []
        for row in rows:
            same = (row['device_id'], row['timestamp'], row['data'])
            if row['check'] and same in self.rows:
                outcomes.append('present')
            else:
                self.rows.append(same)
                outcomes.append('written')
        return outcomes


def validate(body):
    if not body.get('data'):
        return False, 'data field is required', None
    return True, None, {'device_id': body['device_id'], 'data': body['data'], 'metadata': {},
                        'timestamp': body.get('device_timestamp') or datetime.now(timezone.utc),
                        'received_at': datetime.now(timezone.utc)}


def message(key, device='a', value=1, redelivery=False, delivery=None, dup=False):
    return {'key': key, 'redelivery': redelivery, 'delivery': delivery, 'dup': dup,
            'body': {'device_id': device, 'data': {'v': value}}}


dropped = []


def send(db, series, messages, may_send=lambda device: True):
    added = []
    results = relay.store(db, messages, validate, may_send, lambda r: (r['data'], r['metadata']), series,
                          dropped.append, added.extend)
    return results, added


def statuses(results):
    return [result['status'] for result in results]


def test_every_reading_is_answered_in_order():
    db, series = Database(), Series()
    bad = {'key': 'k2', 'body': {'device_id': 'a', 'data': {}}}
    results, added = send(db, series, [message('k1'), bad, {'body': {}}, message('k3', value=3)])
    assert statuses(results) == ['stored', 'rejected', 'rejected', 'stored']
    assert [d['data'] for d in db.telemetry.documents] == [{'v': 1}, {'v': 3}]
    assert len(added) == len(series.rows) == 2
    assert 'a' in dropped  # the read routes forget what they cached


def test_a_device_the_sender_may_not_write_for_is_refused():
    db, series = Database(), Series()
    results, _ = send(db, series, [message('k1'), message('k2', device='other')],
                      may_send=lambda device: device['organization_id'] == 'o1')
    assert statuses(results) == ['stored', 'rejected']
    assert [d['device_id'] for d in db.telemetry.documents] == ['a']


def test_a_repeat_is_not_written_twice():
    db, series = Database(), Series()
    send(db, series, [message('k1')])
    results, added = send(db, series, [message('k1', redelivery=True)])
    assert statuses(results) == ['stored'] and added == []
    assert len(db.telemetry.documents) == len(series.rows) == 1


def test_equal_values_that_are_not_a_repeat_are_both_kept():
    db, series = Database(), Series()
    send(db, series, [message('k1', delivery='p1')])
    # a later message with the same packet id and values, sent again by the bridge
    results, _ = send(db, series, [message('k2', delivery='p1', redelivery=True)])
    assert statuses(results) == ['stored']
    assert len(db.telemetry.documents) == len(series.rows) == 2


def test_a_message_the_broker_delivers_again_after_a_restart_is_not_written_twice():
    db, series = Database(), Series()
    send(db, series, [message('before-restart', delivery='p1')])
    send(db, series, [message('after-restart', delivery='p1', dup=True)])
    assert len(db.telemetry.documents) == len(series.rows) == 1


def test_a_value_the_database_cannot_hold_stops_only_that_reading():
    db, series = Database(), Series()
    results, _ = send(db, series, [message('k1'), message('k2', value=2 ** 64), message('k3', value='\ud800'),
                                   message('k4', value=4)])
    assert statuses(results) == ['stored', 'rejected', 'rejected', 'stored']


def test_the_records_of_a_device_follow_even_while_the_time_series_store_is_down():
    db, series = Database(), Series()
    series.down = True
    added = []
    with pytest.raises(RuntimeError):
        relay.store(db, [message('k1')], validate, lambda d: True, lambda r: (r['data'], r['metadata']),
                    series, dropped.append, added.extend)
    assert len(added) == 1


def test_when_the_time_series_store_is_down_nothing_is_reported_stored_and_the_retry_completes():
    db, series = Database(), Series()
    series.down = True
    with pytest.raises(RuntimeError):
        send(db, series, [message('k1')])
    series.down = False
    results, added = send(db, series, [message('k1', redelivery=True)])
    assert statuses(results) == ['stored'] and added == []  # the device was recorded the first time
    assert len(db.telemetry.documents) == len(series.rows) == 1


class Msg:
    def __init__(self, mid, payload=b'{"v": 1}', dup=False, topic='device/a/telemetry'):
        self.mid, self.payload, self.dup, self.topic, self.qos = mid, payload, dup, topic, 1


@pytest.fixture
def bridge(monkeypatch):
    requests = types.ModuleType('requests')
    requests.exceptions = types.SimpleNamespace(Timeout=TimeoutError, ConnectionError=ConnectionError)
    paho = types.ModuleType('paho')
    paho.mqtt = types.ModuleType('paho.mqtt')
    paho.mqtt.client = types.ModuleType('paho.mqtt.client')
    for name, module in (('requests', requests), ('paho', paho),
                         ('paho.mqtt', paho.mqtt), ('paho.mqtt.client', paho.mqtt.client)):
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setenv('BRIDGE_API_USER', 'bridge@localhost')
    monkeypatch.setenv('BRIDGE_API_PASSWORD', 'not-a-real-password')
    module = load('bridge_under_test_batch', SERVICES / 'mqtt-bridge' / 'mqtt_telemetry_bridge.py')
    monkeypatch.setattr(module.signal, 'signal', lambda *a: None)
    monkeypatch.setattr(module.time, 'sleep', lambda seconds: None)
    instance = module.MQTTTelemetryBridge()
    instance.running = True
    instance.acked, instance.sent, instance.answers = [], [], []
    instance.client = types.SimpleNamespace(ack=lambda mid, qos: instance.acked.append(mid))

    def api_request(method, url, payload, timeout=10):
        instance.sent.append([(item['key'], item['redelivery']) for item in payload['messages']])
        instance.settled = payload.get('settled', [])
        answer = instance.answers.pop(0)
        if answer is None:
            assert instance.acked == [], 'acknowledged before the API stored it'
            raise ConnectionError()
        return types.SimpleNamespace(status_code=200, json=lambda: {'results': [{'status': s} for s in answer]})

    instance.api_request = api_request
    return instance


def test_a_reading_the_api_cannot_take_does_not_hold_back_the_others(bridge):
    bridge.receive(Msg(1))
    bridge.receive(Msg(2))

    def api_request(method, url, payload, timeout=10):
        keys = [item['body']['device_id'] for item in payload['messages']]
        bad = any(item['body']['data'] == {'v': 1} and len(payload['messages']) > 0 and item['key'] == first
                  for item in payload['messages'])
        return types.SimpleNamespace(status_code=413 if bad else 200,
                                     json=lambda: {'results': [{'status': 'stored'} for _ in keys]})

    batch = queued(bridge)
    first = batch[0][2]
    bridge.api_request = api_request
    bridge.forward(batch)
    assert sorted(bridge.acked) == [1, 2] and bridge.errors == 1 and bridge.messages_forwarded == 1


def test_qos_0_messages_do_not_fill_the_memory(bridge, monkeypatch):
    monkeypatch.setitem(bridge.receive.__globals__, 'MAX_WAITING', 2)
    for _ in range(5):
        msg = Msg(0)
        msg.qos = 0
        bridge.receive(msg)
    assert len(queued(bridge)) == 2 and bridge.dropped == 3


def queued(instance):
    batch = []
    while not instance.inbox.empty():
        batch.append(instance.inbox.get())
    return batch


def test_nothing_is_acknowledged_until_the_api_stored_it(bridge):
    for mid in (1, 2):
        bridge.receive(Msg(mid))
    bridge.answers = [None, ['stored', 'retry'], ['stored']]
    bridge.forward(queued(bridge))
    assert bridge.acked == [1, 2]
    keys = [key for key, _ in bridge.sent[0]]
    assert bridge.sent[1] == [(keys[0], True), (keys[1], True)]  # the same keys, marked as repeats
    assert bridge.sent[2] == [(keys[1], True)]


def test_a_message_that_can_never_be_stored_is_acknowledged_and_counted(bridge):
    bridge.receive(Msg(1, payload=b'not json'))
    bridge.forward(queued(bridge))
    assert bridge.acked == [1] and bridge.errors == 1 and bridge.sent == []


def test_a_copy_sent_again_while_in_hand_is_not_queued_twice(bridge):
    bridge.receive(Msg(1))
    bridge.receive(Msg(1, dup=True))
    assert len(queued(bridge)) == 1


def test_after_the_broker_lost_the_session_old_ids_are_not_acknowledged(bridge):
    bridge.receive(Msg(1))
    old = queued(bridge)
    bridge.new_session()
    bridge.answers = [['stored']]
    bridge.forward(old)
    assert bridge.acked == []


def test_the_client_id_stays_the_same_and_cannot_be_guessed(bridge):
    bridge.mqtt_password = 'one'
    first = bridge.client_id()
    assert bridge.client_id() == first and first != 'mqtt-bridge'
    bridge.mqtt_password = 'two'
    assert bridge.client_id() != first


def test_the_bridge_signs_in_with_a_token_made_from_its_password(bridge):
    bridge.mqtt_username, bridge.mqtt_password = 'mqtt-bridge', 'secret-a'
    header, claims, signature = bridge.mqtt_token().split('.')
    decode = lambda part: base64.urlsafe_b64decode(part + '=' * (-len(part) % 4))
    assert json.loads(decode(header))['alg'] == 'HS256' and json.loads(decode(claims)) == {'sub': 'mqtt-bridge'}
    assert decode(signature) == hmac.new(b'secret-a', f'{header}.{claims}'.encode(), hashlib.sha256).digest()
    bridge.mqtt_password = 'secret-b'
    assert bridge.mqtt_token().split('.')[2] != signature


def responses(bridge, decide):
    """The API answers each request by the values in it: 200 with all stored, or a status."""
    def api_request(method, url, payload, timeout=10):
        values = [item['body']['data']['v'] for item in payload['messages']]
        status = decide(values)
        return types.SimpleNamespace(status_code=status,
                                     json=lambda: {'results': [{'status': 'stored'} for _ in values]})
    bridge.api_request = api_request


def test_a_payload_that_cannot_be_sent_stops_only_itself(bridge):
    for mid, payload in enumerate((b'{"v": NaN}', b'{"v": 1e999}', b'[' * 100000 + b']' * 100000, b'{"v": 4}'), 1):
        bridge.receive(Msg(mid, payload=payload))
    bridge.answers = [['stored']]
    bridge.forward(queued(bridge))
    assert sorted(bridge.acked) == [1, 2, 3, 4] and bridge.errors == 3 and bridge.messages_forwarded == 1


def test_an_outage_that_answers_500_gives_nothing_up(bridge):
    for mid in (1, 2):
        bridge.receive(Msg(mid, payload=b'{"v": %d}' % mid))
    calls = []
    responses(bridge, lambda values: calls.append(values) or (500 if len(calls) < 100 else 200))
    bridge.forward(queued(bridge))
    assert sorted(bridge.acked) == [1, 2] and bridge.errors == 0 and bridge.messages_forwarded == 2


def test_a_reading_the_api_cannot_store_is_given_up_only_while_others_go_in(bridge, monkeypatch):
    bridge.receive(Msg(1, payload=b'{"v": 1}'))
    later = iter(range(2, 40))

    def newer(seconds):
        mid = next(later)
        bridge.receive(Msg(mid, payload=b'{"v": %d}' % mid))
        assert mid < 30, 'never given up'

    monkeypatch.setattr(bridge.send_readings.__globals__['time'], 'sleep', newer)
    responses(bridge, lambda values: 500 if 1 in values else 200)
    bridge.forward(queued(bridge))
    assert 1 in bridge.acked and bridge.errors == 1 and bridge.messages_forwarded == len(bridge.acked) - 1


def test_an_old_acknowledgement_is_reported_as_settled(bridge, monkeypatch):
    bridge.receive(Msg(1))
    bridge.answers = [['stored'], ['stored'], []]
    bridge.forward(queued(bridge))
    bridge.receive(Msg(2))
    bridge.forward(queued(bridge))
    assert bridge.settled == []  # too fresh to be sure the broker has it
    monkeypatch.setitem(bridge.post_readings.__globals__, 'SETTLE_AFTER', 0)
    bridge.post_readings([])
    assert len(bridge.settled) == 2 and not bridge.acked_deliveries


def test_a_settled_delivery_no_longer_counts_as_a_repeat():
    db, series = Database(), Series()
    send(db, series, [message('k1', delivery='p1')])
    relay.settle(db, ['p1', 7])
    send(db, series, [message('k2', delivery='p1', dup=True)])
    assert len(db.telemetry.documents) == len(series.rows) == 2


def test_a_reading_another_request_stored_first_keeps_its_time():
    db, series = Database(), Series()
    send(db, series, [message('k1')])
    stored_at = db.telemetry.documents[0]['timestamp']

    def already_there(documents, ordered=True):
        raise relay.BulkWriteError({'writeErrors': [{'index': 0, 'code': 11000}]})

    db.telemetry.insert_many = already_there
    send(db, series, [message('k1')])  # arrived while the first was still being served
    assert series.rows[-1][1] == stored_at and len(series.rows) == 1


def test_the_bridge_is_healthy_only_while_connected_and_subscribed(bridge, monkeypatch):
    touched = []
    monkeypatch.setitem(bridge.subscribe_all.__globals__, 'touch_health_file', lambda: touched.append(1))
    mids = iter(range(1, 50))
    connected = [True]
    bridge.client = types.SimpleNamespace(subscribe=lambda topic, qos: (0, next(mids)),
                                          is_connected=lambda: connected[0])
    bridge.subscribe_all(bridge.client)
    asked = sorted(bridge.awaiting)
    assert len(asked) == 9 and not bridge.healthy_now()
    for mid in asked[:-1]:
        bridge.subscription_answered(mid, [1])
    bridge.subscription_answered(asked[-1], [128])  # refused
    assert not bridge.healthy_now() and not touched
    bridge.subscription_answered(asked[-1], [1])
    assert bridge.healthy_now() and touched
    connected[0] = False
    assert not bridge.healthy_now()


# a retained message is handed over again each time the bridge subscribes

def retained(key, value=1, device='a', topic='device/a/telemetry', **more):
    item = message(key, device=device, value=value, **more)
    item.update(topic=topic, retained=True)
    return item


def live(key, value=1, device='a', topic='device/a/telemetry'):
    item = message(key, device=device, value=value)
    item.update(topic=topic, retained=False)
    return item


def test_a_retained_message_handed_over_at_every_restart_adds_no_row():
    db, series = Database(), Series()
    send(db, series, [live('k1', value=7)])
    for restart in range(2):
        results, added = send(db, series, [retained(f'r{restart}', value=7)])
        assert statuses(results) == ['stored'] and added == []   # answered, so the broker lets go of it
    assert len(db.telemetry.documents) == len(series.rows) == 1


def test_a_retained_message_that_is_the_first_of_its_topic_is_stored_once():
    db, series = Database(), Series()
    send(db, series, [retained('r0', value=7)])
    send(db, series, [retained('r1', value=7)])
    send(db, series, [retained('r2', value=7)])
    assert len(db.telemetry.documents) == len(series.rows) == 1


def test_a_value_sent_while_the_bridge_was_down_is_stored_once():
    db, series = Database(), Series()
    send(db, series, [live('k1', value=7)])
    send(db, series, [retained('r0', value=8)])    # the device sent 8 while the bridge was away
    send(db, series, [retained('r1', value=8)])    # the next restart hands over the same message
    assert [d['data'] for d in db.telemetry.documents] == [{'v': 7}, {'v': 8}]
    assert len(series.rows) == 2


def test_a_constant_value_that_is_not_retained_is_stored_every_time():
    db, series = Database(), Series()
    for index in range(3):
        send(db, series, [live(f'k{index}', value=7)])
    assert len(db.telemetry.documents) == len(series.rows) == 3
    send(db, series, [retained('r0', value=7)])    # and the retained copy of that value still adds nothing
    assert len(db.telemetry.documents) == len(series.rows) == 3


def test_a_retained_message_is_compared_with_its_own_topic_and_device():
    db, series = Database(), Series()
    send(db, series, [live('k1', value=7, topic='device/a/telemetry')])
    send(db, series, [retained('r1', value=7, topic='device/a/telemetry/other')])  # last row of that topic: none
    assert len(db.telemetry.documents) == 2   # (a row without a topic would count for every topic; this one has one)
    db.devices.documents.append({'device_id': 'b', 'organization_id': 'o1'})
    send(db, series, [retained('r2', value=7, device='b', topic='device/b/telemetry')])
    assert len(db.telemetry.documents) == 3


def test_a_row_made_before_topics_were_kept_counts_for_the_retained_message():
    db, series = Database(), Series()
    send(db, series, [message('k1', value=7)])    # no topic: as 1.5.0 and 1.5.1 before this change stored it
    send(db, series, [retained('r1', value=7)])
    assert len(db.telemetry.documents) == 1
    assert 'relay_topic' not in db.telemetry.documents[0]


def retained_at(key, moment, value=1):
    item = retained(key, value=value)
    item['body']['device_timestamp'] = moment
    return item


def test_a_retained_message_older_than_the_last_row_is_stored_once():
    db, series = Database(), Series()
    newer = datetime(2026, 12, 22, 10, 0, 5, tzinfo=timezone.utc)
    older = datetime(2026, 12, 22, 10, 0, 0, tzinfo=timezone.utc)
    first = retained_at('r0', newer, value=2)
    first['retained'] = False   # the device's live reading
    send(db, series, [first])
    for restart in range(3):    # the device sent a reading at 10:00:00 while the bridge was down; it is handed over at every restart
        send(db, series, [retained_at(f'r{restart + 1}', older, value=1)])
    assert [d['data'] for d in db.telemetry.documents] == [{'v': 2}, {'v': 1}]
    assert len(series.rows) == 2


def test_a_failed_look_up_stores_the_reading_and_the_batch_succeeds():
    db, series = Database(), Series()
    send(db, series, [live('k1', value=7)])
    db.telemetry.lookup_error = TimeoutError('operation exceeded time limit')
    results, added = send(db, series, [retained('r0', value=7), live('k2', value=8)])
    assert statuses(results) == ['stored', 'stored']
    assert len(db.telemetry.documents) == len(series.rows) == 3   # stored as before: the check is only a saving
    assert len(added) == 2


@pytest.mark.parametrize('order', (('inactive', 'active'), ('active', 'inactive')))
def test_of_two_records_with_one_secure_element_the_one_in_service_counts(order):
    db, series = Database(), Series()
    db.devices.documents += [{'device_id': f'board-{status}', 'trustm_uid': 'ab12', 'status': status,
                              'organization_id': 'o1'} for status in order]
    results = relay.store(db, [message('k1', device='AB12')], validate, lambda device: device is not None,
                          lambda r: (r['data'], r['metadata']), series, dropped.append, lambda added: None,
                          out_of_service=lambda device: device['status'] != 'active')
    assert statuses(results) == ['stored']
