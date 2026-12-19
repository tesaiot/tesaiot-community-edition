# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""POST /api/v1/devices/<id>/commands/config: who may send a command, what may
be sent, and what the answer and the audit record say about it.

The real login and permission decorators and the real paho client are used; the
database and the audit store are stand-ins, and the broker is a small one on
localhost that can be told how to misbehave. Flask, PyJWT, jsonschema, paho and
pymongo are needed; where they are not installed the module is skipped.
"""

import importlib.util
import os
import socket
import sys
import threading
import types

import pytest

flask = pytest.importorskip('flask')
bson = pytest.importorskip('bson')
pytest.importorskip('jwt')
pytest.importorskip('jsonschema')
pytest.importorskip('paho.mqtt.client')

_HERE = os.path.dirname(os.path.abspath(__file__))
_API_DIR = os.path.abspath(os.path.join(_HERE, '..', '..', 'api'))
ROOT = 'ce_api_command'
URL = '/api/v1/devices/{}/commands/config'
ORG_KEY = 'tesaiot_org_abc12345_' + 'a' * 32

USERS = {
    'operator@one.test': {'email': 'operator@one.test', 'role': 'organization_admin', 'organization_id': 'org-1'},
    'viewer@one.test': {'email': 'viewer@one.test', 'role': 'user', 'organization_id': 'org-1'},
    'nobody@none.test': {'email': 'nobody@none.test', 'role': 'organization_admin'},
}
DEVICES = [
    {'device_id': 'pump-1', 'organization_id': 'org-1', 'name': 'Pump'},
    {'device_id': 'theirs-1', 'organization_id': 'org-2', 'name': 'Not ours'},
    {'device_id': 'orphan-1', 'name': 'In no organization'},
]


class _Users:
    def find_one(self, query, *_):
        user = USERS.get(query.get('email'))
        return dict(user, _id='u-' + user['email']) if user else None


class _Devices:
    def find_one(self, query, *_):
        # like MongoDB, a query for None also matches a document without the field
        return next((d for d in DEVICES if all(d.get(k) == v for k, v in query.items())), None)


class _Db:
    users = _Users()
    devices = _Devices()


class _Broker:
    """MQTT 3.1.1, one connection at a time. `behaviour`:

    ok            accepts the connection and acknowledges the message
    refuses       answers CONNECT with "not authorized"
    mute          never answers CONNECT
    no_ack        accepts, takes the message and never acknowledges it
    hangs_up      accepts, takes the message and closes the connection
    """

    def __init__(self):
        self.behaviour = 'ok'
        self.published = []
        self._server = socket.socket()
        self._server.bind(('127.0.0.1', 0))
        self._server.listen(8)
        self.port = self._server.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def close(self):
        try:
            self._server.shutdown(socket.SHUT_RDWR)  # wakes accept(); close() alone leaves the port open
        except OSError:
            pass
        self._server.close()

    def _accept(self):
        while True:
            try:
                connection, _ = self._server.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(connection,), daemon=True).start()

    def _serve(self, connection):
        stream = connection.makefile('rb')
        try:
            while True:
                head = stream.read(1)
                if not head:
                    return
                length, shift = 0, 0
                while True:
                    byte = stream.read(1)[0]
                    length |= (byte & 0x7F) << shift
                    shift += 7
                    if not byte & 0x80:
                        break
                body = stream.read(length)
                kind = head[0] >> 4
                if kind == 1 and self.behaviour != 'mute':
                    connection.sendall(b'\x20\x02\x00' + (b'\x05' if self.behaviour == 'refuses' else b'\x00'))
                elif kind == 3:
                    end = 2 + int.from_bytes(body[:2], 'big')
                    self.published.append((body[2:end].decode(), body[end + 2:], (head[0] >> 1) & 3, bool(head[0] & 1)))
                    if self.behaviour == 'hangs_up':
                        connection.shutdown(socket.SHUT_RDWR)
                        return
                    if self.behaviour == 'ok':
                        connection.sendall(b'\x40\x02' + body[end:end + 2])
                elif kind == 14:
                    return
        except (OSError, IndexError):
            return
        finally:
            stream.close()
            connection.close()


class _Audit:
    """Stands for audit_log: keeps what it was given; `failing` statuses are not stored."""

    def __init__(self):
        self.records = []
        self.failing = set()

    def __call__(self, action, user, resource_type, resource_id=None, details=None, status='success', **_):
        if status in self.failing:
            return False
        self.records.append({'action': action, 'email': user['email'], 'type': resource_type, 'id': resource_id,
                             'details': details, 'status': status})
        return True

    @property
    def statuses(self):
        return [r['status'] for r in self.records]


def _package(name, path=None):
    module = types.ModuleType(name)
    if path is not None:
        module.__path__ = [path]
    sys.modules[name] = module
    return module


def _load(name, *parts):
    spec = importlib.util.spec_from_file_location(f'{ROOT}.{name}', os.path.join(_API_DIR, *parts))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope='module')
def modules():
    audit = _Audit()
    _package(ROOT, _API_DIR)
    for sub in ('core', 'services', 'utils', 'controllers'):
        _package(f'{ROOT}.{sub}', os.path.join(_API_DIR, sub))

    database = _package(f'{ROOT}.core.database')
    database.get_db = lambda: _Db()
    database.get_redis = lambda: None

    audit_service = _package(f'{ROOT}.services.audit_service')
    audit_service.AuditAction = types.SimpleNamespace(DEVICE_COMMAND='device.command')
    audit_service.audit_log = audit

    _load('core.rbac', 'core', 'rbac.py')
    auth = _load('core.auth', 'core', 'auth.py')
    _load('utils.validation', 'utils', 'validation.py')
    command = _load('controllers.device_commands', 'controllers', 'device_commands.py')
    return types.SimpleNamespace(auth=auth, command=command, audit=audit)


@pytest.fixture()
def app(modules, monkeypatch):
    # the token is the e-mail address: signing and expiry are tested elsewhere
    monkeypatch.setattr(modules.auth, 'verify_token',
                        lambda token: ({'email': token}, None) if token in USERS else (None, 'Invalid token'))
    broker = _Broker()
    monkeypatch.setenv('TESA_MQTT_BROKER_HOST', '127.0.0.1')
    monkeypatch.setenv('TESA_MQTT_BROKER_PORT', str(broker.port))
    monkeypatch.setenv('MQTT_PASSWORD', 'not-a-real-password')
    monkeypatch.setattr(modules.command, 'BROKER_TIMEOUT', 0.5, raising=False)
    modules.audit.records.clear()
    modules.audit.failing = set()
    flask_app = flask.Flask('command')
    flask_app.register_blueprint(modules.command.device_commands_bp)
    yield types.SimpleNamespace(client=flask_app.test_client(), audit=modules.audit, broker=broker)
    broker.close()


def send(app, device='pump-1', user='operator@one.test', headers=None, **body):
    if headers is None:
        headers = {'Authorization': f'Bearer {user}'} if user else {}
    if not body:
        body = {'json': {'run': 1}}
    return app.client.post(URL.format(device), headers=headers, **body)


def nothing_happened(app):
    return app.broker.published == [] and app.audit.records == []


class TestWhoMaySend:

    def test_without_a_login(self, app):
        assert send(app, user=None).status_code == 401
        assert nothing_happened(app)

    def test_a_read_only_organisation_key_cannot_send(self, app):
        for headers in ({'X-API-KEY': ORG_KEY}, {'Authorization': f'Bearer {ORG_KEY}'}):
            assert send(app, headers=headers).status_code == 401
        assert app.client.post(URL.format('pump-1') + f'?api_key={ORG_KEY}', json={'run': 1}).status_code == 401
        assert nothing_happened(app)

    def test_a_user_who_may_only_view(self, app):
        assert send(app, user='viewer@one.test').status_code == 403
        assert nothing_happened(app)

    def test_a_device_of_another_organisation_looks_like_no_device(self, app):
        theirs = send(app, device='theirs-1')
        missing = send(app, device='nothing-1')
        assert theirs.status_code == missing.status_code == 404
        assert theirs.get_json() == missing.get_json()
        assert nothing_happened(app)

    def test_a_user_in_no_organisation_reaches_no_device(self, app):
        for device in ('orphan-1', 'pump-1'):
            r = send(app, device=device, user='nobody@none.test')
            assert r.status_code == 404
        assert nothing_happened(app)


class TestWhatMayBeSent:

    @pytest.mark.parametrize('raw', ['[1, 2]', '"run"', '7', 'null', 'not json', '{"v": NaN}', '{"v": "\\ud800"}'])
    def test_only_a_json_object(self, app, raw):
        r = send(app, data=raw, headers={'Authorization': 'Bearer operator@one.test', 'Content-Type': 'application/json'})
        assert r.status_code == 400
        assert nothing_happened(app)

    def test_255_bytes_go_and_256_do_not(self, app):
        # {"k":"..."} is 8 bytes around the value; a Thai letter is 3 bytes
        assert send(app, json={'k': 'x' * 247}).status_code == 202
        assert len(app.broker.published[-1][1]) == 255
        for value in ('x' * 248, 'ก' * 83):
            assert send(app, json={'k': value}).status_code == 413
        assert len(app.broker.published) == 1

    def test_the_published_message(self, app):
        r = send(app, json={'crah': 26, 'note': 'ร้อน'})
        assert r.status_code == 202
        assert app.broker.published == [('device/pump-1/commands/config', '{"crah":26,"note":"ร้อน"}'.encode(), 1, False)]
        assert r.get_json()['status'] == 'sent'


class TestTheRecord:

    def test_who_and_what_is_recorded_before_and_after(self, app):
        assert send(app, json={'run': 0}).status_code == 202
        assert app.audit.statuses == ['requested', 'success']
        first, second = app.audit.records
        assert first['details'] == second['details']
        assert first['details']['command_id']
        assert (first['action'], first['email'], first['type'], first['id']) == ('device.command', 'operator@one.test', 'device', 'pump-1')
        assert first['details']['command'] == '{"run":0}'
        assert first['details']['device_name'] == 'Pump'

    @pytest.mark.parametrize('raw', ['{"v":99999999999999999999}', '{"a\\u0000b":1}'])
    def test_whatever_can_be_sent_can_be_stored(self, app, raw):
        r = send(app, data=raw, headers={'Authorization': 'Bearer operator@one.test'})
        assert r.status_code == 202
        for record in app.audit.records:
            bson.encode(record['details'])  # raises for what MongoDB cannot hold
        assert app.audit.records[0]['details']['command'].encode() == app.broker.published[0][1]

    def test_nothing_is_sent_that_cannot_be_recorded(self, app):
        app.audit.failing = {'requested'}
        r = send(app)
        assert r.status_code == 503
        assert r.get_json()['code'] == 'AUDIT_UNAVAILABLE'
        assert nothing_happened(app)

    def test_a_result_that_cannot_be_recorded_does_not_change_the_answer(self, app):
        app.audit.failing = {'success'}
        assert send(app).status_code == 202
        assert app.audit.statuses == ['requested']


class TestTheAnswer:

    def assert_not_sent(self, app, r):
        assert r.status_code == 502, r.get_data(as_text=True)
        assert r.get_json()['code'] == 'COMMAND_NOT_SENT'
        assert app.broker.published == []
        assert app.audit.statuses == ['requested', 'failure']

    def test_no_broker(self, app):
        app.broker.close()
        self.assert_not_sent(app, send(app))

    @pytest.mark.parametrize('behaviour', ['refuses', 'mute'])
    def test_a_broker_that_does_not_take_the_connection(self, app, behaviour):
        app.broker.behaviour = behaviour
        self.assert_not_sent(app, send(app))

    def test_without_a_broker_password(self, app, monkeypatch):
        monkeypatch.delenv('MQTT_PASSWORD')
        self.assert_not_sent(app, send(app))

    @pytest.mark.parametrize('behaviour', ['no_ack', 'hangs_up'])
    def test_a_message_handed_over_but_not_acknowledged(self, app, behaviour):
        app.broker.behaviour = behaviour
        r = send(app)
        assert r.status_code == 504, r.get_data(as_text=True)
        assert r.get_json()['code'] == 'COMMAND_UNCONFIRMED'
        assert len(app.broker.published) == 1
        assert app.audit.statuses == ['requested', 'unconfirmed']


def test_the_audit_log_can_be_read_for_one_device(app, modules, monkeypatch):
    asked = []
    service = sys.modules[f'{ROOT}.services.audit_service']
    monkeypatch.setattr(service, 'audit_service', types.SimpleNamespace(
        get_audit_logs=lambda user, filters, limit: asked.append(filters) or []), raising=False)
    logging_service = types.ModuleType(f'{ROOT}.services.logging_service')
    logging_service.logging_service = logging_service.LogType = logging_service.LogLevel = object()
    extras = types.ModuleType('psycopg2.extras')
    extras.RealDictCursor = object
    psycopg2 = types.ModuleType('psycopg2')
    psycopg2.extras, psycopg2.sql = extras, object()
    for name, module in ((logging_service.__name__, logging_service), ('psycopg2', psycopg2), ('psycopg2.extras', extras)):
        monkeypatch.setitem(sys.modules, name, module)
    logs = _load('controllers.logs', 'controllers', 'logs.py')
    flask_app = flask.Flask('logs')
    flask_app.register_blueprint(logs.logs_bp, url_prefix='/api/v1/logs')

    r = flask_app.test_client().get('/api/v1/logs/audit?action=device.command&resource_id=pump-1',
                                    headers={'Authorization': 'Bearer operator@one.test'})

    assert r.status_code == 200, r.get_data(as_text=True)
    assert asked == [{'action': 'device.command', 'resource.id': 'pump-1'}]


@pytest.fixture()
def audit_api(app, modules, monkeypatch):
    """GET /api/v1/logs/audit with a store that records what it was asked for."""
    asked = []
    service = sys.modules[f'{ROOT}.services.audit_service']
    monkeypatch.setattr(service, 'audit_service', types.SimpleNamespace(
        get_audit_logs=lambda user, filters, limit: asked.append(dict(filters)) or [
            {'action': 'device.command', 'metadata': {'ip_address': '10.0.0.7', 'user_agent': 'browser', 'session_id': ''}}
        ]), raising=False)
    logging_service = types.ModuleType(f'{ROOT}.services.logging_service')
    logging_service.logging_service = logging_service.LogType = logging_service.LogLevel = object()
    extras = types.ModuleType('psycopg2.extras')
    extras.RealDictCursor = object
    psycopg2 = types.ModuleType('psycopg2')
    psycopg2.extras, psycopg2.sql = extras, object()
    for name, module in ((logging_service.__name__, logging_service), ('psycopg2', psycopg2), ('psycopg2.extras', extras)):
        monkeypatch.setitem(sys.modules, name, module)
    flask_app = flask.Flask('logs')
    flask_app.register_blueprint(_load('controllers.logs', 'controllers', 'logs.py').logs_bp, url_prefix='/api/v1/logs')
    client = flask_app.test_client()

    def read(role, query='', organization_id='org-1'):
        email = f'{role}@one.test'
        user = {'email': email, 'role': role}
        if organization_id:
            user['organization_id'] = organization_id
        monkeypatch.setitem(USERS, email, user)
        return client.get(f'/api/v1/logs/audit?{query}', headers={'Authorization': f'Bearer {email}'})

    return types.SimpleNamespace(read=read, asked=asked)


class TestWhoMayReadTheAuditLog:

    @pytest.mark.parametrize('role', ['admin', 'organization_admin', 'org_admin', 'super_admin'])
    def test_an_administrator_reads_all_of_it(self, audit_api, role):
        for query in ('', 'action=user.login', 'action=device.command'):
            assert audit_api.read(role, query).status_code == 200
        assert audit_api.asked == [{}, {'action': 'user.login'}, {'action': 'device.command'}]

    @pytest.mark.parametrize('role', ['manager', 'org_user', 'service'])
    def test_who_may_update_devices_reads_device_commands_only(self, audit_api, role):
        assert audit_api.read(role, 'action=device.command&resource_id=pump-1').status_code == 200
        assert audit_api.asked == [{'action': 'device.command', 'resource.type': 'device', 'resource.id': 'pump-1'}]
        for query in ('', 'action=user.login', 'resource_type=device', 'action=device.command&resource_type=user'):
            assert audit_api.read(role, query).status_code == 403, query
        assert len(audit_api.asked) == 1

    @pytest.mark.parametrize('role', ['user', 'guest', 'device', 'no-such-role'])
    def test_anyone_else_reads_nothing(self, audit_api, role):
        for query in ('', 'action=device.command'):
            assert audit_api.read(role, query).status_code == 403
        assert audit_api.asked == []

    def test_a_user_in_no_organisation_reads_nothing(self, audit_api):
        assert audit_api.read('admin', organization_id=None).status_code == 403
        assert audit_api.asked == []

    def test_only_an_administrator_sees_where_others_connected_from(self, audit_api):
        def metadata(role):
            answer = audit_api.read(role, 'action=device.command')
            return answer.get_json()['audit_logs'][0]['metadata']

        assert metadata('admin')['ip_address'] == '10.0.0.7'
        assert metadata('admin')['user_agent'] == 'browser'
        for role in ('manager', 'org_user', 'service'):
            assert 'ip_address' not in metadata(role), role
            assert 'user_agent' not in metadata(role), role


@pytest.fixture
def analytics(app, modules, monkeypatch):
    """GET /api/v1/dashboard/realtime/security-analytics over two violation rows."""
    rows = [{'action': 'security.permission_violation', 'status': 'violation', 'user': {'email': 'x@one.test'}},
            {'action': 'security.access_denied', 'status': 'violation', 'user': {'email': 'y@one.test'}}]
    service = sys.modules[f'{ROOT}.services.audit_service']
    monkeypatch.setattr(service, 'audit_service', types.SimpleNamespace(
        get_audit_logs=lambda user, filters, limit: list(rows), collection=None), raising=False)
    for name, attribute in (('realtime_analytics_service', 'realtime_analytics_service'),
                            ('dashboard_modular_bridge', 'dashboard_bridge'),
                            ('dashboard', 'DashboardStatsService'),
                            ('security_health_service', 'security_health_service'),
                            ('certificate_monitoring_service', 'certificate_monitoring_service')):
        module = types.ModuleType(f'{ROOT}.services.{name}')
        setattr(module, attribute, types.SimpleNamespace(get_security_metrics=lambda: {}))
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
    client = flask_app.test_client()

    def read(role):
        email = f'{role}@one.test'
        monkeypatch.setitem(USERS, email, {'email': email, 'role': role, 'organization_id': 'org-1'})
        answer = client.get('/api/v1/dashboard/realtime/security-analytics', headers={'Authorization': f'Bearer {email}'})
        assert answer.status_code == 200
        return answer.get_json()['data'] if 'data' in answer.get_json() else answer.get_json()

    return read


class TestSecurityAnalyticsViolationRows:

    @pytest.mark.parametrize('role', ['admin', 'organization_admin', 'super_admin'])
    def test_an_administrator_sees_the_rows(self, analytics, role):
        assert len(analytics(role)['rbac_analytics']['violations']) == 2
        assert len(analytics(role)['rbac_violations']) == 2

    @pytest.mark.parametrize('role', ['manager', 'org_user', 'user', 'guest'])
    def test_others_see_the_counts_without_the_rows(self, analytics, role):
        rbac = analytics(role)['rbac_analytics']
        assert rbac['violations'] == []
        assert analytics(role)['rbac_violations'] == []
        assert rbac['privilege_escalation_attempts'] == 1
        assert rbac['unauthorized_api_calls'] == 1


class _Cursor:
    """Just enough of a psycopg2 cursor: keeps the query it was given."""

    def __init__(self, asked, rows):
        self.asked, self.rows = asked, rows

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.asked.append((' '.join(sql.split()), list(params or [])))

    def fetchall(self):
        return [dict(row) for row in self.rows]


@pytest.fixture
def activity_api(app, modules, monkeypatch):
    """GET /api/v1/logs/activity over one row that says where it came from."""
    asked = []
    rows = [{'user_id': None, 'organization_id': 'org-1', 'action': 'user.login', 'result': 'success',
             'resource_type': 'user', 'resource_id': None, 'client_ip': '10.0.0.7', 'user_agent': 'browser',
             'metadata': {'ip_address': '10.0.0.7', 'user_agent': 'browser', 'note': 'kept'}}]
    connection = types.SimpleNamespace(cursor=lambda cursor_factory=None: _Cursor(asked, rows))
    logging_service = types.ModuleType(f'{ROOT}.services.logging_service')
    logging_service.logging_service = types.SimpleNamespace(_get_connection=lambda: connection,
                                                            _put_connection=lambda conn: None)
    logging_service.LogType = logging_service.LogLevel = object()
    extras = types.ModuleType('psycopg2.extras')
    extras.RealDictCursor = object
    psycopg2 = types.ModuleType('psycopg2')
    psycopg2.extras, psycopg2.sql = extras, object()
    for name, module in ((logging_service.__name__, logging_service), ('psycopg2', psycopg2), ('psycopg2.extras', extras)):
        monkeypatch.setitem(sys.modules, name, module)
    flask_app = flask.Flask('logs')
    flask_app.register_blueprint(_load('controllers.logs', 'controllers', 'logs.py').logs_bp, url_prefix='/api/v1/logs')
    client = flask_app.test_client()

    def read(role, organization_id='org-1'):
        email = f'{role}@one.test'
        user = {'email': email, 'role': role}
        if organization_id:
            user['organization_id'] = organization_id
        monkeypatch.setitem(USERS, email, user)
        return client.get('/api/v1/logs/activity', headers={'Authorization': f'Bearer {email}'})

    return types.SimpleNamespace(read=read, asked=asked)


class TestWhoReadsWhichActivity:

    @pytest.mark.parametrize('role', ['admin', 'super_admin', 'organization_admin', 'org_admin', 'manager',
                                      'user', 'org_user', 'service', 'guest', 'device'])
    def test_everyone_but_the_platform_reads_one_organisation(self, activity_api, role):
        assert activity_api.read(role).status_code == 200
        sql, params = activity_api.asked[-1]
        assert 'organization_id = %s' in sql and params[0] == 'org-1'

    @pytest.mark.parametrize('role,organisation', [('no-such-role', 'org-1'), ('user', None), ('admin', None)])
    def test_an_unknown_role_or_no_organisation_reads_nothing(self, activity_api, role, organisation):
        assert activity_api.read(role, organisation).status_code == 403
        assert activity_api.asked == []

    def test_only_an_administrator_sees_where_others_connected_from(self, activity_api):
        def row(role):
            return activity_api.read(role).get_json()['data']['logs'][0]

        assert row('admin')['client_ip'] == '10.0.0.7'
        for role in ('manager', 'user'):
            seen = row(role)
            for part in (seen, seen['metadata'], seen['details']):
                assert not {'client_ip', 'ip_address', 'user_agent'} & set(part), role
            assert seen['metadata']['note'] == 'kept'


class _Failures:
    """The audit collection, as far as the two failed-login queries use it. Like pymongo's, it has no truth value."""

    def __init__(self):
        self.asked = []

    def __bool__(self):
        raise NotImplementedError('compare with None instead')

    def count_documents(self, query):
        self.asked.append(query)
        return 1

    def find(self, query, fields=None):
        self.asked.append(query)
        rows = [{'username': 'x@one.test', 'ip_address': '10.0.0.7', 'timestamp': '2026-12-19T10:00:00'}]
        return types.SimpleNamespace(sort=lambda *a: types.SimpleNamespace(limit=lambda n: rows))


class TestWhoseFailedLogins:

    def _read(self, analytics, monkeypatch, role):
        failures = _Failures()
        monkeypatch.setattr(sys.modules[f'{ROOT}.services.audit_service'].audit_service, 'collection', failures)
        return analytics(role), failures

    @pytest.mark.parametrize('role', ['admin', 'manager', 'user'])
    def test_count_and_list_are_the_organisations_own(self, analytics, monkeypatch, role):
        data, failures = self._read(analytics, monkeypatch, role)
        assert [query.get('organization_id') for query in failures.asked] == ['org-1', 'org-1']
        assert data['failed_auth_attempts']['count'] == 1
        attempt = data['failed_auth_attempts']['recent_attempts'][0]
        assert attempt['ip_address'] == ('10.0.0.7' if role == 'admin' else '')

    def test_an_unknown_role_gets_none(self, analytics, monkeypatch):
        data, failures = self._read(analytics, monkeypatch, 'no-such-role')
        assert failures.asked == []
        assert data['failed_auth_attempts'] == {'count': 0, 'recent_attempts': []}
