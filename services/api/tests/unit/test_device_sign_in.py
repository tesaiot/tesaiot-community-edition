# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""A device signs in over HTTPS with its own credential only while it is in service."""

import hashlib
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

pytest.importorskip('flask')
pytest.importorskip('jwt')

from flask import Flask, g, jsonify  # noqa: E402

from loading import Api, Collection  # noqa: E402

MARKER = 'gateway-marker-for-this-test-only'
KEY = 'tesaiot_dev_' + 'a' * 40

OUT_OF_SERVICE = ('revoked', 'blocked', 'suspended', 'disabled', 'inactive',
                  'maintenance', 'decommissioned', 'deleted', 'Inactive ')
IN_SERVICE = ('active', 'online', 'offline', 'registered', 'a-status-nobody-knows', None)

api = Api('ce_api_sign_in')
api.stand_in('core.database')
auth = api.load('core.auth')


class Devices(Collection):
    """Also answers the ``$or`` a certificate is looked up with."""

    def find_one(self, query, *_):
        parts = query.get('$or', [query])
        return next((found for found in map(super().find_one, parts) if found), None)


def device(status):
    row = {'_id': 1, 'device_id': 'kit-1', 'certificate_serial': '01'}
    if status is not None:
        row['status'] = status
    return row


@pytest.fixture
def signed(monkeypatch):
    """A route behind ``guard``, with the registry holding ``devices``."""
    monkeypatch.setenv('MTLS_GATEWAY_SECRET', MARKER)

    def make(guard, *devices):
        db = SimpleNamespace(
            devices=Devices(*devices),
            api_keys=Collection({
                '_id': 'key-1', 'device_id': 'kit-1', 'key_type': 'device_api_key', 'status': 'active',
                'key_hash': hashlib.sha256(KEY.encode()).hexdigest(),
                'expires_at': {'$gt': None},
            }),
        )
        # Collection matches by equality: the expiry condition is the key's own
        monkeypatch.setattr(db.api_keys, 'find_one', lambda query, *_: next(
            (dict(d) for d in db.api_keys.documents
             if all(d.get(k) == v for k, v in query.items() if k != 'expires_at')), None))
        monkeypatch.setattr(auth, 'get_db', lambda: db)
        app = Flask(__name__)

        @app.route('/send', methods=['POST'])
        @guard
        def send():
            return jsonify({'device': g.device_id})

        return app.test_client()

    return make


def with_certificate(client):
    return client.post('/send', headers={
        'X-MTLS-Gateway': MARKER, 'X-Client-Verify': 'SUCCESS',
        'X-Client-S-DN': 'CN=kit-1', 'X-Client-Serial': '01'})


def with_key(client):
    return client.post('/send', headers={'X-API-KEY': KEY})


GUARDS = ('require_api_key_or_mtls', 'require_telemetry_ingest')


@pytest.mark.parametrize('guard', GUARDS)
@pytest.mark.parametrize('sign_in', (with_certificate, with_key))
@pytest.mark.parametrize('status', OUT_OF_SERVICE)
def test_a_device_out_of_service_is_refused(signed, guard, sign_in, status):
    answer = sign_in(signed(getattr(auth, guard), device(status)))
    assert answer.status_code == 403
    assert answer.get_json()['code'] == 'DEVICE_INACTIVE'


@pytest.mark.parametrize('guard', GUARDS)
@pytest.mark.parametrize('sign_in', (with_certificate, with_key))
@pytest.mark.parametrize('status', IN_SERVICE)
def test_a_device_in_service_is_accepted(signed, guard, sign_in, status):
    answer = sign_in(signed(getattr(auth, guard), device(status)))
    assert answer.status_code == 200
    assert answer.get_json()['device'] == 'kit-1'


@pytest.mark.parametrize('guard', ('require_api_key',) + GUARDS)
def test_the_key_of_a_device_that_no_longer_exists_is_refused(signed, guard):
    assert with_key(signed(getattr(auth, guard))).status_code == 401


def test_a_status_nobody_knows_is_logged(signed, caplog):
    with_certificate(signed(auth.require_telemetry_ingest, device('a-status-nobody-knows')))
    assert 'a-status-nobody-knows' in caplog.text


class Registry:
    def __init__(self, *devices):
        self.devices = Collection(*devices)
        self.device_auth = Collection()


@pytest.mark.parametrize('status,accepted', [(s, False) for s in OUT_OF_SERVICE] + [(s, True) for s in IN_SERVICE])
def test_a_signed_request_follows_the_same_rule(monkeypatch, status, accepted):
    """The key check behind the signature routes (device and gateway)."""
    pytest.importorskip('requests')
    signatures = Api('ce_api_sign_in_signed')
    signatures.stand_in('core.database')
    signatures.stand_in('core.auth', device_out_of_service=auth.device_out_of_service)
    signatures.stand_in('services.telemetry_cache_service')
    signatures.stand_in('services.api_key_security_service', APIKeySecurityService=SimpleNamespace(
        verify_api_key=lambda key, stored: key == stored))
    signatures.stand_in('utils.device_name')
    service = signatures.load('services.device_auth_service').DeviceAuthService()
    service._db = Registry(device(status))
    monkeypatch.setattr(service, 'get_device_auth_info', lambda device_id: {'api_key_hash': KEY})

    assert service.verify_device_api_key('kit-1', KEY) is accepted
    assert service.verify_device_api_key('gone', KEY) is False
