# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""A Server-TLS bundle carries what the certificate policy allows: the same answer
the console shows."""

import io
import zipfile
from unittest.mock import MagicMock

import pytest

flask = pytest.importorskip('flask')

from loading import Api, Collection  # noqa: E402

DEVICE = {'_id': 'a1', 'device_id': 'dev-1', 'organization_id': 'org-1', 'name': 'Pump'}
ADMIN = {'_id': 'u1', 'email': 'admin@one.test', 'role': 'organization_admin', 'organization_id': 'org-1'}
CHAIN = '-----BEGIN CERTIFICATE-----\nroot\n-----END CERTIFICATE-----\n'
PASSWORD, API_KEY = 'example-password-only', 'example-key-only'
NAMES = ('allow_bundle_include_password', 'allow_bundle_include_api_key')
ROUTES = {'server_tls_bundle': 'download_server_tls_bundle',
          'mqtt_quic_server_tls_bundle': 'download_mqtt_quic_server_tls_bundle'}


class Bundles:
    def __init__(self):
        api = Api('ce_api_bundle_policy')
        self.db = MagicMock()
        self.db.devices = Collection(DEVICE)
        api.stand_in('core.auth', require_auth=lambda view: view)
        api.stand_in('core.database', get_db=lambda: self.db)
        api.stand_in('core.ca_root', root_ca_pem=lambda chain: CHAIN)
        self.passwords = api.stand_in('services.device_service')
        self.passwords.reset_device_password = MagicMock(return_value={'reset_token': 't'})
        self.passwords.retrieve_reset_password = MagicMock(return_value={'password': PASSWORD})
        self.keys = MagicMock()
        self.keys.regenerate_device_api_key.return_value = {'success': True, 'api_key': API_KEY}
        api.stand_in('services.device_auth_service', device_auth_service=self.keys)
        api.load('core.rbac')
        self.modules = {name: api.load(f'controllers.{name}') for name in ROUTES}
        for module in self.modules.values():
            module._fetch_ca_chain_pems = lambda: CHAIN

    def call(self, route, **saved):
        """The route's answer, asking for every secret; ``saved`` is the organization's policy."""
        self.db.org_policies = Collection(*([{'organization_id': 'org-1', 'certificate': saved}] if saved else []))
        with flask.Flask(__name__).test_request_context('/?include_password=true&include_api_key=true'):
            flask.g.current_user = ADMIN
            return getattr(self.modules[route], ROUTES[route])('dev-1')

    def download(self, route, **saved):
        """The text of every file in the archive."""
        answer = self.call(route, **saved)
        assert not isinstance(answer, tuple), answer
        answer.direct_passthrough = False
        archive = zipfile.ZipFile(io.BytesIO(answer.get_data()))
        return '\n'.join(archive.read(name).decode() for name in archive.namelist())


@pytest.fixture
def bundles(monkeypatch):
    for name in NAMES:
        monkeypatch.delenv(name.upper(), raising=False)
    return Bundles()


@pytest.mark.parametrize('route', ROUTES)
@pytest.mark.parametrize('saved', [{}, dict.fromkeys(NAMES, False)])
def test_blocked_by_policy(bundles, route, saved):
    text = bundles.download(route, **saved)
    assert PASSWORD not in text and API_KEY not in text
    # nothing was replaced on the device either
    bundles.passwords.reset_device_password.assert_not_called()
    bundles.keys.regenerate_device_api_key.assert_not_called()
    assert '- Include Password: false' in text
    assert 'Left out by the certificate policy: password' in text


@pytest.mark.parametrize('route', ROUTES)
def test_allowed_by_the_organization(bundles, route):
    text = bundles.download(route, **dict.fromkeys(NAMES, True))
    assert PASSWORD in text
    assert (API_KEY in text) == (route == 'server_tls_bundle')
    assert 'Left out by' not in text


@pytest.mark.parametrize('route', ROUTES)
def test_the_environment_sets_the_default_and_the_organization_wins(bundles, monkeypatch, route):
    monkeypatch.setenv('ALLOW_BUNDLE_INCLUDE_PASSWORD', 'true')
    assert PASSWORD in bundles.download(route)
    bundles.passwords.reset_device_password.reset_mock()
    assert PASSWORD not in bundles.download(route, allow_bundle_include_password=False)
    bundles.passwords.reset_device_password.assert_not_called()


def test_each_item_follows_its_own_setting(bundles):
    text = bundles.download('server_tls_bundle', allow_bundle_include_password=True)
    assert PASSWORD in text and API_KEY not in text
    assert 'Left out by the certificate policy: API key' in text
    bundles.keys.regenerate_device_api_key.assert_not_called()


@pytest.mark.parametrize('route', ROUTES)
def test_nothing_is_replaced_when_the_ca_chain_is_not_available(bundles, route):
    bundles.modules[route]._fetch_ca_chain_pems = lambda: ''
    answer = bundles.call(route, **dict.fromkeys(NAMES, True))
    assert answer[1] == 502
    bundles.passwords.reset_device_password.assert_not_called()
    bundles.keys.regenerate_device_api_key.assert_not_called()
