"""A reading keeps the device's own time when that time can be trusted.

MQTT readings were always stamped with their arrival; HTTPS readings kept any
time at all. Both now follow one rule, and every row records when it arrived.
"""

import ast
import importlib.util
import os
import re
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

_SERVICES = Path(__file__).resolve().parents[3]
_API = _SERVICES / 'api' / 'api'


def _device_time():
    spec = importlib.util.spec_from_file_location('device_time_under_test', _API / 'utils' / 'device_time.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _validator():
    """validate_telemetry_data alone: importing its module needs Flask and Mongo."""
    tree = ast.parse((_API / 'controllers' / 'telemetry.py').read_text(encoding='utf-8'))
    wanted = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'validate_telemetry_data']
    namespace = {
        'datetime': datetime, 'timezone': timezone, 'resolve_time': _device_time().resolve_time,
        'sanitize_string': lambda value, size: value[:size],
        'validate_device_id': lambda value: True,
        'logger': types.SimpleNamespace(error=lambda *a, **k: None),
    }
    exec(compile(ast.Module(body=wanted, type_ignores=[]), 'telemetry.py', 'exec'), namespace)
    return namespace['validate_telemetry_data']


def _ago(**delta):
    return (datetime.now(timezone.utc) - timedelta(**delta)).isoformat()


CASES = [
    ('no time', None, 'server'),
    ('no timezone', datetime.now(timezone.utc).replace(tzinfo=None).isoformat(), 'server'),
    ('an hour ahead', _ago(hours=-1), 'server'),
    ('a minute ahead', _ago(minutes=-1), 'device'),
    ('1970', '1970-01-01T00:00:00+00:00', 'server'),
    ('2000', '2000-01-01T00:00:00Z', 'server'),
    ('a day old', _ago(days=1), 'device'),
    ('eight days old', _ago(days=8), 'server'),
    ('not a time', 'soon', 'server'),
    ('a number', 1760000000, 'server'),
]


@pytest.mark.parametrize('label,reported,source', CASES, ids=[c[0] for c in CASES])
def test_resolve_time(label, reported, source):
    received = datetime.now(timezone.utc)
    moment, used = _device_time().resolve_time(reported, received)
    assert used == source
    assert moment.tzinfo is not None
    assert (moment == received) is (source == 'server')


@pytest.mark.parametrize('field', ['timestamp', 'device_timestamp'])
def test_ingest_applies_the_rule_and_records_arrival(field):
    validate = _validator()
    ok, error, out = validate({'device_id': 'd1', 'data': {'t': 1}, field: _ago(days=1)})
    assert ok, error
    assert out['metadata']['timestamp_source'] == 'device'
    assert abs(datetime.now(timezone.utc) - out['timestamp'] - timedelta(days=1)) < timedelta(seconds=5)
    assert abs(datetime.now(timezone.utc) - out['received_at']) < timedelta(seconds=5)
    assert out['metadata']['received_at'] == out['received_at'].isoformat()

    ok, error, out = validate({'device_id': 'd1', 'data': {'t': 1}, field: '1970-01-01T00:00:00Z'})
    assert ok, error
    assert out['metadata']['timestamp_source'] == 'server'
    assert out['timestamp'] == out['received_at']


def test_a_bad_time_from_the_bridge_never_loses_the_reading():
    ok, error, out = _validator()({'device_id': 'd1', 'data': {'t': 1}, 'device_timestamp': 'soon'})
    assert ok, error
    assert out['timestamp'] == out['received_at']


def test_https_still_refuses_a_time_it_cannot_read():
    ok, error, _ = _validator()({'device_id': 'd1', 'data': {'t': 1}, 'timestamp': 'soon'})
    assert not ok and 'timestamp' in error


@pytest.mark.parametrize('name', ['telemetry.py', 'device_api.py'])
def test_online_follows_arrival_not_the_reported_time(name):
    source = (_API / 'controllers' / name).read_text(encoding='utf-8')
    assert 'resolve_time(' in source
    assert not re.findall(r"'last_(?:seen|telemetry)': timestamp\b", source)


class _Response:
    status_code = 200
    text = ''


@pytest.mark.parametrize('payload,expected', [
    ({'t': 1, 'timestamp': '2026-12-19T10:00:00+07:00'}, {'device_timestamp': '2026-12-19T10:00:00+07:00'}),
    ({'t': 1}, {}),
])
def test_bridge_forwards_the_device_time_and_does_not_invent_one(monkeypatch, payload, expected):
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
    spec = importlib.util.spec_from_file_location('bridge_time_under_test',
                                                  _SERVICES / 'mqtt-bridge' / 'mqtt_telemetry_bridge.py')
    bridge = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge)
    monkeypatch.setattr(bridge.signal, 'signal', lambda *a: None)
    instance = bridge.MQTTTelemetryBridge()
    sent = []
    monkeypatch.setattr(instance, 'api_request', lambda method, url, body: sent.append(body) or _Response())

    assert instance.forward_telemetry_to_api('d1', payload)
    assert 'timestamp' not in sent[0]
    assert {k: v for k, v in sent[0].items() if k == 'device_timestamp'} == expected
