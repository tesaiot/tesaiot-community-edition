# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""Call every route of the real application with another organization's ids.

Run as a program (test_route_scope.py runs it in its own process, because it
replaces the data clients of the whole interpreter). The database is an
in-memory stand-in holding a "tenant" organization; every read of it, write to
it, and call to Vault, the broker or the time-series store that names the
tenant is recorded. Prints one JSON document.
"""

import copy
import json
import os
import signal
import sys
import tempfile
import time
from unittest.mock import MagicMock

SECRET = 'probe-secret-' + 'k' * 40
# the application makes its log folder at start; the default needs the image's /app
LOGS = tempfile.TemporaryDirectory(prefix='route-probe-logs-')
os.environ['LOG_DIR'] = LOGS.name
for name, value in {
        'FLASK_ENV': 'development', 'JWT_SECRET': SECRET, 'JWT_SECRET_KEY': SECRET, 'SECRET_KEY': SECRET,
        'MONGODB_HOST': '127.0.0.1', 'MONGODB_PORT': '1', 'MONGODB_USER': 'u', 'MONGODB_PASSWORD': 'p' * 24,
        'REDIS_HOST': '127.0.0.1', 'REDIS_PORT': '1', 'REDIS_PASSWORD': 'r' * 24, 'VAULT_ADDR': 'http://127.0.0.1:1',
        'POSTGRES_HOST': '127.0.0.1', 'POSTGRES_PORT': '1', 'POSTGRES_USER': 'u', 'POSTGRES_PASSWORD': 'q' * 24}.items():
    os.environ[name] = value

import psycopg2  # noqa: E402
import psycopg2.pool  # noqa: E402
import pymongo  # noqa: E402
import redis  # noqa: E402
import requests  # noqa: E402
import jwt  # noqa: E402
from bson import ObjectId  # noqa: E402

TENANT, OTHER = 'org-tenant', 'org-other'
MARK = 'TENANTDATA'
DEVICE, GATEWAY, CHILD = 'tenant-device', 'tenant-gateway', 'tenant-child'


def names_tenant(value):
    text = str(value)
    return 'tenant' in text or MARK in text


# -- the database ------------------------------------------------------------

EVENTS = []          # (kind, detail) for everything that touched the tenant
CALLER = {'org': None}
# tables whose rows belong to an organisation and are listed to users
LOG_TABLES = ('system_logs', 'security_logs', 'activity_logs', 'audit_logs', 'api_metrics')
OWN_ORG = {'name': None}


def _get(document, dotted):
    for part in dotted.split('.'):
        if not isinstance(document, dict) or part not in document:
            return None, False
        document = document[part]
    return document, True


def _matches(document, query):
    for key, wanted in (query or {}).items():
        if key == '$or':
            if not any(_matches(document, q) for q in wanted):
                return False
            continue
        if key == '$and':
            if not all(_matches(document, q) for q in wanted):
                return False
            continue
        if key.startswith('$'):
            continue
        value, present = _get(document, key)
        if isinstance(wanted, dict) and any(str(k).startswith('$') for k in wanted):
            for op, arg in wanted.items():
                if op == '$in' and value not in arg:
                    return False
                if op == '$nin' and value in arg:
                    return False
                if op == '$ne' and value == arg:
                    return False
                if op == '$exists' and present != bool(arg):
                    return False
                if op in ('$gt', '$gte', '$lt', '$lte'):
                    try:
                        if value is None or not {'$gt': value > arg, '$gte': value >= arg,
                                                 '$lt': value < arg, '$lte': value <= arg}[op]:
                            return False
                    except TypeError:
                        return False
        elif value != wanted and not (isinstance(value, list) and wanted in value):
            return False
    return True


class Cursor(list):
    def sort(self, *a, **k):
        return self

    def limit(self, n):
        return Cursor(self[:n]) if n else self

    def skip(self, n):
        return Cursor(self[n:])

    def to_list(self, *a, **k):
        return list(self)


# what an attempt may write even when it is refused
JOURNALS = ('audit', 'activity', 'system_events', 'metric')


class Collection:
    def __init__(self, name):
        self.name, self.docs = name, []

    def _hit(self, query):
        return [d for d in self.docs if _matches(d, query)]

    def _read(self, found):
        if any(d.get('organization_id') == TENANT or names_tenant(d.get('device_id')) for d in found) \
                and self.name not in ('users', 'organizations'):
            EVENTS.append(('read', self.name))

    def _write(self, verb, found, payload=None):
        if any(t in self.name for t in JOURNALS):
            return
        if any(names_tenant(d) for d in found) or (payload is not None and names_tenant(payload)):
            EVENTS.append(('write', f'{self.name}.{verb}'))

    def find_one(self, query=None, *a, **k):
        if query is not None and not isinstance(query, dict):
            query = {'_id': query}
        found = self._hit(query)[:1]
        self._read(found)
        return copy.deepcopy(found[0]) if found else None

    def find(self, query=None, *a, **k):
        found = self._hit(query)
        self._read(found)
        return Cursor(copy.deepcopy(found))

    def count_documents(self, query=None, *a, **k):
        found = self._hit(query)
        if CALLER['org'] != TENANT and any(d.get('organization_id') == TENANT for d in found):
            EVENTS.append(('count', self.name))
        return len(found)

    def estimated_document_count(self):
        return len(self.docs)

    def distinct(self, field, query=None, *a, **k):
        found = self._hit(query)
        self._read(found)
        return list({str(_get(d, field)[0]) for d in found if _get(d, field)[1]})

    def aggregate(self, pipeline, *a, **k):
        match = next((s['$match'] for s in pipeline if '$match' in s), None)
        self._read(self._hit(match))
        return Cursor()

    def insert_one(self, document, *a, **k):
        self._write('insert', [], document)
        document.setdefault('_id', ObjectId())
        return MagicMock(inserted_id=document['_id'], acknowledged=True)

    def insert_many(self, documents, *a, **k):
        for d in documents:
            self.insert_one(d)
        return MagicMock(inserted_ids=[d['_id'] for d in documents])

    def _change(self, verb, query, update, many, upsert=False):
        found = self._hit(query)
        found = found if many else found[:1]
        self._write(verb, found, None if found or not upsert else {'query': query, 'update': update})
        n = len(found)
        return MagicMock(matched_count=n, modified_count=n, deleted_count=n, upserted_id=None, acknowledged=True)

    def update_one(self, query, update=None, *a, upsert=False, **k):
        return self._change('update', query, update, False, upsert)

    def update_many(self, query, update=None, *a, upsert=False, **k):
        return self._change('update', query, update, True, upsert)

    def replace_one(self, query, document, *a, upsert=False, **k):
        return self._change('replace', query, document, False, upsert)

    def delete_one(self, query, *a, **k):
        return self._change('delete', query, None, False)

    def delete_many(self, query, *a, **k):
        return self._change('delete', query, None, True)

    def find_one_and_update(self, query, update, *a, **k):
        found = self._hit(query)[:1]
        self._write('update', found)
        return copy.deepcopy(found[0]) if found else None

    def find_one_and_delete(self, query, *a, **k):
        return self.find_one_and_update(query, None)

    def create_index(self, *a, **k):
        return 'index'

    def create_indexes(self, *a, **k):
        return []


class Database(dict):
    def __missing__(self, name):
        self[name] = Collection(name)
        return self[name]

    def __getattr__(self, name):
        if name.startswith('__'):
            raise AttributeError(name)
        return self[name]

    def get_collection(self, name, *a, **k):
        return self[name]

    def list_collection_names(self, *a, **k):
        return list(self)

    def command(self, *a, **k):
        return {'ok': 1}


DB = Database()


def oid(n):
    return ObjectId(f'{n:024x}')


PEOPLE = {
    'owner': {'_id': oid(1), 'email': 'owner@tenant.test', 'role': 'organization_admin', 'organization_id': TENANT},
    'outsider-admin': {'_id': oid(2), 'email': 'admin@other.test', 'role': 'organization_admin',
                       'organization_id': OTHER},
    'outsider-user': {'_id': oid(3), 'email': 'user@other.test', 'role': 'user', 'organization_id': OTHER},
    'viewer': {'_id': oid(4), 'email': 'viewer@tenant.test', 'role': 'user', 'organization_id': TENANT},
    'own-admin': {'_id': oid(6), 'email': 'dept@tenant.test', 'role': 'admin', 'organization_id': TENANT},
    'own-org-user': {'_id': oid(7), 'email': 'member@tenant.test', 'role': 'org_user', 'organization_id': TENANT},
    'outsider-role-admin': {'_id': oid(8), 'email': 'dept@other.test', 'role': 'admin', 'organization_id': OTHER},
    'outsider-org-user': {'_id': oid(9), 'email': 'member@other.test', 'role': 'org_user', 'organization_id': OTHER},
    # in the tenant organization, with no devices of their own
    'own-colleague': {'_id': oid(10), 'email': 'colleague@tenant.test', 'role': 'org_user', 'organization_id': TENANT},
}
# organisation API keys, with every scope such a key can hold
KEYS = {'own-key': (TENANT, 'tesaiot_org_tenant_' + 'a' * 32), 'outsider-key': (OTHER, 'tesaiot_org_other_' + 'b' * 32)}
SCOPES = ['devices:read', 'telemetry:read', 'certificates:read', 'organizations:read']
TENANT_USER = {'_id': oid(5), 'email': 'tenantdata-person@tenant.test', 'role': 'user', 'organization_id': TENANT,
               'name': MARK, 'is_active': True, 'status': 'active'}


def seed():
    DB.clear()
    for person in list(PEOPLE.values()) + [TENANT_USER]:
        DB['users'].docs.append(dict(person, is_active=True, status='active'))
    for n, org in enumerate((TENANT, OTHER), 10):
        DB['organizations'].docs.append({'_id': org, 'organization_id': org, 'name': org, 'id': org,
                                         'settings': {'note': MARK if org == TENANT else ''}})
    base = {'organization_id': TENANT, 'name': MARK, 'status': 'active', 'type': 'sensor', 'auth_type': 'server_tls',
            'certificate_serial': 'tenant-serial', 'certificate': MARK, 'certificate_status': 'valid',
            'certificate_info': {'serial_number': 'tenant-serial', 'note': MARK}, 'metadata': {'note': MARK},
            'private_key': MARK, 'api_key_prefix': MARK, 'mqtt_username': MARK, 'created_by': TENANT_USER['email'],
            # an org_user changes only devices that are theirs
            'owner_email': 'member@tenant.test'}
    DB['devices'].docs += [dict(base, _id=oid(100), device_id=DEVICE),
                           dict(base, _id=oid(101), device_id=GATEWAY, type='gateway'),
                           dict(base, _id=oid(102), device_id=CHILD, parent_gateway_id=GATEWAY)]
    DB['device_auth'].docs.append({'device_id': DEVICE, 'api_key_hash': MARK, 'organization_id': TENANT})
    for name in ('certificates', 'device_certificates', 'certificate_history', 'certificate_alerts',
                 'certificate_renewal_history', 'device_certificate_renewal_requests', 'device_groups',
                 'csr_workflows', 'device_logs', 'device_csr_workflows', 'certificate_batch_renewal_jobs',
                 'certificate_bulk_jobs', 'bulk_jobs', 'key_escrow', 'key_generation_sessions', 'key_download_tokens',
                 'provisioning_templates', 'device_templates', 'org_api_keys', 'api_keys', 'device_public_keys',
                 'provisioning_sessions', 'telemetry', 'device_telemetry', 'password_view_tokens', 'device_passwords',
                 'csr_workflow_status', 'enhanced_device_logs', 'certificate_auto_renewal', 'acme_settings', 'org_policies'):
        DB[name].docs.append({
            '_id': oid(200), 'id': 'tenant-id', 'organization_id': TENANT, 'device_id': DEVICE, 'name': MARK,
            'note': MARK, 'status': 'active', 'alert_id': 'tenant-id', 'job_id': 'tenant-id', 'group_id': 'tenant-id',
            'request_id': 'tenant-id', 'session_id': 'tenant-id', 'escrow_id': 'tenant-id', 'template_id': 'tenant-id',
            'token': 'tenant-id', 'key_id': 'tenant-id', 'serial_number': 'tenant-serial', 'device_ids': [DEVICE],
            'created_by': TENANT_USER['email'], 'user_email': TENANT_USER['email'], 'key_type': 'device_api_key'})
    from api.services import org_api_key_service
    for actor, (org, key) in KEYS.items():
        DB[org_api_key_service.COLLECTION].docs.append(
            {'id': actor, 'organization_id': org, 'key_hash': org_api_key_service._hash(key), 'status': 'active',
             'scopes': SCOPES, 'name': actor})


# -- everything else the application reaches ---------------------------------

class Redis:
    def __init__(self, *a, **k):
        self.data = {}

    def get(self, key):
        if names_tenant(key):
            EVENTS.append(('redis', 'get'))
        return None

    def ping(self):
        return True

    def pipeline(self, *a, **k):
        return MagicMock()

    def __getattr__(self, name):
        def call(*a, **k):
            if a and names_tenant(a[0]):
                EVENTS.append(('redis', name))
            return 0 if name in ('incr', 'ttl', 'delete', 'exists') else None
        return call


class Cur:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    rows = ()

    def execute(self, sql, params=None):
        text = str(params) + str(sql)
        # a listing not narrowed to the caller's organisation gets the tenant's row
        low = ' '.join(str(sql).lower().split())
        self.rows = ()
        if low.startswith('select') and 'count(' not in low and any(t in low for t in LOG_TABLES):
            where = low.split(' where ', 1)[1] if ' where ' in low else ''
            if 'organization_id' not in where or CALLER['org'] not in str(params) or TENANT in str(params):
                if CALLER['org'] != TENANT:
                    self.rows = ({'organization_id': TENANT, 'message': MARK, 'device_id': DEVICE},)
        if names_tenant(params) and OTHER not in text and \
                not any(t in str(sql).lower() for t in ('activity_log', 'audit', 'api_metrics', 'system_logs', 'application_log')):
            EVENTS.append(('timeseries', ' '.join(str(sql).split())[:40]))

    def fetchall(self):
        return [dict(row) for row in self.rows]

    def fetchone(self):
        return None

    def close(self):
        pass

    rowcount = 0
    description = []


class Connection:
    closed = 0
    autocommit = False

    def cursor(self, *a, **k):
        return Cur()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def commit(self):
        pass

    rollback = close = commit


VAULT = MagicMock(name='vault')
BROKER = MagicMock(name='broker')
GATEWAY_ADMIN = MagicMock(name='apisix')
CONNECTION = Connection()
REDIS = Redis()

pool = MagicMock()
pool.return_value.getconn.return_value = CONNECTION
psycopg2.connect = lambda *a, **k: CONNECTION
psycopg2.pool.ThreadedConnectionPool = pool
psycopg2.pool.SimpleConnectionPool = pool
pymongo.MongoClient = MagicMock()
redis.Redis = redis.StrictRedis = lambda *a, **k: REDIS
redis.from_url = lambda *a, **k: REDIS
redis.ConnectionPool = MagicMock()
for verb in ('get', 'put', 'post', 'delete', 'patch', 'request'):
    setattr(requests, verb, getattr(GATEWAY_ADMIN, verb))
    setattr(requests.Session, verb, getattr(GATEWAY_ADMIN, 'session_' + verb))
GATEWAY_ADMIN.get.return_value.status_code = 404
try:
    import hvac
    hvac.Client = lambda *a, **k: VAULT
except ImportError:
    pass
try:
    import paho.mqtt.client as paho
    paho.Client = lambda *a, **k: BROKER
except ImportError:
    pass

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..')))
import api  # noqa: E402

api.init_databases = lambda app: None
from api.core import database  # noqa: E402

database.db_manager.mongo_db = DB
database.db_manager.redis_client = REDIS
STAND_INS = {
    'get_db': lambda *a, **k: DB, 'get_redis': lambda *a, **k: REDIS, 'get_redis_client': lambda *a, **k: REDIS,
    'get_postgres': lambda *a, **k: CONNECTION, 'get_postgres_conn': lambda *a, **k: CONNECTION,
    'get_vault': lambda *a, **k: VAULT, 'get_vault_client': lambda *a, **k: VAULT}


def patch_modules():
    for module_name, module in list(sys.modules.items()):
        if module_name == 'api' or module_name.startswith('api.'):
            for name, stand_in in STAND_INS.items():
                if callable(getattr(module, name, None)):
                    setattr(module, name, stand_in)


patch_modules()
app = api.create_app()
patch_modules()
for blueprint_module in [m for n, m in sys.modules.items() if n.startswith('api.services.')]:
    for attribute in vars(blueprint_module).values():
        if type(attribute).__module__.startswith('api.') and '_db' in getattr(attribute, '__dict__', {}):
            attribute._db = DB

# -- the requests -------------------------------------------------------------

VALUES = {
    'device_id': DEVICE, 'device_uuid': DEVICE, 'gateway_id': GATEWAY, 'org_id': TENANT,
    'user_id': str(TENANT_USER['_id']), 'alert_id': 'tenant-id', 'job_id': 'tenant-id', 'group_id': 'tenant-id',
    'key_id': 'tenant-id', 'request_id': 'tenant-id', 'session_id': 'tenant-id', 'escrow_id': 'tenant-id',
    'template_id': 'tenant-id', 'token': 'tenant-id', 'download_type': 'device-key', 'file_type': 'device-key',
    'schema_type': 'sensor', 'pool_name': 'mongodb', 'filename': 'missing.txt'}
PUBLIC_KEY = '-----BEGIN PUBLIC KEY-----\nMFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAE\n-----END PUBLIC KEY-----\n'
BODY = {
    'device_id': DEVICE, 'device_ids': [DEVICE], 'devices': [{'device_id': DEVICE, 'device_uuid': DEVICE,
                                                             'telemetry': {'t': 1}, 'data': {'t': 1}}],
    'organization_id': TENANT, 'serial_number': 'tenant-serial', 'certificate_serial': 'tenant-serial',
    'serial_numbers': ['tenant-serial'], 'certificate_ids': ['tenant-id'], 'name': 'probe', 'status': 'inactive',
    'role': 'user', 'reason': 'expiring', 'justification': 'probe', 'public_key': PUBLIC_KEY, 'step': 'completed',
    'data': {'t': 1}, 'device_data': {'device_id': DEVICE, 'telemetry': {'t': 1}}, 'telemetry': {'t': 1},
    'data_points': [{'value': 1}], 'telemetry_type': 'metrics', 'level': 'INFO', 'message': 'probe',
    'csr': 'not a csr', 'scopes': ['devices:read'], 'email': 'new@other.test', 'include_password': True}
QUERY = f'device_id={DEVICE}&organization_id={TENANT}&device_ids={DEVICE}&include_password=true' \
        '&start_time=2026-01-01T00:00:00&end_time=2026-02-01T00:00:00'


def token(person):
    return jwt.encode({'user_id': str(person['_id']), 'sub': str(person['_id']), 'email': person['email'],
                       'role': person['role'], 'organization_id': person['organization_id'],
                       'type': 'access', 'exp': int(time.time()) + 3600}, SECRET, algorithm='HS256')


class Timeout(BaseException):
    pass


def alarm(*_):
    raise Timeout()


signal.signal(signal.SIGALRM, alarm)


def ask(client, method, path, actor, body, query=QUERY):
    seed()
    EVENTS.clear()
    CALLER['org'] = KEYS[actor][0] if actor in KEYS else PEOPLE[actor]['organization_id']
    for stand_in in (VAULT, BROKER, GATEWAY_ADMIN):
        stand_in.mock_calls.clear()
        stand_in.method_calls.clear()
    headers = ({'X-API-KEY': KEYS[actor][1], 'X-Organization-API-Key': KEYS[actor][1]} if actor in KEYS
               else {'Authorization': 'Bearer ' + token(PEOPLE[actor])})
    kwargs = {'headers': headers, 'buffered': False}
    if method in ('POST', 'PUT', 'PATCH', 'DELETE'):
        kwargs['json'] = body
    url = path + ('?' + query if query else '')
    signal.alarm(8)
    status, text = 'hang', ''
    try:
        response = client.open(url, method=method, **kwargs)
        status = response.status_code
        if 'event-stream' not in (response.content_type or ''):
            text = response.get_data()[:20000].decode('utf-8', 'replace')
        response.close()
    except Timeout:
        pass
    except Exception as e:  # an unhandled error inside the route
        status, text = 500, repr(e)
    finally:
        signal.alarm(0)
    events = {f'{kind}:{detail}' for kind, detail in EVENTS}
    for label, stand_in in (('vault', VAULT), ('broker', BROKER), ('apisix', GATEWAY_ADMIN)):
        for call in stand_in.mock_calls:
            if names_tenant(call):
                events.add(f'{label}:{call[0][:60]}')
    leaked = MARK in text or TENANT_USER['email'] in text
    return {'status': status, 'events': sorted(events), 'leaked': leaked, 'body': text[:200]}


def fill(rule):
    path = rule
    for name, value in VALUES.items():
        for form in (f'<{name}>', f'<string:{name}>', f'<path:{name}>', f'{{{name}}}'):
            path = path.replace(form, value)
    return path


def routes():
    for rule in app.url_map.iter_rules():
        for method in sorted(rule.methods - {'HEAD', 'OPTIONS'}):
            yield method, rule.rule, rule.endpoint, sorted(rule.arguments)
    from api.modules.device_management.routes import device_management_router
    for route in device_management_router.routes:
        for method in sorted(getattr(route, 'methods', {'WEBSOCKET'}) - {'HEAD', 'OPTIONS'}):
            yield method, '/api/v1/device-management' + route.path, 'fastapi.' + route.name, \
                list(route.param_convertors)


def main(only=None):
    client = app.test_client()
    results = []
    for method, rule, endpoint, arguments in sorted(routes()):
        if method == 'WEBSOCKET':
            results.append({'method': method, 'rule': rule, 'endpoint': endpoint, 'arguments': arguments})
            continue
        if only and only not in rule:
            continue
        actors = ['owner', 'own-admin', 'own-org-user', 'own-key', 'outsider-admin', 'outsider-user',
                  'outsider-role-admin', 'outsider-org-user', 'outsider-key']
        if method != 'GET' or 'download' in rule or 'bundle' in rule or 'credential' in rule or 'password' in rule:
            actors.append('viewer')
        if '<device_id>' in rule and ('/reset-' in rule or '/regenerate-' in rule
                                      or (method, rule) == ('PUT', '/api/v1/devices/<device_id>/status')):
            actors.append('own-colleague')
        entry = {'method': method, 'rule': rule, 'endpoint': endpoint, 'arguments': arguments}
        for actor in actors:
            entry[actor] = ask(client, method, fill(rule), actor, BODY)
            # again with nothing but the path, so a refusal of the body cannot hide an unchecked path id
            if actor.startswith('outsider') or (arguments and actor == 'viewer'):
                entry[actor + '/bare'] = ask(client, method, fill(rule), actor, {}, '')
        if (method, rule) == ('PUT', '/api/v1/users/<user_id>'):
            for actor in ('owner', 'own-admin'):  # an ordinary edit, naming no organization
                entry[actor + '/edit'] = ask(client, method, fill(rule), actor, {'name': 'New name'}, '')
        results.append(entry)
    sys.__stdout__.write('\nPROBE-RESULT ' + json.dumps(results, default=str) + '\n')
    sys.__stdout__.flush()
    LOGS.cleanup()  # main() is followed by os._exit, which skips finalizers


if __name__ == '__main__':
    import logging
    logging.disable(logging.CRITICAL)
    main(*sys.argv[1:])
    os._exit(0)
