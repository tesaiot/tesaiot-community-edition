# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""A device's connection status follows what the broker says about its session."""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

pytest.importorskip('paho.mqtt.client')
pytest.importorskip('requests')

from loading import Api  # noqa: E402

api = Api('ce_api_presence')
api.stand_in('core.database')
presence = api.load('services.device_presence')


def _matches(row, query):
    for name, wanted in query.items():
        if name == '$or':
            if not any(_matches(row, part) for part in wanted):
                return False
        elif isinstance(wanted, dict):
            for op, arg in wanted.items():
                if op == '$exists' and (name in row) != arg:
                    return False
                if op == '$lt' and not (name in row and row[name] < arg):
                    return False
                if op == '$lte' and not (name in row and row[name] <= arg):
                    return False
                if op == '$in' and row.get(name) not in arg:
                    return False
                if op == '$ne' and row.get(name) == arg:
                    return False
        elif row.get(name) != wanted:
            return False
    return True


class Devices:
    def __init__(self, *rows):
        self.rows = [dict(row) for row in rows]

    def find(self, query, projection=None):
        return [row for row in self.rows if _matches(row, query)]

    def find_one(self, query, projection=None):
        return next(iter(self.find(query)), None)

    def update_one(self, query, change):
        row = self.find_one(query)
        changed = bool(row) and any(row.get(k) != v for k, v in change['$set'].items())
        if row:
            row.update(change['$set'])
        return SimpleNamespace(modified_count=int(changed))


def use(monkeypatch, *rows):
    devices = Devices(*rows)
    monkeypatch.setattr(presence, 'get_db', lambda: SimpleNamespace(devices=devices))
    return devices.rows


def event(client_id, kind, **body):
    topic = f'$SYS/brokers/emqx@node/clients/{client_id}/{kind}'
    return presence.read_event(topic, json.dumps(body).encode())


def say(client_id, kind, **body):
    read = event(client_id, kind, **body)
    return bool(read) and presence.record_session(*read)


def test_a_session_that_ends_is_recorded(monkeypatch):
    rows = use(monkeypatch, {'_id': 1, 'device_id': 'kit-1'})
    assert say('kit-1', 'connected', connected_at=1000)
    assert rows[0]['connection_status'] == 'connected'
    assert say('kit-1', 'disconnected', connected_at=1000, disconnected_at=2000, reason='keepalive_timeout')
    assert rows[0]['connection_status'] == 'disconnected'
    assert rows[0]['last_disconnected'] == datetime.fromtimestamp(2, tz=timezone.utc)


def test_the_end_of_an_older_session_does_not_overwrite_a_newer_one(monkeypatch):
    rows = use(monkeypatch, {'_id': 1, 'device_id': 'kit-1'})
    say('kit-1', 'connected', connected_at=5000)
    assert not say('kit-1', 'disconnected', connected_at=1000, disconnected_at=6000, reason='normal')
    assert rows[0]['connection_status'] == 'connected'
    say('kit-1', 'disconnected', connected_at=5000, disconnected_at=7000, reason='normal')
    # its start, delivered late, does not bring it back
    assert not say('kit-1', 'connected', connected_at=5000)
    assert rows[0]['connection_status'] == 'disconnected'


def test_a_takeover_is_not_an_end(monkeypatch):
    for reason in ('takenover', 'discarded'):
        assert event('kit-1', 'disconnected', connected_at=1, disconnected_at=2, reason=reason) is None


def test_api_tokens_and_unknown_clients_are_not_devices(monkeypatch):
    rows = use(monkeypatch, {'_id': 1, 'device_id': 'kit-1'})
    assert event('tesa_mqtt_abc', 'connected', connected_at=1) is None
    assert event('kit-1', 'connected', connected_at=1, username='tesa_mqtt_abc') is None
    assert not say('mqtt-bridge', 'connected', connected_at=1)
    assert 'connection_status' not in rows[0]


def test_a_secure_element_id_names_its_device(monkeypatch):
    rows = use(monkeypatch, {'_id': 1, 'device_id': 'kit-1', 'trustm_uid': 'cd1633'})
    assert say('CD1633', 'connected', connected_at=1)
    assert rows[0]['connection_status'] == 'connected'


def test_a_secure_element_id_on_two_records_names_neither(monkeypatch):
    rows = use(monkeypatch, {'_id': 1, 'device_id': 'kit-1', 'trustm_uid': 'cd1633'},
               {'_id': 2, 'device_id': 'kit-2', 'trustm_uid': 'cd1633'})
    assert not say('cd1633', 'connected', connected_at=1)
    assert not any('connection_status' in row for row in rows)


