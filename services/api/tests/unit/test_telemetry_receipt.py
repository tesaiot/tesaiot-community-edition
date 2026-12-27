# SPDX-License-Identifier: Apache-2.0
# ruff: noqa: F811 (a pytest fixture imported from the neighbouring test is meant)
"""The contract of a reading a device keeps until it is told it is stored."""
import json
import types
from datetime import datetime, timedelta, timezone

import pytest

from test_relay_batch import Database, Msg, SERVICES, Series, bridge, load, relay  # noqa: F401

times = load('device_time_under_test', SERVICES / 'api' / 'api' / 'utils' / 'device_time.py')


def now(**ago):
    return datetime.now(timezone.utc) - timedelta(**ago)


class Receipts(Series):
    """As the time series does it: a receipt is taken once, with its rows."""
    def __init__(self):
        super().__init__()
        self.taken, self.fails = set(), False

    def __call__(self, rows):
        if self.down:
            raise RuntimeError('not available')
        outcomes = []
        for row in rows:
            if self.fails:
                outcomes.append('failed')
            elif row['receipt'] and row['receipt'] in self.taken:
                outcomes.append('present')
            else:
                self.taken.add(row['receipt'])
                self.rows.append((row['device_id'], row['timestamp'], row['data']))
                outcomes.append('written')
        return outcomes


def message(seq, key=None, value=1, moment=None, device='a', receipt=None):
    body = {'device_id': device, 'data': {'v': value},
            'device_timestamp': (moment or now(minutes=1)).isoformat(),
            'receipt': receipt if receipt is not None else {'log': 'a3f9c1', 'seq': seq}}
    return {'key': key or f'k{seq}-{value}', 'body': body}


def validate(body):
    if not body.get('data'):
        return False, 'data field is required', None
    received = datetime.now(timezone.utc)
    return True, None, {'device_id': body['device_id'], 'data': body['data'], 'metadata': {},
                        'timestamp': times.resolve_time(body.get('device_timestamp'), received)[0],
                        'received_at': received}


def send(db, series, messages):
    added = []
    results = relay.store(
        db, messages, validate, lambda device: device is not None,
        lambda r: (r['data'], r['metadata']), series, lambda name: None, added.extend,
        judge_time=lambda body: times.refusal(body.get('device_timestamp'), datetime.now(timezone.utc)),
        receipt_recorded=lambda receipt: receipt in series.taken)
    return results, added


def acks(results):
    return [result.get('ack') for result in results]


def test_a_stored_reading_is_answered_and_sending_it_again_adds_nothing():
    db, series = Database(), Receipts()
    first, _ = send(db, series, [message(1)])
    # sent again as a new MQTT message: another key, no dup flag
    again, added = send(db, series, [message(1, key='other')])
    assert acks(first) == acks(again) == [{'log': 'a3f9c1', 'seq': 1}]
    assert len(db.telemetry.documents) == len(series.rows) == 1 and added == []


def test_the_same_reading_twice_in_one_batch_is_stored_once():
    db, series = Database(), Receipts()
    results, _ = send(db, series, [message(1), message(1, key='other')])
    assert acks(results) == [{'log': 'a3f9c1', 'seq': 1}] * 2
    assert len(db.telemetry.documents) == len(series.rows) == 1


def test_stopped_between_the_two_stores_the_next_sending_completes_both_once():
    db, series = Database(), Receipts()
    series.down = True
    with pytest.raises(RuntimeError):
        send(db, series, [message(1)])
    assert len(db.telemetry.documents) == 1 and series.rows == []
    series.down = False
    results, _ = send(db, series, [message(1, key='other', value=2)])
    assert acks(results) == [{'log': 'a3f9c1', 'seq': 1}]
    assert len(db.telemetry.documents) == len(series.rows) == 1
    assert series.rows[0][2] == {'v': 1}  # both hold what was stored first


def test_nothing_is_answered_while_the_graph_rows_cannot_be_written():
    db, series = Database(), Receipts()
    series.fails = True
    results, _ = send(db, series, [message(1)])
    assert acks(results) == [None]


