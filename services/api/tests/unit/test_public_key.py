# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""A device's registered public key: what is accepted, how long it applies, and
what a private key download answers once encryption is asked for or required."""

import datetime
import io
import json
import zipfile
import sys
import types

import pytest

flask = pytest.importorskip('flask')
pytest.importorskip('bson')
pytest.importorskip('jwt')
pytest.importorskip('jsonschema')
pytest.importorskip('cryptography')

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec, rsa  # noqa: E402

from loading import API_DIR, Api, Collection  # noqa: E402

UTC = datetime.timezone.utc


def pair(private):
    public = private.public_key().public_bytes(serialization.Encoding.PEM,
                                               serialization.PublicFormat.SubjectPublicKeyInfo)
    secret = private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                   serialization.NoEncryption())
    return public.decode(), secret.decode()


RSA_PUBLIC, RSA_SECRET = pair(rsa.generate_private_key(public_exponent=65537, key_size=2048))
EC_PUBLIC, EC_SECRET = pair(ec.generate_private_key(ec.SECP256R1()))
DEVICE_KEY = pair(ec.generate_private_key(ec.SECP256R1()))[1]  # the key the platform made
JUNK = '-----BEGIN PUBLIC KEY-----\nnot a key\n-----END PUBLIC KEY-----\n'
USER = {'_id': 'u-1', 'email': 'admin@one.test', 'role': 'organization_admin', 'organization_id': 'org-1'}


def registered(key, expires_at=None):
    return {'device_public_key': {'key': key, 'expires_at': expires_at}}


DEVICES = [
    {'device_id': 'gate-1', 'type': 'gateway', **registered(RSA_PUBLIC)},
    {'device_id': 'sense-1', 'type': 'sensor', **registered(EC_PUBLIC)},
    {'device_id': 'sense-rsa', 'type': 'sensor', **registered(RSA_PUBLIC)},
    {'device_id': 'bare-1', 'type': 'gateway'},
    {'device_id': 'old-1', 'type': 'gateway', **registered(RSA_PUBLIC, datetime.datetime(2020, 1, 1))},
]


# the private key is only kept, and so only downloadable, when the organization allows it
KEPT = {'allow_server_side_key_gen': True, 'retain_private_key_at_rest': True}
# the saved settings apply once an administrator has enforced them
ENFORCED = {'enforced': True}


class _Db:
    def __init__(self, policy=None):
        policy = {**ENFORCED, **KEPT, **(policy or {})}
        self.devices = Collection(*[dict(d, organization_id='org-1', certificate_serial='01',
                                         private_key=DEVICE_KEY) for d in DEVICES])
        self.org_policies = Collection({'organization_id': 'org-1', 'certificate': policy})
        self.users = Collection(USER)
        self.certificates = Collection()


@pytest.fixture(scope='module')
def api():
    api = Api('ce_api_keys')
    state = types.SimpleNamespace(db=_Db(), registrations=[])
    api.stand_in('core.database', get_db=lambda: state.db, get_redis=lambda: None,
                 get_vault_client=lambda: None, get_vault=lambda: None)
    api.stand_in('services.audit_service')
    api.load('core.rbac')
    state.auth = api.load('core.auth')
    state.keys = api.load('services.public_key')
    # its helpers are imported as ``api.*``; reach them without starting the application
    with pytest.MonkeyPatch.context() as patch:
        package = types.ModuleType('api')
        package.__path__ = [API_DIR]
        patch.setitem(sys.modules, 'api', package)
        state.encryption = api.load('services.key_encryption_service')
    api.stand_in('services.certificate_service')
    # Vault holds nothing here: the key comes from the device record
    nothing = lambda **_: None
    api.stand_in('services.vault_certificate_storage_service',
                 vault_certificate_storage_service=types.SimpleNamespace(retrieve_certificate=nothing))
    api.stand_in('services.vault_private_key_storage_service',
                 vault_private_key_storage_service=types.SimpleNamespace(retrieve_private_key=nothing))
    state.download = api.load('controllers.certificate_download_routes')

    def register(device_id, pem, user, **how):
        state.registrations.append((device_id, how))
        return {'success': True}

    api.stand_in('services.device_service', register_device_public_key=register)
    for name in ('services.telemetry_cache_service', 'services.device_logs_service',
                 'services.notification_acl_service', 'utils.bulk_create', 'utils.data_fixes',
                 'utils.timefmt'):
        api.stand_in(name)
    api.load('utils.validation')  # real: its decorators wrap the routes
    state.devices = api.load('controllers.devices')
    return state


@pytest.fixture()
def client(api, monkeypatch):
    api.db = _Db()
    api.registrations.clear()
    monkeypatch.setattr(api.auth, 'verify_token', lambda token: ({'email': token}, None))
    app = flask.Flask('keys')
    app.register_blueprint(api.download.cert_download_bp, url_prefix='/certs')
    app.register_blueprint(api.devices.devices_bp, url_prefix='/devices')
    return app.test_client()


HEADERS = {'Authorization': 'Bearer admin@one.test'}


class TestWhatIsAccepted:

    def test_rsa_and_ec(self, api):
        assert api.keys.parse_public_key(RSA_PUBLIC) == ('RSA', 'RSA')
        assert api.keys.parse_public_key(EC_PUBLIC) == ('EC', 'ECDSA-P256')

    @pytest.mark.parametrize('pem', [JUNK, RSA_SECRET, 'hello'])
    def test_nothing_else(self, api, pem):
        with pytest.raises(ValueError):
            api.keys.parse_public_key(pem)

    def test_false_means_no(self, api):
        assert [api.keys.parse_flag(v, True) for v in (None, False, 'false', 'FALSE', 'true')] == \
            [True, False, False, False, True]
        with pytest.raises(ValueError):
            api.keys.parse_flag('no', True)

    def test_an_expiry_with_or_without_an_offset(self, api):
        now = datetime.datetime(2026, 12, 20, tzinfo=UTC)
        for text in ('2027-01-01T07:00:00+07:00', '2027-01-01T00:00:00Z', '2027-01-01T00:00:00'):
            assert api.keys.parse_expiry(text, now) == datetime.datetime(2027, 1, 1, tzinfo=UTC)
        for text in ('2020-01-01T00:00:00Z', 'soon', 5):
            with pytest.raises(ValueError):
                api.keys.parse_expiry(text, now)

    def test_an_expired_key_is_no_key(self, api):
        assert api.keys.usable_public_key(registered(RSA_PUBLIC)) == RSA_PUBLIC
        assert api.keys.usable_public_key(registered(RSA_PUBLIC, datetime.datetime(2020, 1, 1))) is None

    def test_a_pair_the_platform_made_and_did_not_keep_is_no_key(self, api):
        device = registered(RSA_PUBLIC)
        device['device_public_key']['auto_generated'] = True
        assert api.keys.usable_public_key(device) is None


class TestRegistration:

    def post(self, client, **body):
        return client.post('/devices/gate-1/public-key', headers=HEADERS, json=dict(public_key=RSA_PUBLIC, **body))

    def test_the_flag_and_the_expiry_reach_the_record(self, api, client):
        r = self.post(client, enable_encryption='false', expires_at='2099-01-01T00:00:00+07:00')
        assert r.status_code == 200, r.get_json()
        _, how = api.registrations[0]
        assert how['enable_encryption'] is False
        assert how['expires_at'] == datetime.datetime(2098, 12, 31, 17, tzinfo=UTC)

    @pytest.mark.parametrize('body', [{'enable_encryption': 'maybe'}, {'expires_at': 'soon'},
                                      {'expires_at': '2020-01-01T00:00:00Z'}])
    def test_a_bad_value_is_refused(self, api, client, body):
        assert self.post(client, **body).status_code == 400
        assert api.registrations == []


class TestDownload:

    def get(self, client, device, query=''):
        return client.get(f'/certs/{device}/certificate/download/device-key{query}', headers=HEADERS)

    @pytest.mark.parametrize('device, secret', [('gate-1', RSA_SECRET), ('sense-1', EC_SECRET)])
    def test_asked_for_encrypted_and_only_the_device_can_open_it(self, api, client, device, secret):
        r = self.get(client, device, '?auto_encrypt=true')
        assert r.status_code == 200, r.get_json()
        assert f'{device}-private-key-encrypted.json' in r.headers['Content-Disposition']
        assert b'PRIVATE KEY' not in r.data
        payload = json.loads(r.data)
        assert api.encryption.decrypt_private_key(payload, secret, device) == DEVICE_KEY

    def test_the_organisation_requires_it(self, api, client):
        api.db = _Db({'one_time_encrypted_key_delivery': True})
        r = self.get(client, 'gate-1')
        assert r.status_code == 200 and b'PRIVATE KEY' not in r.data

    def test_nobody_asked_or_required(self, api, client):
        r = self.get(client, 'bare-1')
        assert r.status_code == 200 and r.data.decode() == DEVICE_KEY

    @pytest.mark.parametrize('device', ['bare-1', 'old-1', 'sense-rsa'])
    def test_never_plain_when_encrypted_was_asked_for(self, api, client, device):
        r = self.get(client, device, '?auto_encrypt=true')
        assert r.status_code == 400 and b'PRIVATE KEY' not in r.data

    @pytest.mark.parametrize('off', list(KEPT))
    def test_refused_unless_the_organisation_keeps_keys(self, api, client, off):
        api.db = _Db({off: False})
        r = self.get(client, 'bare-1')
        assert r.status_code == 403 and b'PRIVATE KEY' not in r.data


class TestBundle:

    def get(self, client, device):
        r = client.get(f'/certs/{device}/certificate/download/bundle', headers=HEADERS)
        names = zipfile.ZipFile(io.BytesIO(r.data)) if r.status_code == 200 else None
        return r, names

    def test_sealed_to_a_registered_key(self, api, client):
        r, bundle = self.get(client, 'gate-1')
        assert r.status_code == 200, r.get_json()
        assert r.headers['X-Key-Encrypted'] == 'true'
        assert 'gate-1.key' not in bundle.namelist()
        payload = json.loads(bundle.read('gate-1-private-key-encrypted.json'))
        assert api.encryption.decrypt_private_key(payload, RSA_SECRET, 'gate-1') == DEVICE_KEY
        assert not any(DEVICE_KEY.encode() in bundle.read(name) for name in bundle.namelist())

    def test_the_first_delivery_to_a_device_without_one(self, api, client):
        r, bundle = self.get(client, 'bare-1')
        assert r.status_code == 200, r.get_json()
        assert r.headers['X-Contains-Private-Key'] == 'true' and r.headers['X-Key-Encrypted'] == 'false'
        assert bundle.read('bare-1.key').decode() == DEVICE_KEY

    def test_never_plain_when_the_organisation_requires_encryption(self, api, client):
        api.db = _Db({'one_time_encrypted_key_delivery': True})
        r, _ = self.get(client, 'bare-1')
        assert r.status_code == 400 and b'PRIVATE KEY' not in r.data

    @pytest.mark.parametrize('off', list(KEPT))
    def test_left_out_unless_the_organisation_keeps_keys(self, api, client, off):
        api.db = _Db({off: False})
        r, bundle = self.get(client, 'bare-1')
        assert r.status_code == 200, r.get_json()
        assert r.headers['X-Contains-Private-Key'] == 'false'
        assert 'bare-1.key' not in bundle.namelist()
        assert not any(DEVICE_KEY.encode() in bundle.read(name) for name in bundle.namelist())
        assert b'policy of the organization does not keep keys' in bundle.read('README.txt')


class TestWhatADeviceTakes:

    def test_a_key_its_downloads_can_be_encrypted_to(self, api):
        api.keys.check_key_for_device(RSA_PUBLIC, {'type': 'gateway'})
        api.keys.check_key_for_device(EC_PUBLIC, {'type': 'sensor'})

    def test_anything_else_is_refused_with_what_is_accepted(self, api):
        with pytest.raises(ValueError, match='ECC-P256; this key is RSA-2048'):
            api.keys.check_key_for_device(RSA_PUBLIC, {'type': 'sensor'})
