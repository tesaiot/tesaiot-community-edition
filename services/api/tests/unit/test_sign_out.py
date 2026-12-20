# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""A sign-out either holds or says that it did not.

The record of an ended token lives in Redis beside the cached readings. It must
outlive them when Redis is full, and a record that could not be written must not
be answered as a successful sign-out.
"""

import os
import re
import time
import types

import pytest

from loading import Api

flask = pytest.importorskip('flask')
jwt = pytest.importorskip('jwt')

SECRET = 'test-only-signing-value-of-enough-length-0000'
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', '..'))


class Redis:
    def __init__(self):
        self.kept, self.down = {}, False

    def setex(self, key, seconds, value):
        if self.down:
            raise ConnectionError('redis is not answering')
        self.kept[key] = seconds

    def delete(self, key):
        self.kept.pop(key, None)


def token(seconds):
    return jwt.encode({'exp': int(time.time()) + seconds}, SECRET, algorithm='HS256')


@pytest.fixture()
def auth(monkeypatch):
    """core/auth.py with a stand-in Redis, inside an application that knows the secret."""
    state = types.SimpleNamespace(redis=Redis())
    api = Api('ce_api_sign_out')
    api.stand_in('core.database', get_db=lambda: None, get_redis=lambda: state.redis)
    api.load('core.rbac')
    state.module = api.load('core.auth')
    app = flask.Flask('sign-out')
    app.config['JWT_SECRET'] = SECRET
    with app.app_context():
        yield state


@pytest.mark.parametrize('zone', ['UTC', 'Asia/Bangkok', 'America/New_York'])
def test_the_record_lasts_as_long_as_the_token_in_any_time_zone(auth, monkeypatch, zone):
    monkeypatch.setenv('TZ', zone)
    time.tzset()
    try:
        value = token(20 * 3600)
        assert auth.module.blacklist_token(value) is True
        assert abs(auth.redis.kept[f'blacklist_{value}'] - 20 * 3600) <= 5
    finally:
        monkeypatch.undo()
        time.tzset()


def test_a_token_near_its_end_is_still_kept_longer_than_any_cached_reading(auth):
    value = token(30)
    assert auth.module.blacklist_token(value) is True
    assert auth.redis.kept[f'blacklist_{value}'] > 3600


def test_an_expired_token_needs_no_record(auth):
    assert auth.module.blacklist_token(token(-60)) is True
    assert auth.redis.kept == {}


@pytest.mark.parametrize('broken', ['not answering', 'absent'])
def test_a_record_that_was_not_written_is_reported(auth, broken):
    if broken == 'absent':
        auth.redis = None
    else:
        auth.redis.down = True
    assert auth.module.blacklist_token(token(3600)) is False


def test_redis_drops_what_ends_soonest():
    with open(os.path.join(ROOT, 'docker-compose.yml'), encoding='utf-8') as compose:
        assert re.search(r'- --maxmemory-policy\s+- volatile-ttl\n', compose.read())


@pytest.mark.parametrize('recorded, status', [(True, 200), (False, 503)])
def test_the_logout_route_answers_what_happened(monkeypatch, recorded, status):
    def require_auth(route):
        def signed_in():
            flask.g.current_user = {'_id': 'u1', 'email': 'member@one.test'}
            return route()
        signed_in.__name__ = route.__name__
        return signed_in

    pytest.importorskip('bcrypt')
    api = Api('ce_api_sign_out_route')
    keep = lambda f: f
    api.stand_in('core.auth', require_auth=require_auth, blacklist_token=lambda *_: recorded)
    api.stand_in('core.database', get_db=lambda: None, get_redis=lambda: Redis(), get_vault=lambda: None)
    api.stand_in('core.rbac')
    api.stand_in('core.config')
    api.stand_in('utils.validation', validate_auth_request=lambda *a, **k: keep,
                 validate_request_size=lambda **_: keep, ValidationError=ValueError, SecurityError=ValueError)
    for name in ('services.vault_service', 'services.notification_service', 'utils.data_fixes',
                 'services.logging_service'):
        api.stand_in(name)
    monkeypatch.setenv('JWT_SECRET', SECRET)
    app = flask.Flask('sign-out-route')
    app.register_blueprint(api.load('controllers.auth').auth_bp)
    answer = app.test_client().post('/logout', headers={'Authorization': 'Bearer anything'})
    assert answer.status_code == status, answer.get_json()
