# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""When the server may make a device's key: whenever nobody said otherwise."""

import importlib.util
import os
import re
import sys
import types
from unittest.mock import MagicMock

import pytest

flask = pytest.importorskip('flask')
pytest.importorskip('cryptography')

from test_device_command import ROOT, USERS, _API_DIR, _load, app, modules  # noqa: F401,E402  (fixtures)

VARIABLES = ('REQUIRE_CSR', 'ALLOW_SERVER_SIDE_KEY_GEN', 'RETAIN_PRIVATE_KEY_AT_REST')
ALLOWED = {'allow_server_side_key_gen': True, 'retain_private_key_at_rest': True}
ON = {'enforced': True}


def _database(policy=None):
    saved = [{'organization_id': 'org-1', 'certificate': policy}] if policy is not None else []
    db = MagicMock()
    db.org_policies.find_one = lambda query: next(
        (p for p in saved if p['organization_id'] == query['organization_id']), None)
    db.devices.find_one = lambda query, *_: (
        {'device_id': 'ours', 'organization_id': 'org-1'} if query.get('device_id') == 'ours' else None)
    return db


@pytest.fixture(autouse=True)
def no_operator_choice(monkeypatch):
    for variable in VARIABLES:
        monkeypatch.delenv(variable, raising=False)


@pytest.fixture(scope='module')
def rule():
    spec = importlib.util.spec_from_file_location('key_rules', os.path.join(_API_DIR, 'services', 'public_key.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.generation_refusal


@pytest.mark.parametrize('policy', [
    None, {}, {'early_renewal_threshold_days': 30}, {**ON, 'require_csr': False}, {**ON, **ALLOWED},
    {**ON, **ALLOWED, 'require_csr': True},
    # saved on the settings page and never enforced: what the page sends by default
    {'require_csr': True, 'allow_server_side_key_gen': False, 'retain_private_key_at_rest': False},
])
def test_generation_is_allowed_unless_somebody_said_otherwise(rule, policy):
    assert rule(_database(policy), 'org-1') is None


@pytest.mark.parametrize('policy, code', [
    ({'require_csr': True}, 'AUTO_GEN_DISABLED'),
    ({'allow_server_side_key_gen': False}, 'AUTO_GEN_DISABLED'),
    ({'require_csr': True, 'allow_server_side_key_gen': False}, 'AUTO_GEN_DISABLED'),
    ({'retain_private_key_at_rest': False}, 'PRIVATE_KEY_RETENTION_DISABLED'),
])
def test_what_was_enforced_is_followed(rule, policy, code):
    assert rule(_database({**ON, **policy}), 'org-1')[0] == code


def test_a_policy_that_cannot_be_read_refuses(rule):
    database = _database()

    def broken(query):
        raise ConnectionError('database away')

    database.org_policies.find_one = broken
    assert rule(database, 'org-1')[0] == 'POLICY_UNAVAILABLE'


def test_the_operator_can_set_it_too(rule, monkeypatch):
    monkeypatch.setenv('REQUIRE_CSR', 'true')
    assert rule(_database(), 'org-1')[0] == 'AUTO_GEN_DISABLED'
    assert rule(_database({**ON, **ALLOWED}), 'org-1') is None


@pytest.fixture
def issue(app, modules, monkeypatch):  # noqa: F811  (the imported fixtures)
    source = open(os.path.join(_API_DIR, 'controllers', 'certificates.py')).read()
    generated = []
    for name in set(re.findall(r'^\s*from \.\.services\.(\w+) import', source, re.M)) - {'public_key'}:
        module = types.ModuleType(f'{ROOT}.services.{name}')
        module.__getattr__ = lambda attribute: MagicMock()
        if name == 'certificate_service':
            module.issue_device_certificate = lambda device, user: generated.append(device) or {'ok': True}
        monkeypatch.setitem(sys.modules, module.__name__, module)
    core = sys.modules[f'{ROOT}.core.database']
    monkeypatch.setattr(core, 'get_vault', lambda: None, raising=False)
    certificates = _load('controllers.certificates', 'controllers', 'certificates.py')
    flask_app = flask.Flask('issue')
    flask_app.register_blueprint(certificates.certificates_bp, url_prefix='/certificates')
    client = flask_app.test_client()
    accounts = modules.auth.get_db().users
    monkeypatch.setitem(USERS, 'admin@one.test',
                        {'email': 'admin@one.test', 'role': 'organization_admin', 'organization_id': 'org-1'})

    def post(policy=None):
        database = _database(policy)
        database.users = accounts
        monkeypatch.setattr(certificates, 'get_db', lambda: database)
        monkeypatch.setattr(modules.auth, 'get_db', lambda: database)
        return client.post('/certificates/devices/ours/certificate', json={},
                           headers={'Authorization': 'Bearer admin@one.test'})

    return types.SimpleNamespace(post=post, generated=generated)


def test_an_installation_with_no_saved_policy_still_generates(issue):
    assert issue.post().status_code == 200
    assert issue.generated == ['ours']


def test_a_saved_refusal_stops_it(issue):
    answer = issue.post({**ON, 'require_csr': True, 'allow_server_side_key_gen': False})
    assert answer.status_code == 403 and answer.get_json()['error'] == 'AUTO_GEN_DISABLED'
    assert issue.generated == []


def test_a_saved_and_unenforced_refusal_does_not_stop_it(issue):
    assert issue.post({'require_csr': True, 'allow_server_side_key_gen': False}).status_code == 200
    assert issue.generated == ['ours']
