# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors
"""Certificate histories are read by someone who belongs to the organisation they are about."""

import os
import re
import sys
import types
from unittest.mock import MagicMock

import pytest

flask = pytest.importorskip('flask')
pytest.importorskip('cryptography')

from test_device_command import ROOT, USERS, _API_DIR, _load, app, modules  # noqa: F401,E402  (fixtures)

DEVICES = [{'device_id': 'ours', 'organization_id': 'org-1'}, {'device_id': 'theirs', 'organization_id': 'org-2'}]
HISTORY = 'devices/{}/history'
EVERY_ROUTE = [HISTORY.format('theirs'), 'rotation-history', 'audit/early-renewals']


class _Collection:
    def __init__(self, asked, name):
        self.asked, self.name = asked, name

    def _rows(self, query):
        self.asked.append((self.name, query))
        if self.name != 'devices':
            return []
        return [d for d in DEVICES if all(d.get(k) == v for k, v in query.items())]

    def find(self, query=None, *_):
        rows = self._rows(query or {})
        cursor = MagicMock()
        cursor.__iter__.side_effect = lambda: iter(rows)
        cursor.sort.return_value = cursor.skip.return_value = cursor.limit.return_value = cursor
        return cursor

    def find_one(self, query, *_):
        rows = self._rows(query)
        return rows[0] if rows else None

    def count_documents(self, query):
        return len(self._rows(query))

    def aggregate(self, pipeline):
        return self._rows(pipeline[0]['$match']) if pipeline else []


class _Database:
    def __init__(self):
        self.asked = []

    def __getattr__(self, name):
        return _Collection(self.asked, name)

    __getitem__ = __getattr__


@pytest.fixture
def certificates(app, modules, monkeypatch):  # noqa: F811  (the imported fixtures)
    source = open(os.path.join(_API_DIR, 'controllers', 'certificates.py')).read()
    for name in set(re.findall(r'^\s*from \.\.services\.(\w+) import', source, re.M)):
        module = types.ModuleType(f'{ROOT}.services.{name}')
        module.__getattr__ = lambda attribute: MagicMock()
        monkeypatch.setitem(sys.modules, module.__name__, module)
    database = _Database()
    core = sys.modules[f'{ROOT}.core.database']
    monkeypatch.setattr(core, 'get_db', lambda: database)
    # the login check looks the device up too: the same devices, its own accounts
    accounts = modules.auth.get_db().users
    monkeypatch.setattr(modules.auth, 'get_db',
                        lambda: types.SimpleNamespace(users=accounts, devices=database.devices))
    monkeypatch.setattr(core, 'get_vault', lambda: None, raising=False)
    flask_app = flask.Flask('certificates')
    flask_app.register_blueprint(_load('controllers.certificates', 'controllers', 'certificates.py').certificates_bp,
                                 url_prefix='/api/v1/certificates')
    client = flask_app.test_client()

    def read(role, path, organization_id='org-1'):
        email = f'{role}@one.test'
        user = {'email': email, 'role': role}
        if organization_id:
            user['organization_id'] = organization_id
        monkeypatch.setitem(USERS, email, user)
        return client.get('/api/v1/certificates/' + path, headers={'Authorization': f'Bearer {email}'})

    return types.SimpleNamespace(read=read, database=database)


@pytest.mark.parametrize('path', EVERY_ROUTE)
def test_no_organisation_reads_no_history(certificates, path):
    refused = 404 if path.startswith('devices/') else 403
    assert certificates.read('organization_admin', path, organization_id=None).status_code == refused
    assert [name for name, _ in certificates.database.asked if name not in ('devices', 'users')] == []


def test_another_organisations_device_is_refused_and_ones_own_is_read(certificates):
    assert certificates.read('organization_admin', HISTORY.format('theirs')).status_code == 404
    assert certificates.read('organization_admin', HISTORY.format('ours')).status_code == 200


def test_rotation_history_is_of_the_organisations_own_devices(certificates):
    assert certificates.read('organization_admin', 'rotation-history').status_code == 200
    asked = [query for name, query in certificates.database.asked if name == 'devices']
    assert {'organization_id': 'org-1'} in asked


def test_the_super_administrator_still_reads_across_organisations(certificates):
    assert certificates.read('super_admin', HISTORY.format('theirs'), organization_id=None).status_code == 200
