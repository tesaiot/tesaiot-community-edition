# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""An account's id is a string when an administrator made it and an ObjectId
when it was invited by e-mail. Every operation on an account has to find both."""

import sys
import types

import pytest

pytest.importorskip('flask')
bcrypt = pytest.importorskip('bcrypt')
ObjectId = pytest.importorskip('bson').ObjectId

from loading import API_DIR, Api  # noqa: E402

HEX = '65f000000000000000000001'
ADMIN = {'email': 'admin@one.test', 'role': 'organization_admin', 'organization_id': 'org-1'}


def hashed(password):
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(4)).decode()


class Users:
    def __init__(self, document):
        self.document, self.read_only = document, False

    def find_one(self, query, *_):
        ours = type(query['_id']) is type(self.document['_id']) and query['_id'] == self.document['_id']
        return dict(self.document) if ours else None

    def update_one(self, query, update):
        found = self.find_one(query) is not None and not self.read_only
        if found:
            self.document.update(update.get('$set', {}))
            for name in update.get('$unset', {}):
                self.document.pop(name, None)
        return types.SimpleNamespace(matched_count=int(found), modified_count=int(found))


@pytest.fixture(scope='module')
def service():
    api = Api('ce_api_accounts')
    state = types.SimpleNamespace(db=None)
    api.stand_in('core.database', get_db=lambda: state.db, get_redis=lambda: None, get_vault=lambda: None)
    security = types.SimpleNamespace(bcrypt_log_rounds=4)
    api.stand_in('core.config', Config=types.SimpleNamespace(
        is_development_mode=lambda: True, DEFAULT_ORG_ID='org-1',
        get_config=lambda: types.SimpleNamespace(get_security_config=lambda: security)))
    api.stand_in('services.notification_acl_service', create_notification_safe=lambda *_: None)
    api.load('core.rbac')
    api.load('utils.timefmt')
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv('JWT_SECRET', 'test-only-signing-value-of-enough-length-0000')
        package = types.ModuleType('api')
        package.__path__ = [API_DIR]
        patch.setitem(sys.modules, 'api', package)
        state.module = api.load('services.user_service')
    return state


# invited: no Vault name; made by an administrator: has one
MADE = {'invited by e-mail': {'_id': ObjectId(HEX), 'username': 'member'},
        'made by an administrator': {'_id': HEX, 'vault_user': 'member'}}


@pytest.fixture(params=list(MADE))
def account(request, service):
    service.db = types.SimpleNamespace(users=Users({
        **MADE[request.param], 'email': 'member@one.test', 'role': 'org_user',
        'organization_id': 'org-1', 'password_hash': hashed('old-password'), 'preferences': {'theme': 'dark'}}))
    return service.db.users


def opens(account, password):
    return bcrypt.checkpw(password.encode(), account.document['password_hash'].encode())


def test_a_reset_password_replaces_the_old_one(service, account):
    done, password = service.module.reset_user_password(HEX, ADMIN)
    assert done, password
    assert opens(account, password) and not opens(account, 'old-password')


def test_a_reset_that_cannot_be_recorded_is_an_error(service, account):
    account.read_only = True
    done, answer = service.module.reset_user_password(HEX, ADMIN)
    assert (done, answer) == (False, 'Failed to reset password')
    assert opens(account, 'old-password')


def test_deactivate_and_activate(service, account):
    assert service.module.deactivate_user(HEX, {**ADMIN, 'role': 'admin'})[0]
    assert account.document['status'] == 'inactive'
    assert service.module.activate_user(HEX, {**ADMIN, 'role': 'admin'})[0]
    assert account.document['status'] == 'active'


def test_own_profile(service, account):
    assert service.module.update_user_profile(HEX, {'name': 'New name'})
    assert account.document['name'] == 'New name'


def test_own_password(service, account):
    assert service.module.change_user_password(HEX, 'old-password', 'next-password')
    assert opens(account, 'next-password')


def test_own_preferences(service, account):
    assert service.module.get_user_preferences(HEX) == {'theme': 'dark'}
    assert service.module.update_user_preferences(HEX, {'language': 'th'})
    assert account.document['preferences.language'] == 'th'


def test_a_sign_in_password_is_kept_as_a_hash(service, account):
    del account.document['password_hash']
    assert service.module.migrate_user_to_hybrid_auth(HEX, 'old-password')
    assert opens(account, 'old-password')


def test_an_edit(service, account):
    assert service.module.update_user(HEX, {'name': 'Edited'}, ADMIN)
    assert account.document['name'] == 'Edited'
