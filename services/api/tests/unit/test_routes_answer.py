# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""Routes that answered 500 on a plain install: each one answers from what a
Community Edition install really has.

The database stand-in knows the columns of config/timescaledb/init-timescale.sql
and refuses what that schema does not have.
"""

import asyncio
import datetime
import os
import re
import sys
import types

import pytest

flask = pytest.importorskip('flask')

from test_device_command import ROOT, USERS, _load, app, modules  # noqa: F401,E402  (fixtures)

_HERE = os.path.dirname(os.path.abspath(__file__))
_SCHEMA = os.path.join(_HERE, '..', '..', '..', '..', 'config', 'timescaledb', 'init-timescale.sql')
NOW = datetime.datetime(2026, 12, 20, 1, 0, tzinfo=datetime.timezone.utc)


def _activity_columns():
    text = open(_SCHEMA).read()
    body = text.split('CREATE TABLE IF NOT EXISTS activity_logs (', 1)[1].split('\n);', 1)[0]
    return {line.split()[0] for line in body.splitlines() if line.strip() and not line.strip().startswith('PRIMARY')}


class _Cursor:
    """A CE TimescaleDB: activity_logs, two retention policies, no storage views."""

    def __init__(self, asked):
        self.asked, self.rows = asked, []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, query, params=None):
        self.asked.append((query, list(params or [])))
        bare = re.sub(r"'[^']*'", "''", query)
        # each placeholder gets its own parameter, in the order the query names them
        for found, value in zip(re.finditer(r'(ANY\()?%s', query), params or []):
            if bool(found.group(1)) != isinstance(value, list):
                raise RuntimeError('malformed array literal')
        if 'activity_logs' in bare:
            for missing in {'status', 'resource', 'details', 'user_email'} - _activity_columns():
                if re.search(rf'(?<![\w.]){missing}(?![\w(])(?!\s*,?\s*$)', re.sub(r'\bas\s+\w+', '', bare, flags=re.I)):
                    raise RuntimeError(f'column "{missing}" does not exist')
        for absent in ('FROM log_storage_stats', 'FROM get_log_storage_alerts', 'FROM estimate_log_storage_growth'):
            if absent in query:
                raise RuntimeError('relation does not exist')
        if 'job_stats' in query and 'application_name' in query and '.jobs' not in query:
            raise RuntimeError('column "application_name" does not exist')
        if 'to_regclass' in query:
            self.rows = [{'view': None, 'alerts': None, 'growth': None}]
        elif 'pg_database_size' in query:
            self.rows = [{'db_size': 1024 ** 3, 'size': 1024 ** 3}]
        elif 'timescaledb_information.jobs' in query:
            self.rows = [{'job_id': 1, 'proc_name': 'policy_retention', 'hypertable_name': 'activity_logs',
                          'drop_after': '90 days', 'schedule_interval': datetime.timedelta(days=1)}]
        elif 'GROUP BY' in query:
            self.rows = [{'category': 'device', 'count': 1}]
        elif 'COUNT(*)' in query:
            self.rows = [{'total': 1, 'failures': 1, 'warnings': 0, 'recent': 1, 'count': 0}]
        elif 'FROM activity_logs' in query:
            self.rows = [{'id': 7, 'time': NOW, 'user_id': 'u-1', 'organization_id': 'org-1', 'action': 'login',
                          'resource_type': 'device', 'resource_id': 'pump-1', 'result': 'failure',
                          'metadata': {'ip_address': '10.0.0.7'}}]
        else:
            self.rows = [{'connections': 1}]

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


@pytest.fixture
def logs_api(app, modules, monkeypatch):  # noqa: F811  (the imported fixtures)
    asked = []
    connection = types.SimpleNamespace(cursor=lambda **_: _Cursor(asked))
    logging_service = types.ModuleType(f'{ROOT}.services.logging_service')
    logging_service.logging_service = types.SimpleNamespace(_get_connection=lambda: connection,
                                                            _put_connection=lambda c: None)
    logging_service.LogType = logging_service.LogLevel = object()
    extras = types.ModuleType('psycopg2.extras')
    extras.RealDictCursor = object
    psycopg2 = types.ModuleType('psycopg2')
    psycopg2.extras, psycopg2.sql = extras, object()
    for name, module in ((logging_service.__name__, logging_service), ('psycopg2', psycopg2),
                         ('psycopg2.extras', extras)):
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setitem(sys.modules, 'docker', None)  # not installed in the API image
    flask_app = flask.Flask('logs')
    flask_app.register_blueprint(_load('controllers.logs', 'controllers', 'logs.py').logs_bp,
                                 url_prefix='/api/v1/logs')
    client = flask_app.test_client()

    def read(role, path, organization_id='org-1'):
        email = f'{role}@one.test'
        user = {'email': email, 'role': role}
        if organization_id:
            user['organization_id'] = organization_id
        monkeypatch.setitem(USERS, email, user)
        return client.get('/api/v1/logs/' + path, headers={'Authorization': f'Bearer {email}'})

    return types.SimpleNamespace(read=read, asked=asked)


@pytest.mark.parametrize('role', ['organization_admin', 'manager', 'user'])
def test_realtime_activity_is_read_from_the_real_columns_and_one_organisation(logs_api, role):
    answer = logs_api.read(role, 'activity/realtime?severity=error&category=device')

    assert answer.status_code == 200, answer.get_data(as_text=True)
    entry = answer.get_json()['logs'][0]
    assert (entry['status'], entry['severity'], entry['category']) == ('failure', 'error', 'device')
    assert logs_api.asked
    for query, params in logs_api.asked:
        assert 'organization_id = %s' in query and 'org-1' in params
    assert ('ip_address' in entry['details']) == (role == 'organization_admin')


def test_realtime_activity_needs_a_known_role_in_an_organisation(logs_api):
    assert logs_api.read('user', 'activity/realtime', organization_id=None).status_code == 403
    assert logs_api.read('no-such-role', 'activity/realtime').status_code == 403
    assert logs_api.asked == []


def test_system_metrics_answer_without_docker(logs_api):
    answer = logs_api.read('admin', 'metrics/system')

    assert answer.status_code == 200, answer.get_data(as_text=True)
    assert answer.get_json()['containers'] == []


def test_server_wide_metrics_are_for_administrators(logs_api):
    assert logs_api.read('user', 'metrics/system').status_code == 403


def test_storage_stats_report_the_retention_that_is_really_set(logs_api):
    answer = logs_api.read('admin', 'storage/stats')

    assert answer.status_code == 200, answer.get_data(as_text=True)
    body = answer.get_json()
    assert body['retention_policies'] == {'activity_logs': '90 days'}
    assert body['table_stats'] == body['alerts'] == body['growth_projections'] == []


def test_analytics_answers_without_the_flask_async_extra(app, modules, monkeypatch):  # noqa: F811
    async def analytics(**_):
        return {'data': {'ok': True}}

    for name, attribute in (('realtime_analytics_service', 'realtime_analytics_service'),
                            ('dashboard_modular_bridge', 'dashboard_bridge'),
                            ('dashboard', 'DashboardStatsService'),
                            ('security_health_service', 'security_health_service'),
                            ('certificate_monitoring_service', 'certificate_monitoring_service')):
        module = types.ModuleType(f'{ROOT}.services.{name}')
        setattr(module, attribute, types.SimpleNamespace(_initialized=True,
                                                         get_dashboard_analytics_with_parallel=analytics))
        monkeypatch.setitem(sys.modules, module.__name__, module)
    package = sys.modules[f'{ROOT}.services']
    monkeypatch.setattr(package, 'StatsService', object, raising=False)
    monkeypatch.setattr(package, 'SecurityAnalyticsService', object, raising=False)
    database = sys.modules[f'{ROOT}.core.database']
    for attribute in ('get_db', 'get_redis', 'get_vault', 'get_postgres_conn'):
        monkeypatch.setattr(database, attribute, lambda: object(), raising=False)
    flask_app = flask.Flask('dashboard')
    flask_app.register_blueprint(_load('controllers.dashboard', 'controllers', 'dashboard.py').dashboard_bp,
                                 url_prefix='/api/v1/dashboard')

    answer = flask_app.test_client().get('/api/v1/dashboard/analytics',
                                         headers={'Authorization': 'Bearer operator@one.test'})

    assert answer.status_code == 200, answer.get_data(as_text=True)
    assert answer.get_json() == {'data': {'ok': True}}


def test_the_bridge_without_a_modular_service_says_there_is_no_analytics(app, modules, monkeypatch):  # noqa: F811
    for name, attributes in {f'{ROOT}.services.feature_flags': 'feature_flags',
                             f'{ROOT}.services.parallel_runner': 'parallel_runner',
                             f'{ROOT}.modules': '', f'{ROOT}.modules.dashboard': '',
                             f'{ROOT}.modules.dashboard.interfaces': 'IDashboardService',
                             f'{ROOT}.modules.dashboard.models': '',
                             f'{ROOT}.modules.dashboard.models.dashboard_models':
                                 'DashboardStatsRequest DashboardAnalyticsRequest',
                             f'{ROOT}.core.di_container': 'container'}.items():
        module = types.ModuleType(name)
        module.__path__ = []
        for attribute in attributes.split():
            setattr(module, attribute, types.SimpleNamespace(is_enabled=lambda *a: False))
        monkeypatch.setitem(sys.modules, name, module)
    bridge = _load('services.dashboard_modular_bridge', 'services', 'dashboard_modular_bridge.py').dashboard_bridge
    bridge._initialized = True

    with flask.Flask('bridge').app_context():
        answer = asyncio.run(bridge.get_dashboard_analytics_with_parallel('org-1', '24h', {'_id': 'u-1'}))

    assert answer == {'success': True, 'available': False, 'data': {}}


@pytest.fixture
def devices_api(app, modules, monkeypatch):  # noqa: F811
    stubs = {'device_service': ('get_devices_for_user create_device update_device delete_device update_device_status '
                                'get_device_telemetry ingest_device_telemetry renew_device_certificate '
                                'revoke_device_certificate CertificateRevocationError'),
             'telemetry_cache_service': 'telemetry_cache_service',
             'device_logs_service': 'device_logs_service',
             'notification_acl_service': 'notification_acl_service'}
    for name, attributes in stubs.items():
        module = types.ModuleType(f'{ROOT}.services.{name}')
        for attribute in attributes.split():
            setattr(module, attribute, type(attribute, (Exception,), {}))
        monkeypatch.setitem(sys.modules, module.__name__, module)
    for name in ('bulk_create', 'data_fixes', 'timefmt'):
        _load(f'utils.{name}', 'utils', f'{name}.py')
    flask_app = flask.Flask('devices')
    flask_app.register_blueprint(_load('controllers.devices', 'controllers', 'devices.py').devices_bp,
                                 url_prefix='/api/v1/devices')

    client = flask_app.test_client()
    headers = {'Authorization': 'Bearer operator@one.test'}
    return lambda path, **kw: client.open(f'/api/v1/devices/{path}', headers=headers, **kw)


@pytest.mark.parametrize('path', ['auto-registration/history', 'provisioning/history'])
def test_history_of_a_feature_this_edition_does_not_ship_is_empty(devices_api, path):
    answer = devices_api(path)

    assert answer.status_code == 200, answer.get_data(as_text=True)
    body = answer.get_json()
    assert (body['history'], body['total'], body['available']) == ([], 0, False)


def test_settings_of_a_feature_this_edition_does_not_ship_say_it_is_off(devices_api):
    answer = devices_api('auto-registration/settings')

    assert answer.status_code == 200, answer.get_data(as_text=True)
    assert (answer.get_json()['available'], answer.get_json()['auto_registration_enabled']) == (False, False)


def test_settings_of_a_feature_this_edition_does_not_ship_cannot_be_changed(devices_api):
    answer = devices_api('auto-registration/settings', method='PUT', json={'auto_registration_enabled': True})

    assert answer.status_code == 404, answer.get_data(as_text=True)
    assert answer.get_json()['available'] is False


def test_an_unhandled_error_is_not_hidden_by_the_audit_teardown(app, modules, monkeypatch):  # noqa: F811
    audit = _load('middleware.audit_middleware', 'middleware', 'audit_middleware.py')
    events = []
    monkeypatch.setattr(audit.AuditLogger, 'log_security_event', staticmethod(lambda **kw: events.append(kw)))
    monkeypatch.setattr(audit.AuditLogger, 'log_api_access', staticmethod(lambda **kw: None))
    flask_app = flask.Flask('broken')
    audit.AuditMiddleware(flask_app)

    @flask_app.route('/boom')
    def boom():
        raise ValueError('boom')

    assert flask_app.test_client().get('/boom').status_code == 500
    assert [(e['event_type'], e['details']['endpoint']) for e in events] == [('request_exception', 'boom')]