def test_an_event_that_cannot_be_read_says_nothing():
    topic = '$SYS/brokers/n/clients/kit-1/connected'
    for payload in (b'', b'not json', b'[1]', b'{}', b'x' * 5000, b'{"connected_at": "1"}'):
        assert presence.read_event(topic, payload) is None
    assert presence.read_event('device/kit-1/telemetry', b'{"connected_at": 1}') is None


def test_what_the_device_list_shows():
    now = datetime.now(timezone.utc)
    recent, old, ahead = now - timedelta(minutes=1), now - timedelta(minutes=30), now + timedelta(minutes=30)
    shown = presence.shown_status
    confirmed = {'auth_mode': 'mtls', 'connection_status': 'connected', 'broker_session_ms': 1}
    assert shown({**confirmed, 'last_seen': old}, now) == 'connected'
    assert shown({**confirmed, 'connection_status': 'online'}, now) == 'disconnected'
    # recorded by an earlier release, never confirmed by the broker: only while heard
    assert shown({'auth_mode': 'mtls', 'connection_status': 'connected', 'last_seen': old}, now) == 'disconnected'
    assert shown({'auth_mode': 'mtls', 'connection_status': 'connected', 'last_seen': recent}, now) == 'connected'
    assert shown({'auth_mode': 'mtls', 'last_seen': recent}, now) == 'disconnected'
    assert shown({'auth_mode': 'api_key', 'last_seen': recent}, now) == 'connected'
    assert shown({'auth_mode': 'api_key', 'last_seen': recent.replace(tzinfo=None)}, now) == 'connected'
    # every device route writes https_last_seen; last_activity alone says nothing
    assert shown({'auth_mode': 'api_key', 'last_activity': recent}, now) == 'disconnected'
    assert shown({'auth_mode': 'api_key', 'last_seen': old, 'connection_status': 'connected'}, now) == 'disconnected'
    assert shown({'auth_mode': 'api_key', 'last_seen': ahead}, now) == 'disconnected'
    # a password device that sends over HTTPS holds no session, and is still there
    assert shown({'auth_mode': 'server_tls', 'https_last_seen': recent}, now) == 'connected'
    assert shown({'auth_mode': 'server_tls', 'https_last_seen': old}, now) == 'disconnected'


def test_reconcile_without_a_key_changes_nothing(monkeypatch):
    rows = use(monkeypatch, {'_id': 1, 'device_id': 'kit-1', 'connection_status': 'connected'})
    monkeypatch.delenv('EMQX_API_KEY', raising=False)
    assert presence.reconcile() == 0
    assert rows[0]['connection_status'] == 'connected'


def test_reconcile_settles_sessions_the_broker_no_longer_holds(monkeypatch):
    now = datetime.now(timezone.utc)
    rows = use(monkeypatch,
               {'_id': 1, 'device_id': 'gone', 'connection_status': 'connected'},
               {'_id': 2, 'device_id': 'here', 'connection_status': 'connected'},
               {'_id': 3, 'device_id': 'just-heard', 'connection_status': 'connected', 'last_seen': now})
    monkeypatch.setenv('EMQX_API_KEY', 'example')
    monkeypatch.setenv('EMQX_API_SECRET', 'example-only')

    def get(url, **kwargs):
        here = url.endswith('/clients/here')
        return SimpleNamespace(status_code=200 if here else 404, json=lambda: {'connected': True})

    monkeypatch.setattr(presence.requests, 'get', get)
    assert presence.reconcile() == 1
    assert [row['connection_status'] for row in rows] == ['disconnected', 'connected', 'connected']
    assert presence.shown_status(rows[1]) == 'connected'  # the broker holds it, though it is quiet


def test_reconcile_stops_when_the_broker_refuses(monkeypatch):
    rows = use(monkeypatch, {'_id': 1, 'device_id': 'gone', 'connection_status': 'connected'})
    monkeypatch.setenv('EMQX_API_KEY', 'example')
    monkeypatch.setenv('EMQX_API_SECRET', 'example-only')
    monkeypatch.setattr(presence.requests, 'get', lambda url, **kwargs: SimpleNamespace(status_code=401))
    assert presence.reconcile() == 0
    assert rows[0]['connection_status'] == 'connected'


def test_the_listener_stays_off_under_tests(monkeypatch):
    monkeypatch.setenv('MQTT_PASSWORD', 'example-only')
    assert presence.start_listener() is None
