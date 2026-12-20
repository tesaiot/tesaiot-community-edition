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
        self.document, self.read_only, self.deleted = document, False, False

    def find_one(self, query, *_):
        ours = all(type(self.document.get(k)) is type(v) and self.document.get(k) == v for k, v in query.items())
        return dict(self.document) if ours else None

    def delete_one(self, query):
        found = self.find_one(query) is not None
        self.deleted = found
        return types.SimpleNamespace(deleted_count=int(found))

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
        api.stand_in('services.otp_service')
        api.stand_in('services.email_service')
        api.stand_in('core.auth', generate_token=lambda *a, **k: 'signed')
        api.stand_in('core.database', get_db=lambda: None, get_redis=lambda: None, get_vault=lambda: None)
        state.otp = api.load('controllers.otp_auth')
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


def test_the_account_is_found(service, account):
    assert service.module.get_user_by_id(HEX, ADMIN)['email'] == 'member@one.test'


def test_nobody_deletes_their_own_account(service, account):
    myself = {**ADMIN, '_id': HEX}  # as require_auth gives it: a string
    assert service.module.delete_user(HEX, myself) == (False, 'Cannot delete your own account')
    assert not account.deleted
    assert service.module.delete_user(HEX, {**myself, '_id': '65f000000000000000000002'})[0]


def test_choosing_a_first_password_after_the_code_by_e_mail(service, account):
    route, purpose = 'set-initial-password', 'password_setup'
    flask = pytest.importorskip('flask')
    service.otp.verify_token = lambda _: ({'purpose': purpose, 'user_id': HEX, 'email': 'member@one.test'}, None)
    service.otp.get_db = lambda: service.db
    app = flask.Flask('accounts')
    app.register_blueprint(service.otp.otp_auth_bp)
    answer = app.test_client().post('/' + route, json={'temp_token': 't', 'password': 'chosen-password'})
    assert answer.status_code == 200, answer.get_json()
    assert opens(account, 'chosen-password') and not opens(account, 'old-password')


def test_asking_for_a_code_to_reset_a_forgotten_password(service, account):
    flask = pytest.importorskip('flask')
    service.otp.get_db = lambda: service.db
    made = types.SimpleNamespace(success=True, message='made', otp_code='000000')
    service.otp.otp_service = types.SimpleNamespace(generate_otp=lambda **_: made)
    service.otp.email_service = types.SimpleNamespace(send_email_sync=lambda **_: {'success': True})
    app = flask.Flask('accounts')
    app.register_blueprint(service.otp.otp_auth_bp)
    answer = app.test_client().post('/forgot-password/send-otp', json={'email': 'member@one.test'})
    assert answer.status_code == 200, answer.get_json()


class Sessions(dict):
    def set(self, key, value, ex=None):
        self[key] = value

    def delete(self, key):
        self.pop(key, None)


def test_a_forgotten_password_is_replaced_once(service, account, monkeypatch):
    flask = pytest.importorskip('flask')
    monkeypatch.setenv('JWT_SECRET', 'test-only-signing-value-of-enough-length-0000')
    sessions = Sessions()
    api = Api('ce_api_accounts_tokens')
    api.stand_in('core.database', get_db=lambda: service.db, get_redis=lambda: sessions, get_vault=lambda: None)
    tokens = api.load('core.auth')
    monkeypatch.setattr(service.otp, 'generate_token', tokens.generate_token)
    monkeypatch.setattr(service.otp, 'verify_token', tokens.verify_token)
    monkeypatch.setattr(service.otp, 'get_db', lambda: service.db)
    monkeypatch.setattr(service.otp, 'get_redis', lambda: sessions)
    accepted = types.SimpleNamespace(success=True, message='ok')
    monkeypatch.setattr(service.otp, 'otp_service', types.SimpleNamespace(verify_otp=lambda **_: accepted))
    app = flask.Flask('accounts')
    app.register_blueprint(service.otp.otp_auth_bp)
    client = app.test_client()

    answer = client.post('/forgot-password/verify-otp', json={'email': 'member@one.test', 'otp': '000000'})
    step = {'temp_token': answer.get_json()['temp_token'], 'password': 'next-password'}
    answer = client.post('/forgot-password/reset-password', json=step)
    assert answer.status_code == 200, answer.get_json()
    assert opens(account, 'next-password') and not opens(account, 'old-password')

    again = client.post('/forgot-password/reset-password', json={**step, 'password': 'third-password'})
    assert again.status_code == 400
    assert opens(account, 'next-password')