@pytest.mark.parametrize('moment, why', [
    (lambda: now(days=8).isoformat(), 'too_old'),
    (lambda: now(hours=-1).isoformat(), 'bad_time'),
    (lambda: now(minutes=1).replace(tzinfo=None).isoformat(), 'bad_time'),
    (lambda: 'yesterday', 'bad_time'),
    (lambda: None, 'bad_time'),
])
def test_a_time_that_would_be_replaced_is_refused_instead(moment, why):
    db, series = Database(), Receipts()
    entry = message(5)
    entry['body']['device_timestamp'] = moment()
    results, _ = send(db, series, [entry])
    assert acks(results) == [{'log': 'a3f9c1', 'seq': 5, 'why': why}]
    assert db.telemetry.documents == [] and series.rows == []


def test_a_repeat_whose_mongodb_row_has_expired_is_answered_as_stored():
    db, series = Database(), Receipts()
    send(db, series, [message(1, moment=now(days=6))])
    db.telemetry.documents.clear()
    results, added = send(db, series, [message(1, key='other', moment=now(days=31))])
    assert acks(results) == [{'log': 'a3f9c1', 'seq': 1}]
    assert db.telemetry.documents == [] and len(series.rows) == 1 and added == []


def test_a_reading_stored_long_ago_is_still_answered_as_stored():
    db, series = Database(), Receipts()
    send(db, series, [message(1, moment=now(days=6))])
    results, _ = send(db, series, [message(1, key='other', moment=now(days=8))])
    assert acks(results) == [{'log': 'a3f9c1', 'seq': 1}]


@pytest.mark.parametrize('receipt', [
    'x', 7, [], {}, {'log': 'a'}, {'seq': 1}, {'log': '', 'seq': 1}, {'log': 'a b', 'seq': 1},
    {'log': 'a' * 65, 'seq': 1}, {'log': 'a', 'seq': -1}, {'log': 'a', 'seq': 2 ** 53 + 1},
    {'log': 'a', 'seq': 1.0}, {'log': 'a', 'seq': True}, {'log': 'a', 'seq': '1'}])
def test_a_receipt_not_in_the_agreed_form_is_not_stored(receipt):
    db, series = Database(), Receipts()
    results, _ = send(db, series, [message(1, receipt=receipt)])
    assert acks(results) == [{'why': 'bad_receipt'}]
    assert db.telemetry.documents == [] and series.rows == []


def test_values_the_time_series_can_never_hold_are_refused_and_kept_nowhere():
    db = Database()
    results, added = send(db, lambda rows: ['unstorable'] * len(rows), [message(1)])
    assert added == []  # no record of the device follows a refused reading
    assert acks(results) == [{'log': 'a3f9c1', 'seq': 1, 'why': 'bad_data'}]
    assert db.telemetry.documents == []


def test_a_record_that_cannot_be_asked_holds_back_only_that_reading():
    db, series = Database(), Receipts()

    def fail(receipt):
        raise RuntimeError('down')

    results = relay.store(db, [message(1, moment=now(days=8)), message(2)], validate, lambda d: d is not None,
                          lambda r: (r['data'], {}), series, lambda name: None, lambda added: None,
                          judge_time=lambda body: times.refusal(body['device_timestamp'], datetime.now(timezone.utc)),
                          receipt_recorded=fail)
    assert acks(results) == [None, {'log': 'a3f9c1', 'seq': 2}]


@pytest.mark.parametrize('device, answered', [('a', True), ('nobody', False)])
def test_no_values_is_answered_only_to_a_known_device(device, answered):
    entry = message(1, device=device)
    entry['body']['data'] = {}
    results, _ = send(Database(), Receipts(), [entry])
    assert acks(results) == [{'log': 'a3f9c1', 'seq': 1, 'why': 'bad_data'} if answered else None]


