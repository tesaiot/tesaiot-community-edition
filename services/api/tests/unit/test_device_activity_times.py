# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""When a device was last active is stored as UTC.

The pages read these fields as UTC, and most writers already stored UTC. The
ones that stored the container's local clock put a device that had just signed
in seven hours into the future (TZ=Asia/Bangkok).
"""

import hashlib
import time
import types
from datetime import datetime, timedelta, timezone

import pytest

from loading import Api

UID = 'CD16339301001C000500000A01BB820003004000AE801010712440'


@pytest.fixture(autouse=True)
def bangkok(monkeypatch):
    monkeypatch.setenv('TZ', 'Asia/Bangkok')
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


class Records:
    """A collection that answers with its one document and keeps what is written."""

    def __init__(self, document=None, by=None, found=()):
        self.document, self.by, self.found, self.written = document, by, list(found), []

    def find_one(self, query, *_):
        if self.document is None or (self.by and self.by not in query):
            return None
        return dict(self.document)

    def find(self, *_, **__):
        return list(self.found)

    def insert_one(self, document):
        return types.SimpleNamespace(inserted_id='1')

    def update_one(self, _, update, *__, **___):
        self.written.append(update['$set'])


def times_in(written, prefix=''):
    for key, value in written.items():
        if isinstance(value, datetime):
            yield prefix + key, value
        elif isinstance(value, dict):
            yield from times_in(value, f'{prefix}{key}.')


def assert_now_in_utc(records, *names):
    seen = {}
    for written in records.written:
        seen.update(times_in(written))
    assert set(names) <= set(seen), seen
    now = datetime.now(timezone.utc)
    for name in names:
        value = seen[name]
        # BSON takes a value without a zone as UTC
        value = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        assert abs(now - value) < timedelta(minutes=1), (name, seen[name])


def service(root, db, name):
    api = Api(root)
    api.stand_in('core.database', get_db=lambda: db, get_vault=lambda: None)
    api.stand_in('services.logging_service')
    api.stand_in('services.websocket_service')
    api.stand_in('services.api_key_security_service')
    api.load('utils.timefmt')
    return api.load(name)


def test_the_broker_reports_a_connection():
    db = types.SimpleNamespace(devices=Records())
    mqtt = service('ce_api_times_connect', db, 'services.mqtt_auth_service')
    mqtt._update_device_connection_status('d1', 'connected')
    assert_now_in_utc(db.devices, 'last_seen', 'last_activity', 'last_connected')


def test_the_first_sign_in_of_a_trust_m_device():
    # the query that activates a waiting device is the one that names a status
    device = {'_id': 'd1', 'device_id': 'sensor-1', 'trustm_uid': UID, 'status': 'awaiting_first_connection',
              'auth_mode': 'mtls', 'organization_id': 'default-org'}
    db = types.SimpleNamespace(devices=Records(device, by='status'), mqtt_auth_log=Records(), device_logs=Records())
    mqtt = service('ce_api_times_first', db, 'services.mqtt_auth_service')
    mqtt.validate_mqtt_auth({'client_id': 'psoc-1', 'username': 'psoc-1', 'peer_cert_cn': 'InfineonIoTNode'})
    assert_now_in_utc(db.devices, 'first_connected_at', 'activated_at', 'last_activity',
                      'factory_certificate.first_seen_at')


def test_a_device_api_key_is_used():
    key = 'tesaiot_dev_sensor1_x'
    record = {'_id': 'k1', 'device_id': 'sensor-1', 'key_hash': hashlib.sha256(key.encode()).hexdigest(),
              'expires_at': datetime.utcnow() + timedelta(days=30),
              'organization_id': 'default-org', 'permissions': []}
    db = types.SimpleNamespace(api_keys=Records(record),
                               devices=Records({'device_id': 'sensor-1', 'status': 'active'}))
    keys = service('ce_api_times_key', db, 'services.api_key_service')
    assert keys.validate_device_api_key(key)['valid']
    assert_now_in_utc(db.api_keys, 'last_used')
    assert_now_in_utc(db.devices, 'last_activity')


def test_a_device_log_is_added():
    db = types.SimpleNamespace(devices=Records({'device_id': 'sensor-1'}), device_logs=Records())
    logs = service('ce_api_times_log', db, 'services.device_logs_service')
    logs.DeviceLogsService.add_device_log('sensor-1', 'info', 'hello')
    assert_now_in_utc(db.devices, 'last_activity')


def test_a_device_seen_just_now_scores_as_connected():
    seen_now = {'device_id': 'sensor-1', 'last_seen': datetime.utcnow()}  # as read back from MongoDB
    db = types.SimpleNamespace(devices=Records(seen_now), device_logs=Records())
    logs = service('ce_api_times_score', db, 'services.device_logs_service')
    assert logs.DeviceHealthScore.calculate('sensor-1')['category_scores']['connectivity'] == 100
