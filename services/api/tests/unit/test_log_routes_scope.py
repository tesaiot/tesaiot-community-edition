# Copyright TESAIoT Platform contributors
# SPDX-License-Identifier: Apache-2.0
"""The log routes give a reader their own organisation's records, and addresses to administrators only."""

import sys
import types

import pytest

flask = pytest.importorskip('flask')

from test_device_command import ROOT, USERS, _load, app, modules  # noqa: F401,E402  (fixtures)

ROLES = ['admin', 'organization_admin', 'manager', 'user']


class _Collection:
    def __init__(self, asked, name, documents=()):
        self.asked, self.name, self.documents = asked, name, list(documents)

    def _ask(self, query):
        self.asked.append((self.name, query))
        return [dict(d) for d in self.documents
                if all(d.get(k) in v['$in'] if isinstance(v, dict) and '$in' in v else
                       isinstance(v, dict) or d.get(k) == v for k, v in query.items())]

    def find(self, query, *a):
        rows = self._ask(query)
        cursor = types.SimpleNamespace()
        cursor.sort = lambda *a: cursor
        cursor.skip = lambda n: cursor
        cursor.limit = lambda n: rows
        return cursor

    def find_one(self, query):
        rows = self._ask(query)
        return rows[0] if rows else None

    def count_documents(self, query):
        return len(self._ask(query))

    def distinct(self, key, query=None):
        return sorted({d[key] for d in self._ask(query or {})})

    def aggregate(self, pipeline):
        return [{'_id': 'security', 'count': len(self._ask(pipeline[0]['$match']))}]


class _Database:
    def __init__(self):
        self.asked = []
        log = {'_id': 1, 'level': 'ERROR', 'category': 'security', 'message': 'm', 'ip_address': '10.0.0.7'}
        self.collections = {
            'devices': [{'device_id': 'ours', 'organization_id': 'org-1', 'status': 'online'},
                        {'device_id': 'theirs', 'organization_id': 'org-2', 'status': 'online'}],
            'device_logs': [{**log, 'device_id': 'ours', 'timestamp': None}, {**log, 'device_id': 'theirs', 'timestamp': None}],
            'enhanced_device_logs': [{**log, 'device_id': 'ours'}, {**log, 'device_id': 'theirs'}],
            'device_telemetry': [], 'telemetry_errors': [],
        }

    def __getattr__(self, name):
        return _Collection(self.asked, name, self.collections[name])

    def __getitem__(self, name):
        return getattr(self, name)

    def list_collection_names(self):
        return list(self.collections)


@pytest.fixture
def api(app, modules, monkeypatch):  # noqa: F811  (the imported fixtures)
    database, queries, analytics = _Database(), [], []

    def query_logs(filters, limit=100, offset=0, user_role=None, user_org_id=None):
        queries.append(dict(filters))
        return [{'id': 1, 'time': '2026-12-19T10:00:00', 'message': 'm', 'log_type': 'security',
                 'client_ip': '10.0.0.7', 'user_agent': 'browser', 'metadata': {'ip_address': '10.0.0.7'}}]

    def get_log_analytics(time_range, organization_id=None):
        analytics.append(organization_id)
        return {}

    logging_service = types.ModuleType(f'{ROOT}.services.logging_service')
    logging_service.logging_service = types.SimpleNamespace(query_logs=query_logs, get_log_analytics=get_log_analytics)
    logging_service.LogType = logging_service.LogLevel = object()
    device_logs_service = types.ModuleType(f'{ROOT}.services.device_logs_service')
    device_logs_service.device_logs_service = types.SimpleNamespace(
        get_device_logs=lambda **kw: [{'message': 'm', 'ip_address': '10.0.0.7'}])
    extras = types.ModuleType('psycopg2.extras')
    extras.RealDictCursor = object
    psycopg2 = types.ModuleType('psycopg2')
    psycopg2.extras, psycopg2.sql = extras, object()
    for name, module in ((logging_service.__name__, logging_service), (device_logs_service.__name__, device_logs_service),
                         ('psycopg2', psycopg2), ('psycopg2.extras', extras)):
        monkeypatch.setitem(sys.modules, name, module)
    core = sys.modules[f'{ROOT}.core.database']
    monkeypatch.setattr(core, 'get_db', lambda: database, raising=False)
    monkeypatch.setattr(core, 'db_manager', types.SimpleNamespace(mongo_db=database), raising=False)
    flask_app = flask.Flask('logs')
    flask_app.register_blueprint(_load('controllers.logs', 'controllers', 'logs.py').logs_bp, url_prefix='/api/v1/logs')
    flask_app.register_blueprint(_load('controllers.device_logs', 'controllers', 'device_logs.py').device_logs_bp)
    client = flask_app.test_client()

    def read(role, path, organization_id='org-1'):
        email = f'{role}@one.test'
        user = {'email': email, 'role': role}
        if organization_id:
            user['organization_id'] = organization_id
        monkeypatch.setitem(USERS, email, user)
        return client.get('/api/v1/' + path, headers={'Authorization': f'Bearer {email}'})

    return types.SimpleNamespace(read=read, database=database, queries=queries, analytics=analytics)