def test_an_unknown_device_is_told_nothing():
    results, _ = send(Database(), Receipts(), [message(1, device='nobody')])
    assert acks(results) == [None] and results[0]['status'] == 'rejected'


def test_the_bridge_keeps_the_receipt_out_of_the_values(bridge):
    instance = bridge
    body = instance.telemetry_body('a', {'v': 1, 'receipt': {'log': 'x', 'seq': 2}})
    assert body['data'] == {'v': 1} and body['receipt'] == {'log': 'x', 'seq': 2}
    # without a receipt, "seq" and "log" are values like any other
    body = instance.telemetry_body('a', {'seq': 7, 'log': 'z'})
    assert body['data'] == {'seq': 7, 'log': 'z'} and 'receipt' not in body


def test_the_bridge_answers_each_device_after_the_api_stored(bridge):
    instance = bridge
    pending = [(0, Msg(mid, topic=f'device/{name}/telemetry'), {}) for mid, name in enumerate('aaaba')]
    instance.answer(pending, [{'ack': {'log': 'x', 'seq': 1}}, {'ack': {'log': 'x', 'seq': 2}},
                              {'ack': {'log': 'x', 'seq': 3, 'why': 'too_old'}},
                              {'ack': {'why': 'bad_receipt'}}, {'status': 'stored'}])
    published = [(topic, json.loads(body)) for topic, body in instance.ack_queue]
    assert published == [
        ('device/a/commands/telemetry_ack', {'log': 'x', 'stored': [1, 2]}),
        ('device/a/commands/telemetry_ack', {'log': 'x', 'refused': [3], 'why': 'too_old'}),
        ('device/b/commands/telemetry_ack', {'log': None, 'refused': [], 'why': 'bad_receipt'})]


def test_answers_beyond_the_limit_drop_the_oldest(bridge):
    for seq in range(1100):
        bridge.answer([(0, Msg(1), {})], [{'ack': {'log': 'x', 'seq': seq}}])
    assert len(bridge.ack_queue) == 1000 and '"stored":[100]' in bridge.ack_queue[0][1]


def test_a_refused_publish_waits_longer_each_time_and_is_then_sent(bridge, monkeypatch):
    clock, waits, tries = [0.0], [], []
    globals_ = type(bridge).answer_loop.__globals__
    monkeypatch.setattr(globals_['time'], 'monotonic', lambda: clock[0])
    monkeypatch.setattr(globals_['time'], 'sleep', lambda seconds: clock.__setitem__(0, clock[0] + 1))
    monkeypatch.setitem(globals_, 'mqtt', types.SimpleNamespace(MQTT_ERR_SUCCESS=0))
    bridge.answer_client = lambda: types.SimpleNamespace(loop=lambda seconds: 0)

    def publish(client, topic, payload):
        tries.append(clock[0])
        if len(tries) < 8:
            return False
        bridge.running = False
        return True

    bridge.publish_answer = publish
    bridge.ack_queue.append(('device/a/commands/telemetry_ack', '{}'))
    bridge.answer_loop()
    waits = [b - a for a, b in zip(tries, tries[1:])]
    assert waits == [1, 2, 4, 8, 16, 30, 30] and not bridge.ack_queue


def test_a_number_no_database_can_hold_is_refused_before_the_writers():
    db, series = Database(), Receipts()
    results, _ = send(db, series, [message(1, value=10 ** 400)])
    assert acks(results) == [{'log': 'a3f9c1', 'seq': 1, 'why': 'bad_data'}]
    assert db.telemetry.documents == [] and series.rows == []


def test_records_follow_the_stored_readings_even_if_removing_a_refused_one_fails():
    db, added = Database(), []

    def fail(query):
        raise RuntimeError('down')

    db.telemetry.delete_many = fail
    with pytest.raises(RuntimeError):
        relay.store(db, [message(1), message(2)], validate, lambda d: d is not None, lambda r: (r['data'], {}),
                    lambda rows: ['written', 'unstorable'], lambda name: None, added.extend)
    assert [reading['receipt'][2] for reading in added] == [1]
