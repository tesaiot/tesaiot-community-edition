# SPDX-License-Identifier: Apache-2.0
"""The MQTT bridge and retained messages.

When the bridge subscribes, the broker hands over the retained message of each
topic. The bridge passes on that it is retained and from which topic, so the API
can leave out a reading it already has; a retained status must not make the
device look as if it had just been seen; a retained heartbeat says nothing about now.
"""
import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest

BRIDGE = Path(__file__).resolve().parents[3] / 'mqtt-bridge' / 'mqtt_telemetry_bridge.py'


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
    spec = importlib.util.spec_from_file_location('bridge_retained_under_test', BRIDGE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.signal, 'signal', lambda *a: None)
    instance = module.MQTTTelemetryBridge()
    instance.sent, instance.acked = [], []
    instance.ack = lambda session, msg: instance.acked.append(msg.topic)

    class Answer:
        status_code = 200

        def __init__(self, body=None, status_code=200):
            self.body, self.status_code = body, status_code

        def json(self):
            return self.body

    # what the light read (GET ...?fields=metadata) answers; a test replaces `read`
    instance.device = {'device_id': 'a', 'metadata': {'certificate_algorithm': 'ECC-P256'}}
    instance.read = lambda: Answer(instance.device)
    instance.timeouts = []

    def api_request(method, url, payload, timeout=10):
        instance.sent.append((method, url, payload))
        instance.timeouts.append((method, timeout))
        return instance.read() if method == 'GET' else Answer()

    instance.api_request = api_request
    return instance


def msg(topic, body, retain, qos=1):
    return types.SimpleNamespace(topic=topic, payload=json.dumps(body).encode(), retain=retain, qos=qos,
                                 dup=False, mid=7)


def test_a_telemetry_reading_says_whether_it_is_retained_and_from_which_topic(bridge):
    readings = bridge.collect([(1, msg('device/a/telemetry', {'t': 1}, True), 'k1'),
                               (1, msg('device/b/telemetry', {'t': 2}, False), 'k2')])
    assert [(r[2]['topic'], r[2]['retained']) for r in readings] == [
        ('device/a/telemetry', True), ('device/b/telemetry', False)]


def puts(bridge):
    return [call for call in bridge.sent if call[0] == 'PUT']


def test_a_retained_status_that_adds_nothing_is_not_sent(bridge):
    bridge.collect([(1, msg('device/a/status', {'status': 'online', 'metadata': {'certificate_algorithm': 'ECC-P256'}}, True), 'k1'),
                    (1, msg('device/a/status', {'status': 'unknown'}, True), 'k2')])   # the status field is not stored by this update
    assert puts(bridge) == [] and [call[0] for call in bridge.sent] == ['GET', 'GET']
    assert bridge.messages_forwarded == 2 and bridge.errors == 0


def gets(bridge):
    return [call for call in bridge.sent if call[0] == 'GET']


def test_the_look_up_is_the_light_read_of_the_metadata_with_a_short_timeout(bridge):
    # the full device route counts every telemetry row of the device; the bridge
    # asks for the metadata only, one reading at a time, so it must stay cheap
    bridge.collect([(1, msg('device/a/status', {'status': 'online', 'metadata': {'certificate_algorithm': 'ECC-P256'}}, True), 'k1')])
    (_, url, _), = gets(bridge)
    assert url.endswith('/api/v1/devices/a?fields=metadata')
    assert [t for m, t in bridge.timeouts if m == 'GET'] == [5]


def test_the_light_read_adds_one_query_string_even_for_an_odd_device_id(bridge):
    bridge.collect([(1, msg('device/a%2Fb/status', {'status': 'online'}, True), 'k1')])
    (_, url, _), = gets(bridge)
    assert url.endswith('?fields=metadata') and url.count('?') == 1


def test_a_retained_status_with_new_metadata_is_sent_without_last_seen(bridge):
    bridge.collect([(1, msg('device/a/status', {'status': 'maintenance', 'metadata': {'zone': 'b'}}, True), 'k1')])
    (method, url, payload), = puts(bridge)
    assert payload['metadata'] == {'zone': 'b'} and 'last_seen' not in payload


def test_a_retained_status_is_sent_when_the_device_cannot_be_read(bridge):
    class Down(Exception):
        pass

    def fail():
        raise Down()

    for read in (lambda: types.SimpleNamespace(status_code=500, json=lambda: {}),
                 lambda: types.SimpleNamespace(status_code=403, json=lambda: {}),
                 lambda: types.SimpleNamespace(status_code=200, json=lambda: ['not', 'a', 'device']),
                 lambda: types.SimpleNamespace(status_code=200, json=lambda: {'device_id': 'a'}),   # no metadata at all
                 lambda: types.SimpleNamespace(status_code=200, json=lambda: {'metadata': 'text'}),
                 lambda: types.SimpleNamespace(status_code=200, json=lambda: (_ for _ in ()).throw(ValueError('not json'))),
                 lambda: None, fail):
        bridge.sent.clear()
        bridge.read = read
        bridge.collect([(1, msg('device/a/status', {'status': 'online'}, True), 'k1')])
        assert len(gets(bridge)) == 1
        (method, url, payload), = puts(bridge)
        assert 'last_seen' not in payload   # sent as before, never lost


def test_a_status_that_is_not_retained_still_sets_last_seen(bridge):
    bridge.collect([(1, msg('device/a/status', {'status': 'online'}, False), 'k1')])
    (_, _, payload), = bridge.sent   # not retained: no look-up, one update
    assert payload['last_seen']


def test_a_retained_heartbeat_is_acknowledged_and_not_forwarded(bridge):
    bridge.collect([(1, msg('device/a/heartbeat', {}, True), 'k1')])
    assert bridge.sent == [] and bridge.acked == ['device/a/heartbeat']


def test_a_heartbeat_that_is_not_retained_is_forwarded(bridge):
    bridge.collect([(1, msg('device/a/heartbeat', {}, False), 'k1')])
    assert len(bridge.sent) == 1 and bridge.sent[0][1].endswith('/heartbeat')