SYSTEM_LOGS = ['logs/phase1/dashboard', 'logs/phase1/critical', 'logs/critical-events']
EVERY_ROUTE = SYSTEM_LOGS + ['logs/analytics', 'logs/device/recent', 'logs/device/ours', 'logs/device/category-breakdown',
                             'logs/device/health-stats', 'devices/ours/logs/enhanced', 'devices/ours/logs/enhanced/errors']


@pytest.mark.parametrize('path', EVERY_ROUTE)
def test_an_unknown_role_or_no_organisation_reads_nothing(api, path):
    assert api.read('no-such-role', path).status_code == 403
    assert api.read('user', path, organization_id=None).status_code == 403
    assert api.queries == [] and api.analytics == [] and api.database.asked == []


@pytest.mark.parametrize('role', ROLES)
def test_system_logs_are_the_organisations_own(api, role):
    for path in SYSTEM_LOGS + ['logs/analytics']:
        assert api.read(role, path).status_code == 200, path
    assert api.queries and all(q['organization_id'] == 'org-1' for q in api.queries)
    assert api.analytics == ['org-1', 'org-1']


@pytest.mark.parametrize('role', ['manager', 'user'])
def test_addresses_in_system_logs_are_for_administrators(api, role):
    def row(who, path):
        data = api.read(who, path).get_json()
        return data['critical_logs'][0] if 'critical_logs' in data else data['recent_logs_by_category'].popitem()[1][0]

    for path in ('logs/phase1/dashboard', 'logs/phase1/critical'):
        assert row('admin', path)['client_ip'] == '10.0.0.7'
        seen = row(role, path)
        assert not {'client_ip', 'ip_address', 'user_agent'} & set(seen) | ({'ip_address'} & set(seen['metadata'])), path


@pytest.mark.parametrize('role', ROLES)
def test_device_logs_are_of_the_organisations_own_devices(api, role):
    recent = api.read(role, 'logs/device/recent').get_json()['data']['logs']
    assert [r['device_id'] for r in recent] == ['ours']
    assert api.read(role, 'logs/device/category-breakdown').get_json()['data']['breakdown']['security'] == 1
    health = api.read(role, 'logs/device/health-stats').get_json()['data']
    assert (health['total_devices'], health['devices_with_errors']) == (1, 1)
    assert api.read(role, 'logs/device/ours').status_code == 200
    assert api.read(role, 'logs/device/theirs').status_code == 404
    assert len(api.read(role, 'devices/ours/logs/enhanced').get_json()['logs']) == 1
    # another organisation's device answers like a device with no logs
    for path, key in (('devices/theirs/logs/enhanced', 'logs'), ('devices/theirs/logs/enhanced/errors', 'errors')):
        answer = api.read(role, path)
        assert answer.status_code == 200 and answer.get_json()[key] == [] and answer.get_json()['total'] == 0, path


def test_addresses_in_device_logs_are_for_administrators(api):
    for path, key in (('logs/device/ours', 'logs'), ('devices/ours/logs/enhanced', 'logs'), ('devices/ours/logs/enhanced/errors', 'errors')):
        assert api.read('admin', path).get_json()[key][0]['ip_address'] == '10.0.0.7', path
        assert 'ip_address' not in api.read('user', path).get_json()[key][0], path
