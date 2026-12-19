"""A reading keeps the device's own time when that time can be trusted.

MQTT readings were always stamped with their arrival; HTTPS readings kept any
time at all. Both now follow one rule, and every row records when it arrived.
"""

import ast
import importlib.util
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
        'unreadable': getattr(_device_time(), 'unreadable', None),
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


@pytest.mark.parametrize('sent', [1760000000, 0, 1.5, True, ['2026-12-20T00:00:00Z'], {'at': 1}, 'soon'])
def test_https_answers_a_time_that_is_not_iso_text_by_saying_so(sent):
    ok, error, _ = _validator()({'device_id': 'd1', 'data': {'t': 1}, 'timestamp': sent})
    assert not ok and error == 'Invalid timestamp format - use ISO 8601'


@pytest.fixture
def device_route(monkeypatch):
    """POST /telemetry of the device API, with the device signed in and nothing stored."""
    flask = pytest.importorskip('flask')
    pytest.importorskip('bson')
    pytest.importorskip('msgpack')
    root = 'ce_device_api'
    for name, path in ((root, _API), (f'{root}.core', _API / 'core'), (f'{root}.services', _API / 'services'),
                       (f'{root}.utils', _API / 'utils'), (f'{root}.controllers', _API / 'controllers')):
        package = types.ModuleType(name)
        package.__path__ = [str(path)]
        monkeypatch.setitem(sys.modules, name, package)
    stored, series = [], []
    collection = types.SimpleNamespace(
        insert_one=lambda record: stored.append(record) or record.setdefault('_id', '1') and types.SimpleNamespace(inserted_id='1'),
        insert_many=lambda records: stored.extend(records) or types.SimpleNamespace(inserted_ids=list(records)),
        update_one=lambda *a, **k: None)
    database = types.SimpleNamespace(telemetry=collection, devices=collection)
    for name, members in (('controllers.telemetry', {'store_telemetry_timeseries': lambda *a: series.append(a) or True}),
                          ('core.database', {'get_db': lambda: database, 'get_redis': lambda: None}),
                          ('core.auth', dict.fromkeys(['require_auth', 'authenticate_mtls_request',
                                                       'validate_device_api_key', 'extract_api_key_from_request'],
                                                      lambda f=None, *a: f)),
                          ('services.telemetry_cache_service',
                           {'invalidate_telemetry_cache_on_ingest': lambda *a, **k: None,
                            'telemetry_cache_service': types.SimpleNamespace()})):
        module = types.ModuleType(f'{root}.{name}')
        module.__dict__.update(members)
        monkeypatch.setitem(sys.modules, module.__name__, module)
    for name in ('utils.validation', 'utils.device_time', 'controllers.device_api'):
        spec = importlib.util.spec_from_file_location(f'{root}.{name}', _API.joinpath(*name.split('.')).with_suffix('.py'))
        module = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, spec.name, module)
        spec.loader.exec_module(module)
    monkeypatch.setattr(module, 'verify_device_auth', lambda: ({'device_id': 'd1', '_id': '1'}, None))
    app = flask.Flask('device')
    app.register_blueprint(module.device_api_bp)
    client = app.test_client()
    return types.SimpleNamespace(post=lambda body, path='/telemetry': client.post(path, json=body), stored=stored, series=series)


@pytest.mark.parametrize('field,value,code', [
    ('timestamp', 1760000000, 'INVALID_TIMESTAMP'),
    ('timestamp', {'at': 1}, 'INVALID_TIMESTAMP'),
    ('metadata', 'sensor-1', 'INVALID_METADATA'),
    ('metadata', [1], 'INVALID_METADATA'),
])
def test_device_api_answers_400_for_a_field_of_the_wrong_kind(device_route, field, value, code):
    answer = device_route.post({'data': {'t': 1}, field: value})

    assert answer.status_code == 400, answer.get_data(as_text=True)
    assert answer.get_json()['code'] == code
    assert device_route.stored == []


@pytest.mark.parametrize('body', [{'data': {'t': 1}, 'metadata': None}, {'data': {'t': 1}, 'timestamp': None}])
def test_device_api_takes_a_null_field_as_not_sent(device_route, body):
    answer = device_route.post(body)

    assert answer.status_code == 200, answer.get_data(as_text=True)
    assert device_route.stored[0]['metadata']['timestamp_source'] == 'server'


def test_device_api_batch_names_the_wrong_entry_and_keeps_the_rest(device_route):
    answer = device_route.post({'telemetry': [{'data': {'t': 1}, 'timestamp': 5},
                                              {'data': {'t': 2}, 'metadata': 'x'},
                                              {'data': {'t': 3}, 'metadata': None}]}, '/telemetry/batch')

    assert answer.status_code < 300, answer.get_data(as_text=True)
    assert [r['data'] for r in device_route.stored] == [{'t': 3}]
    assert [e['error'] for e in answer.get_json()['errors']] == ['Invalid timestamp format', 'metadata must be an object']


@pytest.mark.parametrize('path,body', [
    ('/telemetry', {'data': {'t': 1}}),
    ('/telemetry/batch', {'telemetry': [{'data': {'t': 1}}, {'data': {'t': 2}}, {'data': {}}]}),
])
def test_a_reading_sent_to_the_device_api_is_counted_like_any_other(device_route, path, body):
    assert device_route.post(body, path).status_code == 200

    # once each, with the values and time that were stored
    assert [(d, at, data) for d, at, data, *_ in device_route.series] == \
        [('d1', r['timestamp'], r['data']) for r in device_route.stored]
    assert device_route.series
