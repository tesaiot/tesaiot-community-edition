# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""Readings sent on a device's behalf: by a logged-in user through the phone
proxy or the bridge route, and by a gateway for the devices behind it."""

import asyncio
import hashlib
import types

import pytest

flask = pytest.importorskip('flask')
pytest.importorskip('bson')
pytest.importorskip('jwt')

from loading import Api, Collection  # noqa: E402

USERS = {
    'admin@one.test': {'email': 'admin@one.test', 'role': 'organization_admin', 'organization_id': 'org-1'},
    'viewer@one.test': {'email': 'viewer@one.test', 'role': 'user', 'organization_id': 'org-1'},
    'relay@one.test': {'email': 'relay@one.test', 'role': 'service', 'organization_id': 'org-1'},
    'nobody@none.test': {'email': 'nobody@none.test', 'role': 'organization_admin'},
}
KEYS = {'key-of-one': {'organization_id': 'org-1'}, 'key-of-two': {'organization_id': 'org-2'}}
DEVICES = [
    {'_id': 1, 'device_id': 'pump-1', 'organization_id': 'org-1'},
    {'_id': 2, 'device_id': 'theirs-1', 'organization_id': 'org-2'},
    {'_id': 3, 'device_id': 'child-1', 'parent_gateway_id': 'gw-1'},
]


class _Users:
    def find_one(self, query, *_):
        user = USERS.get(query.get('email'))
        return dict(user, _id='u-' + user['email']) if user else None


class _Db:
    def __init__(self):
        self.users = _Users()
        self.devices = Collection(*DEVICES)
        self.telemetry = Collection()


@pytest.fixture(scope='module')
def api():
    api = Api('ce_api_senders')
    state = types.SimpleNamespace(db=_Db(), stored=[])
    api.stand_in('core.database', get_db=lambda: state.db, get_redis=lambda: None, get_postgres=lambda: None)
    api.stand_in('services.audit_service')
    api.load('core.rbac')
    state.auth = api.load('core.auth')
    api.stand_in('services.telemetry_cache_service')
    api.stand_in('services.org_api_key_service', validate_api_key=KEYS.get)
    api.stand_in('services.device_auth_service')
    api.stand_in('services.api_key_security_service')
    api.load('utils.validation')
    api.load('utils.device_time')
    api.load('utils.timefmt')
    api.load('services.telemetry_transport')
    state.proxy = api.load('controllers.device_auth')
    state.telemetry = api.load('controllers.telemetry')
    api.stand_in('controllers.telemetry', record_https_sample=lambda *a, **k: None)
    state.gateway = api.load('services.device_auth_service')
    return state


@pytest.fixture()
def client(api, monkeypatch):
    api.db = _Db()
    api.stored = []
    # the token is the e-mail address: signing and expiry are tested elsewhere
    monkeypatch.setattr(api.auth, 'verify_token',
                        lambda token: ({'email': token}, None) if token in USERS else (None, 'Invalid token'))

    def keep(device_id, timestamp, data, metadata, organization_id):
        api.stored.append((device_id, organization_id, flask.g.get('auth_method')))
        return 'id-1'

    monkeypatch.setattr(api.telemetry, 'store_mongodb_telemetry', keep)
    for name in ('store_telemetry_timeseries', 'cache_latest_telemetry', 'broadcast_telemetry_websocket',
                 '_handle_protected_update_feedback'):
        monkeypatch.setattr(api.telemetry, name, lambda *a, **k: True)
    app = flask.Flask('senders')
    app.register_blueprint(api.proxy.device_auth_bp, url_prefix='/proxy')
    app.register_blueprint(api.telemetry.telemetry_bp, url_prefix='/telemetry')
    return app.test_client()


def _rule(client, ending):
    return next(r.rule for r in client.application.url_map.iter_rules() if r.rule.endswith(ending))


class TestPhoneProxy:

    def send(self, api, client, device='pump-1', key='key-of-one', user='admin@one.test'):
        return client.post(_rule(client, 'ble/telemetry'),
                           headers={'Authorization': f'Bearer {user}', 'X-Organization-API-Key': key},
                           json={'device_data': {'device_id': device, 'telemetry': {'t': 1}}})

    def test_a_real_key_and_a_device_of_the_organisation(self, api, client):
        assert self.send(api, client).status_code == 200
        assert [r['organization_id'] for r in api.db.telemetry.inserted] == ['org-1']

    @pytest.mark.parametrize('key', ['anything', 'key-of-two'])
    def test_a_key_that_is_not_the_organisations(self, api, client, key):
        assert self.send(api, client, key=key).status_code == 401
        assert api.db.telemetry.inserted == []

    @pytest.mark.parametrize('device', ['theirs-1', 'nothing-1'])
    def test_a_device_that_is_not_the_organisations(self, api, client, device):
        assert self.send(api, client, device=device).status_code == 404
        assert api.db.telemetry.inserted == []

    def test_a_user_in_no_organisation(self, api, client):
        assert self.send(api, client, user='nobody@none.test').status_code == 401

    def test_not_a_user_who_may_only_view(self, api, client):
        assert self.send(api, client, user='viewer@one.test').status_code == 403
        assert api.db.telemetry.inserted == []


class TestStandardKey:
    """A key that names no device, as older installations issued them."""

    KEY = 'standard-key-of-one'

    class _Keys:
        def __init__(self, organization):
            self.record = {'name': 'old key', **({'organization_id': organization} if organization else {})}

        def find_one(self, query, *_):
            wanted = hashlib.sha256(TestStandardKey.KEY.encode()).hexdigest()
            return dict(self.record) if query.get('key_hash') == wanted else None

        def update_one(self, *_, **__):
            pass

    def send(self, api, client, endpoint, devices, organization='org-1'):
        api.db.api_keys = self._Keys(organization)
        rule = next(r.rule for r in client.application.url_map.iter_rules() if r.endpoint == endpoint)
        readings = [{'device_id': d, 'data': {'t': 1}, 'activity': 'idle'} for d in devices]
        body = {'telemetry': readings} if endpoint.endswith('batch') else readings[0]
        return client.post(rule, headers={'X-API-KEY': self.KEY}, json=body)

    SINGLE = ['telemetry.submit_telemetry', 'telemetry.submit_device_telemetry']

    @pytest.mark.parametrize('endpoint', SINGLE)
    def test_for_a_device_of_its_organization(self, api, client, endpoint):
        assert self.send(api, client, endpoint, ['pump-1']).status_code == 200
        assert [row[:2] for row in api.stored] == [('pump-1', 'org-1')]

    @pytest.mark.parametrize('endpoint', SINGLE)
    @pytest.mark.parametrize('device, organization', [('theirs-1', 'org-1'), ('nothing-1', 'org-1'),
                                                      ('pump-1', None), ('child-1', None)])
    def test_not_for_any_other(self, api, client, endpoint, device, organization):
        assert self.send(api, client, endpoint, [device], organization).status_code == 404
        assert api.stored == []

    def test_a_batch_stores_only_the_organizations_own(self, api, client):
        answer = self.send(api, client, 'telemetry.submit_telemetry_batch', ['theirs-1', 'pump-1'])
        assert [row[:2] for row in api.stored] == [('pump-1', 'org-1')]
        assert answer.get_json()['results']['errors'] == [{'index': 0, 'error': 'Device not found'}]


class TestBridgeRoute:

    def send(self, client, user, device='pump-1'):
        return client.post(_rule(client, '/bridge'), headers={'Authorization': f'Bearer {user}'},
                           json={'device_id': device, 'data': {'t': 1}})

    def test_a_relay_may_send_for_any_device(self, api, client):
        assert self.send(client, 'relay@one.test', 'theirs-1').status_code == 200
        assert api.stored == [('theirs-1', 'org-2', 'service_relay')]

    def test_an_administrator_sends_for_their_own_and_it_is_not_a_relay(self, api, client):
        assert self.send(client, 'admin@one.test').status_code == 200
        assert api.stored[0][:2] == ('pump-1', 'org-1') and api.stored[0][2] != 'service_relay'

    def test_not_for_another_organisation(self, api, client):
        assert self.send(client, 'admin@one.test', 'theirs-1').status_code == 404
        assert api.stored == []

    def test_not_a_user_who_may_only_view(self, api, client):
        assert self.send(client, 'viewer@one.test').status_code == 403
        assert api.stored == []


class TestGateway:

    def send(self, api, *devices):
        service = api.gateway.DeviceAuthService.__new__(api.gateway.DeviceAuthService)
        api.db = service._db = _Db()
        batch = [{'device_uuid': d, 'telemetry': {'t': 1}} for d in devices]
        answer = asyncio.run(service.process_gateway_telemetry_batch('gw-1', batch))
        return answer, [r['device_id'] for r in api.db.telemetry.inserted]

    def test_itself_and_the_devices_behind_it(self, api):
        answer, stored = self.send(api, 'gw-1', 'child-1')
        assert stored == ['gw-1', 'child-1'] and answer['errors'] == []

    @pytest.mark.parametrize('device', ['pump-1', 'theirs-1', None, {'$ne': None}])
    def test_not_any_other_device(self, api, device):
        answer, stored = self.send(api, device, 'child-1')
        assert stored == ['child-1'] and answer['processed'] == 1 and len(answer['errors']) == 1
