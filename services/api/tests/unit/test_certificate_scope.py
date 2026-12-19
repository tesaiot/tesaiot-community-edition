# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""Certificate routes: a user acts on the certificates of their own
organization's devices, and only a certificate manager changes them."""

import types

import pytest

flask = pytest.importorskip('flask')
pytest.importorskip('bson')
pytest.importorskip('jwt')
pytest.importorskip('jsonschema')
pytest.importorskip('cryptography')

from bson import ObjectId  # noqa: E402

from loading import Api, Collection  # noqa: E402

USERS = {
    'admin@one.test': {'_id': 'u-1', 'email': 'admin@one.test', 'role': 'organization_admin',
                       'organization_id': 'org-1'},
    'plain@one.test': {'_id': 'u-2', 'email': 'plain@one.test', 'role': 'user', 'organization_id': 'org-1'},
    'nobody@none.test': {'_id': 'u-3', 'email': 'nobody@none.test', 'role': 'organization_admin'},
}
THEIRS = ObjectId('6a0000000000000000000002')
DEVICES = [
    {'_id': ObjectId('6a0000000000000000000001'), 'device_id': 'pump-1', 'organization_id': 'org-1',
     'certificate_serial': '01'},
    {'_id': THEIRS, 'device_id': 'theirs-1', 'organization_id': 'org-2', 'certificate_serial': '02'},
    # a device of ours named after the database id of one of theirs
    {'_id': ObjectId('6a0000000000000000000003'), 'device_id': str(THEIRS), 'organization_id': 'org-1'},
]
OUTSIDERS = ['theirs-1', str(THEIRS), 'nothing-1']


@pytest.fixture(scope='module')
def api():
    api = Api('ce_api_certs')
    state = types.SimpleNamespace(db=None, calls=[])

    def acts(name, answer):
        def call(device_id, *args, **kwargs):
            state.calls.append((name, device_id))
            return answer
        return call

    api.stand_in('core.database', get_db=lambda: state.db, get_redis=lambda: None, get_vault=lambda: None)
    api.stand_in('services.audit_service')
    api.load('core.rbac')
    state.auth = api.load('core.auth')
    api.load('core.record_scope')
    api.stand_in('services.certificate_service', issue_device_certificate=acts('issue', {'certificate': {}}))
    api.stand_in('services.device_service', revoke_device_certificate=acts('revoke', True),
                 renew_device_certificate=acts('renew', {'serial': '03'}))
    state.monitoring = api.stand_in('services.certificate_monitoring_service')
    for name in ('services.notification_acl_service', 'services.key_provisioning_service',
                 'services.key_escrow_service', 'services.vault_key_service', 'services.telemetry_cache_service',
                 'services.device_logs_service', 'utils.bulk_create', 'utils.data_fixes', 'utils.timefmt'):
        api.stand_in(name)
    api.load('utils.validation')
    state.certificates = api.load('controllers.certificates')
    state.devices = api.load('controllers.devices')
    state.status = api.load('controllers.device_certificate_api')
    return state


@pytest.fixture()
def client(api, monkeypatch):
    requests = Collection()
    api.db = types.SimpleNamespace(
        users=Collection(*USERS.values()), devices=Collection(*DEVICES), org_policies=Collection(
            {'organization_id': 'org-1', 'certificate': {'require_csr': False, 'allow_server_side_key_gen': True,
                                                          'retain_private_key_at_rest': True}}),
        device_certificate_renewal_requests=requests)
    api.calls.clear()
    monkeypatch.setattr(api.auth, 'verify_token', lambda token: ({'email': token}, None))
    monkeypatch.setattr(api.status, '_get_device_alerts', lambda *a: [])
    app = flask.Flask('certs')
    app.register_blueprint(api.certificates.certificates_bp, url_prefix='/certificates')
    app.register_blueprint(api.devices.devices_bp, url_prefix='/devices')
    app.register_blueprint(api.status.device_cert_api_bp, url_prefix='/device')
    return app.test_client()


CHANGES = {
    'issue': '/certificates/devices/{}/certificate',
    'renew': '/devices/{}/certificate/renew',
    'revoke': '/devices/{}/certificate/revoke',
}
READS = ['/device/{}/certificate/status', '/device/{}/certificate/health', '/device/{}/certificate/alerts',
         '/device/{}/certificate/download', '/device/{}/certificate/renewal-status/r-1']


def ask(client, user, path, post):
    headers = {'Authorization': f'Bearer {user}'}
    return client.post(path, headers=headers, json={}) if post else client.get(path, headers=headers)


# revoke looks the device up by organization inside the service, which stands in here
@pytest.mark.parametrize('action', ['issue', 'renew'])
@pytest.mark.parametrize('device', OUTSIDERS)
def test_no_change_outside_the_organisation(api, client, action, device):
    assert ask(client, 'admin@one.test', CHANGES[action].format(device), True).status_code == 404
    assert api.calls == []


@pytest.mark.parametrize('action', CHANGES)
class TestChanges:

    def test_not_a_user_who_may_only_view(self, api, client, action):
        assert ask(client, 'plain@one.test', CHANGES[action].format('pump-1'), True).status_code == 403
        assert api.calls == []

    def test_their_own_device(self, api, client, action):
        r = ask(client, 'admin@one.test', CHANGES[action].format('pump-1'), True)
        assert r.status_code == 200, r.get_json()
        assert [device for _, device in api.calls] == ['pump-1']


class TestReads:

    @pytest.mark.parametrize('path', READS)
    @pytest.mark.parametrize('device', ['theirs-1', 'nothing-1'])
    def test_not_outside_the_organisation(self, client, path, device):
        r = ask(client, 'admin@one.test', path.format(device), False)
        assert r.status_code == 404 and r.get_json()['error'] == 'DEVICE_NOT_FOUND'

    def test_no_renewal_request_for_their_device(self, api, client):
        r = ask(client, 'plain@one.test', '/device/theirs-1/certificate/renew-request', True)
        assert r.status_code == 404
        assert api.db.device_certificate_renewal_requests.inserted == []

    def test_not_a_user_in_no_organisation(self, client):
        assert ask(client, 'nobody@none.test', '/device/pump-1/certificate/alerts', False).status_code == 404

    def test_their_own_alerts(self, client):
        assert ask(client, 'plain@one.test', '/device/pump-1/certificate/alerts', False).status_code == 200
