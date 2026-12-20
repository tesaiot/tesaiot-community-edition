# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""Keys that name no device, as older installations issued them, are listed with
the organization's keys so that an administrator can revoke them.

The requests go through the real organization routes, key service and key check;
the database is stood in for.
"""

import hashlib
import types
from datetime import datetime, timedelta

import pytest

flask = pytest.importorskip('flask')
pytest.importorskip('jwt')

from loading import Api  # noqa: E402

OLD, THEIRS, UNOWNED, DEVICE = 'a' * 24, 'b' * 24, 'c' * 24, 'd' * 24
VALUE = 'an-older-key-' + 'k' * 24


def matches(document, query):
    for key, wanted in query.items():
        value = document.get(key)
        if isinstance(wanted, dict):
            if '$ne' in wanted and value == wanted['$ne']:
                return False
            if '$in' in wanted and value not in wanted['$in']:
                return False
            if '$gt' in wanted and not (value is not None and value > wanted['$gt']):
                return False
        elif str(value) != str(wanted) if key == '_id' else value != wanted:
            return False
    return True


class Collection:
    def __init__(self, *documents):
        self.documents = [dict(d) for d in documents]

    def find(self, query):
        return [dict(d) for d in self.documents if matches(d, query)]

    def find_one(self, query, *_):
        return next(iter(self.find(query)), None)

    def insert_one(self, document):
        self.documents.append(document)

    def update_one(self, query, update):
        found = [d for d in self.documents if matches(d, query)][:1]
        for document in found:
            document.update(update.get('$set', {}))
        return types.SimpleNamespace(matched_count=len(found))


class Database(dict):
    __getattr__ = dict.__getitem__


def record(_id, organization, value=VALUE, **more):
    document = {'_id': _id, 'name': f'old {_id[0]}', 'status': 'active',
                'key_hash': hashlib.sha256(value.encode()).hexdigest(),
                'expires_at': datetime.utcnow() + timedelta(days=30), **more}
    if organization:
        document['organization_id'] = organization
    return document


PEOPLE = {
    'root': ('super_admin', 'default-org'), 'admin': ('organization_admin', 'default-org'),
    'member': ('org_user', 'default-org'), 'viewer': ('user', 'default-org'),
    'other-admin': ('organization_admin', 'org-two'), 'other-dept': ('admin', 'org-two'),
}


@pytest.fixture
def world():
    db = Database(api_keys=Collection(record(OLD, 'default-org'), record(THEIRS, 'org-two', 'theirs'),
                                      record(UNOWNED, None, 'unowned'),
                                      record(DEVICE, 'default-org', 'device', key_type='device_api_key')),
                  org_api_keys=Collection())
    routes = Api('ce_api_older_keys')

    def require_auth(view):
        def signed_in(*args, **kwargs):
            role, organization = PEOPLE[flask.request.headers['X-Who']]
            flask.g.current_user = {'role': role, 'organization_id': organization, 'email': 'x@example.com'}
            return view(*args, **kwargs)
        signed_in.__name__ = view.__name__
        return signed_in

    routes.stand_in('core.database', get_db=lambda: db)
    routes.stand_in('core.auth', require_auth=require_auth)
    routes.stand_in('core.config', Config=types.SimpleNamespace(DEFAULT_ORG_ID='default-org', DEFAULT_ORG_NAME='Org'))
    routes.stand_in('services.organization_service')
    routes.load('core.rbac')
    routes.load('core.access_guard')
    service = routes.load('services.org_api_key_service')
    app = flask.Flask('older-keys')
    app.register_blueprint(routes.load('controllers.organizations_bp').organizations_bp, url_prefix='/o')
    client = app.test_client()

    check = Api('ce_api_older_keys_check')
    check.stand_in('core.database', get_db=lambda: db, get_redis=lambda: None)
    check.stand_in('services.org_api_key_service', validate_api_key=lambda key: None)
    check.load('core.rbac')
    auth = check.load('core.auth')
    auth.validate_device_api_key = lambda *_: None
    app.add_url_rule('/send', 'send', auth.require_telemetry_ingest(lambda: 'stored'), methods=['POST'])

    def listed(who):
        answer = client.get('/o/default-org/api-keys', headers={'X-Who': who})
        assert answer.status_code == 200, answer.get_data(as_text=True)
        return {k['id'] for k in answer.get_json()['api_keys']}

    def revoke(who, key_id):
        return client.delete(f'/o/default-org/api-keys/{key_id}', headers={'X-Who': who}).status_code

    def send(value):
        return client.post('/send', headers={'X-API-KEY': value}, json={'data': {}}).status_code

    return types.SimpleNamespace(client=client, listed=listed, revoke=revoke, send=send, service=service)


def test_an_administrator_sees_the_older_keys_of_the_organization(world):
    assert world.listed('admin') == {f'legacy-{OLD}'}


def test_the_listing_says_nothing_of_the_secret(world):
    answer = world.client.get('/o/default-org/api-keys', headers={'X-Who': 'admin'})
    [key] = answer.get_json()['api_keys']
    assert key['legacy'] is True and key['key_prefix'] == '-' and key['status'] == 'active'
    assert 'key' not in key and 'key_hash' not in key


@pytest.mark.parametrize('who', ['member', 'viewer'])
def test_others_neither_see_nor_revoke_them(world, who):
    assert world.listed(who) == set()
    assert world.revoke(who, f'legacy-{OLD}') == 403
    assert world.send(VALUE) == 200


def test_a_revoked_key_sends_nothing(world):
    assert world.send(VALUE) == 200
    assert world.revoke('admin', f'legacy-{OLD}') == 200
    assert world.send(VALUE) == 401


@pytest.mark.parametrize('who', ['other-admin', 'other-dept'])
def test_another_organizations_administrator_cannot_revoke_it(world, who):
    assert world.listed(who) == {f'legacy-{THEIRS}'}
    assert world.revoke(who, f'legacy-{OLD}') == 404
    assert world.revoke(who, f'legacy-{UNOWNED}') == 404
    assert world.send(VALUE) == 200


def test_a_key_with_no_organization_belongs_to_the_system_administrator(world):
    assert f'legacy-{UNOWNED}' in world.listed('root')
    assert f'legacy-{UNOWNED}' not in world.listed('admin')
    assert world.revoke('admin', f'legacy-{UNOWNED}') == 404
    assert world.revoke('root', f'legacy-{UNOWNED}') == 200
    assert world.send('unowned') == 401


def test_a_device_key_is_not_among_them(world):
    assert f'legacy-{DEVICE}' not in world.listed('root')
    assert world.revoke('root', f'legacy-{DEVICE}') == 404


def test_organization_keys_are_made_used_and_revoked_as_before(world):
    made = world.client.post('/o/default-org/api-keys', headers={'X-Who': 'admin'}, json={'name': 'new'}).get_json()
    assert world.service.validate_api_key(made['api_key'])['organization_id'] == 'default-org'
    assert made['key']['id'] in world.listed('admin')
    assert world.revoke('admin', made['key']['id']) == 200
    assert world.service.validate_api_key(made['api_key']) is None
