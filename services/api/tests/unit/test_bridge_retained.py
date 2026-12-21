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

    def api_request(method, url, payload, timeout=10):
        instance.sent.append((method, url, payload))
        return Answer()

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


def test_a_retained_status_carries_no_last_seen(bridge):
    bridge.collect([(1, msg('device/a/status', {'status': 'online'}, True), 'k1')])
    (method, url, payload), = bridge.sent
    assert method == 'PUT' and payload['status'] == 'online' and 'last_seen' not in payload


def test_a_status_that_is_not_retained_still_sets_last_seen(bridge):
    bridge.collect([(1, msg('device/a/status', {'status': 'online'}, False), 'k1')])
    (_, _, payload), = bridge.sent
    assert payload['last_seen']


def test_a_retained_heartbeat_is_acknowledged_and_not_forwarded(bridge):
    bridge.collect([(1, msg('device/a/heartbeat', {}, True), 'k1')])
    assert bridge.sent == [] and bridge.acked == ['device/a/heartbeat']


def test_a_heartbeat_that_is_not_retained_is_forwarded(bridge):
    bridge.collect([(1, msg('device/a/heartbeat', {}, False), 'k1')])
    assert len(bridge.sent) == 1 and bridge.sent[0][1].endswith('/heartbeat')
