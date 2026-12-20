# SPDX-License-Identifier: Apache-2.0
"""The MQTT bridge waits for its dependencies instead of exiting.

After a host reboot the broker can come up after the bridge. Exiting then made
Docker restart the bridge, each new process logged in again, and the API's
per-IP login limit answered 429 for the rest of its window.
"""
import importlib.util
import sys
import types
from pathlib import Path

import pytest

BRIDGE = Path(__file__).resolve().parents[3] / 'mqtt-bridge' / 'mqtt_telemetry_bridge.py'


class Response:
    def __init__(self, status_code, headers=None):
        self.status_code = status_code
        self.headers = headers or {}
        self.text = ''

    def json(self):
        return {'token': 'a.b.c'}


class Clock:
    def __init__(self):
        self.now = 1000.0
        self.pauses = []

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.pauses.append(seconds)
        self.now += seconds


@pytest.fixture
def bridge(monkeypatch):
    # paho and requests are not installed for unit tests, and nothing here
    # opens a socket.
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

    spec = importlib.util.spec_from_file_location('bridge_under_test', BRIDGE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.signal, 'signal', lambda *a: None)

    instance = module.MQTTTelemetryBridge()
    instance.clock = Clock()
    monkeypatch.setattr(module, 'time', instance.clock)
    instance.requests = requests
    return instance


class Started(Exception):
    pass


def test_broker_that_comes_up_late_costs_one_login(bridge, monkeypatch):
    logins = []
    bridge.requests.post = lambda *a, **k: logins.append(1) or Response(200)
    broker = iter([False] * 20 + [True])
    monkeypatch.setattr(bridge, 'connect_mqtt', lambda: next(broker))

    def stop(*a, **k):
        raise Started

    monkeypatch.setattr(bridge.start_bridge.__globals__["threading"], "Thread", stop)
    with pytest.raises(Started):
        bridge.start_bridge()

    assert len(logins) == 1
    assert max(bridge.clock.pauses) == 30


def test_rate_limited_login_waits_for_retry_after(bridge):
    answers = iter([Response(429, {'Retry-After': '890'}), Response(200)])
    logins = []
    bridge.requests.post = lambda *a, **k: logins.append(bridge.clock.now) or next(answers)

    bridge.wait_for('API login', bridge.authenticate_api)

    assert logins == [1000.0, 1890.0]


def test_a_lost_broker_is_tried_again_within_two_seconds(bridge, monkeypatch):
    delays = []

    class Client:
        def __init__(self, *args, **kwargs):
            pass

        def reconnect_delay_set(self, min_delay, max_delay):
            delays.append((min_delay, max_delay))

        def __getattr__(self, name):
            return lambda *args, **kwargs: None

    monkeypatch.setattr(bridge.connect_mqtt.__globals__['mqtt'], 'Client', Client, raising=False)
    monkeypatch.setattr(bridge, 'get_certificate_common_name', lambda: 'mqtt-bridge')
    bridge.use_tls = False

    assert bridge.connect_mqtt()
    assert delays == [(1, 2)]
