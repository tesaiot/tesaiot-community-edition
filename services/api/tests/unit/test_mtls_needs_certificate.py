# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""A device set to mtls signs in with its certificate, whatever the webhook
says about ports.

The requests go through the login route with the real payload handling and the
real sign-in service; only the database is stood in for.
"""

import types

import pytest

flask = pytest.importorskip('flask')
pytest.importorskip('bson')

from loading import Api, Collection  # noqa: E402

SECRET = 'unit-test-webhook-secret'
DEVICE = {'_id': 'd1', 'device_id': 'sensor-1', 'auth_mode': 'mtls', 'status': 'active',
          'organization_id': 'default-org'}


@pytest.fixture
def login(monkeypatch):
    monkeypatch.setenv('EMQX_WEBHOOK_SECRET', SECRET)
    api = Api('ce_api_mtls_needs_cert')
    db = types.SimpleNamespace(devices=Collection(DEVICE), mqtt_auth_log=Collection())
    api.stand_in('core.database', get_db=lambda: db, get_vault=lambda: None)
    api.stand_in('services.device_logs_service')
    api.load('services.mqtt_auth_service')
    app = flask.Flask(__name__)
    app.register_blueprint(api.load('controllers.emqx_auth').emqx_auth_bp)
    client = app.test_client()

    def post(**payload):
        body = {'clientid': 'sensor-1', 'username': 'sensor-1', 'password': '', **payload}
        return client.post('/api/v1/emqx/auth', json=body,
                           headers={'Authorization': f'Bearer {SECRET}'}).get_json()['result']

    return post


def test_its_certificate_signs_it_in(login):
    assert login(cert_common_name='sensor-1', sockport=8883) == 'allow'


@pytest.mark.parametrize('ports', [
    {'sockport': 8883},
    {'peerport': 8883},
    {'sockport': 8883, 'peerport': 8883},
    {'sockport': 8883, 'peerport': '${peerport}'},
])
def test_without_a_certificate_it_is_refused(login, ports):
    assert login(cert_common_name='', cert_subject='', **ports) == 'deny'
