# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""The e-mailed code and the password steps it opens."""

import sys
import threading
import types

import pytest

pytest.importorskip('flask')
pytest.importorskip('redis')
bcrypt = pytest.importorskip('bcrypt')
jinja2 = pytest.importorskip('jinja2')

from loading import API_DIR, Api  # noqa: E402

KNOWN, UNKNOWN = 'member@one.test', 'nobody@one.test'
SENT = 'If the email belongs to an account, a verification code has been sent to it.'


class Redis:
    """Just enough of Redis, with a clock that the test moves."""

    def __init__(self):
        self.values, self.expires, self.now, self.lock = {}, {}, 0, threading.RLock()
        self.read_gate = None

    def _live(self, key):
        if key in self.expires and self.expires[key] <= self.now:
            self.values.pop(key, None)
            self.expires.pop(key)
        return self.values.get(key)

    def get(self, key):
        with self.lock:
            value = self._live(key)
        if self.read_gate and ':otp:' in key:
            self.read_gate.wait(timeout=5)  # everyone has read before anyone writes
        return value

    def set(self, key, value, ex=None, xx=False):
        with self.lock:
            if xx and self._live(key) is None:
                return None
            self.values[key] = value
            self.expires.pop(key, None)
            if ex:
                self.expires[key] = self.now + ex
            return True

    def setex(self, key, seconds, value):
        return self.set(key, value, ex=seconds)

    def getdel(self, key):
        with self.lock:
            value = self._live(key)
            self.delete(key)
            return value

    def delete(self, key):
        with self.lock:
            self.expires.pop(key, None)
            return int(self.values.pop(key, None) is not None)

    def incr(self, key):
        with self.lock:
            self.values[key] = int(self._live(key) or 0) + 1
            return self.values[key]

    def expire(self, key, seconds):
        self.expires[key] = self.now + seconds

    def ttl(self, key):
        return self.expires[key] - self.now if key in self.expires else -1

    def zcount(self, key, low, high):
        return len(self._live(key) or {})

    def zrem(self, key, member):
        (self._live(key) or {}).pop(member, None)

    def pipeline(self):
        store, done = self, []

        class Pipeline:
            def zremrangebyscore(self, *_):
                done.append(0)

            def zcard(self, key):
                done.append(len(store._live(key) or {}))

            def zadd(self, key, members):
                store.values.setdefault(key, {}).update({f'{len(store.values.get(key, {}))}': 1 for _ in members})
                done.append(1)

            def expire(self, key, seconds):
                store.expire(key, seconds)
                done.append(True)

            def execute(self):
                return done

        return Pipeline()


class Users:
    def __init__(self):
        self.row = {'_id': 'a' * 24, 'email': KNOWN, 'username': 'member', 'role': 'org_user',
                    'password_hash': bcrypt.hashpw(b'old-password', bcrypt.gensalt(4)).decode()}

    def find_one(self, query, *_):
        return dict(self.row) if all(self.row.get(k) == v for k, v in query.items()) else None

    def update_one(self, query, update):
        self.row.update(update['$set'])


@pytest.fixture(scope='module')
def modules():
    api = Api('ce_api_codes')
    security = types.SimpleNamespace(bcrypt_log_rounds=4)
    api.stand_in('core.database', get_db=lambda: None, get_redis=lambda: None, get_vault=lambda: None)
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
        api.load('services.user_service')
        codes = api.load('services.otp_service')
        api.stand_in('services.email_service')
        api.stand_in('core.auth', generate_token=lambda *a, **k: 'signed')
        otp = api.load('controllers.otp_auth')
    return types.SimpleNamespace(codes=codes, otp=otp)


@pytest.fixture
def web(modules, monkeypatch):
    flask = pytest.importorskip('flask')
    otp, redis, users, mail = modules.otp, Redis(), Users(), []
    service = modules.codes.OTPService(redis_client=redis)
    service.cooldown_seconds = 0
    service.rate_limit_per_user_hour = service.rate_limit_per_ip_minute = 1000
    monkeypatch.setattr(otp, 'otp_service', service)
    monkeypatch.setattr(otp, 'get_db', lambda: types.SimpleNamespace(users=users))
    monkeypatch.setattr(otp, 'get_redis', lambda: redis, raising=False)
    monkeypatch.setattr(otp, '_in_background', lambda work: work(), raising=False)
    monkeypatch.setattr(otp, 'email_service', types.SimpleNamespace(
        config={'enabled': True}, send_email_sync=lambda **kw: mail.append(kw) or {'success': True}))
    app = flask.Flask('codes')
    app.register_blueprint(otp.otp_auth_bp)
    client = app.test_client()
    # the gateway is named here, so the answer does not rest on the networks of the machine running the test
    monkeypatch.setenv('TRUSTED_PROXY_CIDRS', '172.19.0.0/16')
    monkeypatch.setitem(otp.get_proxy_client_ip.__globals__, '_trusted_proxy_networks_cache', None)

    def post(route, headers=None, **body):
        # as behind the gateway: the peer is nginx, which names the client
        answer = client.post('/' + route, json=body, headers=headers, environ_base={'REMOTE_ADDR': '172.19.0.9'})
        return answer.status_code, answer.get_json()

    def code_for(purpose='password_reset', email=KNOWN):
        post('send-otp', email=email, purpose=purpose)
        return mail[-1]['template_data']['otp_code']

    return types.SimpleNamespace(post=post, code_for=code_for, mail=mail, users=users,
                                 redis=redis, service=service, otp=otp)


def opens(web, password):
    return bcrypt.checkpw(password.encode(), web.users.row['password_hash'].encode())


@pytest.mark.parametrize('route, body', [('send-otp', {'purpose': 'verification'}),
                                         ('send-otp', {'purpose': 'password_reset'}),
                                         ('forgot-password/send-otp', {}),
                                         ('resend-otp', {'purpose': 'verification'})])
def test_the_answer_does_not_say_who_has_an_account(web, route, body):
    known = web.post(route, email=KNOWN, **body)
    unknown = web.post(route, email=UNKNOWN, **body)
    assert known == unknown == (200, {'success': True, 'message': SENT, 'expires_in': 600})
    assert [m['to_email'] for m in web.mail] == [KNOWN]


def test_limits_apply_alike_and_unknown_addresses_leave_the_mail_budget(web):
    web.service.cooldown_seconds = 30
    for email in (KNOWN, UNKNOWN):
        assert web.post('forgot-password/send-otp', email=email)[0] == 200
        assert web.post('forgot-password/send-otp', email=email)[0] == 429
    web.service.cooldown_seconds = 0
    used = len(web.redis.values['tesa:otp:rate_limit:global'])
    web.post('forgot-password/send-otp', email=UNKNOWN)
    assert len(web.redis.values['tesa:otp:rate_limit:global']) == used


def test_a_server_without_mail_says_so_to_everyone(web):
    web.otp.email_service.config['enabled'] = False
    assert web.post('send-otp', email=KNOWN)[0] == web.post('send-otp', email=UNKNOWN)[0] == 503


def test_a_code_opens_only_what_it_was_sent_for(web):
    code = web.code_for('password_reset')
    assert web.post('verify-otp', email=KNOWN, otp=code)[0] == 400
    assert web.post('forgot-password/verify-otp', email=KNOWN, otp=code)[0] == 200


def test_a_code_without_a_recorded_purpose_activates_an_account(web):
    code = web.service.generate_otp(identifier=KNOWN).otp_code  # as the invitation does
    assert web.post('forgot-password/verify-otp', email=KNOWN, otp=code)[0] == 400
    assert web.post('verify-otp', email=KNOWN, otp=code)[0] == 200


def test_wrong_codes_that_arrive_together_are_each_counted(web):
    code = web.code_for()
    wrong = '000000' if code != '000000' else '111111'
    together = 8
    web.redis.read_gate = threading.Barrier(together)
    answers = []
    threads = [threading.Thread(target=lambda: answers.append(web.service.verify_otp(KNOWN, wrong)))
               for _ in range(together)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    web.redis.read_gate = None
    assert [a.success for a in answers] == [False] * together
    assert sum(a.message.startswith('Invalid OTP code') for a in answers) == web.service.max_attempts - 1
    assert not web.service.verify_otp(KNOWN, code).success


@pytest.mark.parametrize('verify, finish, purpose', [
    ('verify-otp', 'set-initial-password', 'verification'),
    ('forgot-password/verify-otp', 'forgot-password/reset-password', 'password_reset')])
class TestPasswordStep:
    def token(self, web, verify, purpose):
        status, body = web.post(verify, email=KNOWN, otp=web.code_for(purpose))
        assert status == 200, body
        return body['temp_token']

    def test_a_session_is_used_once(self, web, verify, finish, purpose):
        token = self.token(web, verify, purpose)
        assert web.post(finish, temp_token=token, password='next-password')[0] == 200
        status, body = web.post(finish, temp_token=token, password='third-password')
        assert status in (400, 401) and body['code'] == 'SESSION_EXPIRED'
        assert opens(web, 'next-password')

    def test_a_session_ends_after_30_minutes_and_a_new_code_starts_again(self, web, verify, finish, purpose):
        token = self.token(web, verify, purpose)
        web.redis.now += 1801
        status, body = web.post(finish, temp_token=token, password='next-password')
        assert status in (400, 401) and body == {
            'code': 'SESSION_EXPIRED', 'error': 'This step has expired. Send a new code and try again.'}
        assert opens(web, 'old-password')
        token = self.token(web, verify, purpose)
        assert web.post(finish, temp_token=token, password='next-password')[0] == 200
        assert opens(web, 'next-password')

    def test_a_password_that_is_too_short_keeps_the_session(self, web, verify, finish, purpose):
        token = self.token(web, verify, purpose)
        assert web.post(finish, temp_token=token, password='short')[0] == 400
        assert web.post(finish, temp_token=token, password='next-password')[0] == 200


def test_the_button_in_the_reset_mail_opens_the_code_page(web, monkeypatch):
    monkeypatch.setenv('TESA_ADMIN_DOMAIN', 'admin.one.test')
    web.code_for('password_reset')
    data = web.mail[-1]['template_data']
    link = 'https://admin.one.test/auth/verify?email=member%40one.test&reset=true'
    templates = jinja2.Environment(loader=jinja2.FileSystemLoader(f'{API_DIR}/templates/email'), autoescape=True)
    page = templates.get_template('password_reset.html').render(**data)
    assert f'href="{link.replace("&", "&amp;")}"' in page
    assert link in jinja2.Environment(loader=jinja2.FileSystemLoader(f'{API_DIR}/templates/email')) \
        .get_template('password_reset.txt').render(**data)


def test_the_documented_reset_routes_use_the_same_steps(modules, web, monkeypatch):
    """/api/v1/auth/forgot-password and /reset-password."""
    flask = pytest.importorskip('flask')
    api = Api('ce_api_codes')  # the same package: its otp_auth is the one under test
    sys.modules['ce_api_codes.controllers.otp_auth'] = web.otp
    keep = lambda f: f
    api.stand_in('core.auth', generate_token=lambda *a, **k: 'signed', require_auth=keep,
                 blacklist_token=lambda *_: None)
    api.stand_in('core.database', get_db=lambda: types.SimpleNamespace(users=web.users),
                 get_redis=lambda: web.redis, get_vault=lambda: None)
    api.stand_in('utils.validation', validate_auth_request=lambda *a, **k: keep, validate_request_size=lambda **_: keep,
                 validate_email=lambda e: '@' in e, validate_password=lambda p: (len(p) >= 8, 'too short'),
                 sanitize_string=lambda s, n: s[:n], check_rate_limit_status=lambda *a, **k: (True, 0),
                 get_client_ip=lambda: '127.0.0.1', ValidationError=ValueError, SecurityError=ValueError)
    for name in ('services.vault_service', 'services.notification_service', 'utils.data_fixes',
                 'services.logging_service'):
        api.stand_in(name)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv('JWT_SECRET', 'test-only-signing-value-of-enough-length-0000')
        login = api.load('controllers.auth')
    app = flask.Flask('login')
    app.register_blueprint(web.otp.otp_auth_bp, url_prefix='/otp')
    app.register_blueprint(login.auth_bp)
    client = app.test_client()

    assert client.post('/forgot-password', json={'email': KNOWN}).get_json()['message'] == SENT
    code = web.mail[-1]['template_data']['otp_code']
    token = client.post('/otp/forgot-password/verify-otp', json={'email': KNOWN, 'otp': code}).get_json()['temp_token']
    answer = client.post('/reset-password', json={'token': token, 'password': 'next-password'})
    assert answer.status_code == 200, answer.get_json()
    assert opens(web, 'next-password') and not opens(web, 'old-password')
    assert client.post('/reset-password', json={'token': token, 'password': 'third-password'}).status_code == 400


def test_an_address_typed_with_capitals_is_the_same_account(web):
    typed = ' Member@One.Test '
    assert web.post('forgot-password/send-otp', email=typed)[0] == 200
    assert [m['to_email'] for m in web.mail] == [KNOWN]
    code = web.mail[-1]['template_data']['otp_code']
    assert web.post('forgot-password/verify-otp', email=typed, otp=code)[0] == 200


def behind_nginx(client, forged=''):
    chain = f'{forged}, {client}' if forged else client
    return {'X-Real-IP': client, 'X-Forwarded-For': chain}


def test_two_people_do_not_share_the_limit(web):
    web.service.rate_limit_per_ip_minute = 1
    for person, email in (('192.168.1.10', KNOWN), ('192.168.1.11', UNKNOWN)):
        status, body = web.post('forgot-password/send-otp', headers=behind_nginx(person), email=email)
        assert status == 200, body


def test_a_forwarded_header_does_not_escape_the_limit(web):
    web.service.rate_limit_per_ip_minute = 1
    answers = [web.post('forgot-password/send-otp', headers=behind_nginx('192.168.1.10', forged),
                        email=email)[0] for forged, email in (('', KNOWN), ('10.9.9.9', UNKNOWN))]
    assert answers == [200, 429]


def test_the_code_is_not_written_to_the_log(web, caplog):
    code = web.code_for('verification')
    with caplog.at_level('DEBUG'):
        assert web.post('verify-otp', email=KNOWN, otp=code)[0] == 200
    assert 'OTP: ' not in caplog.text


@pytest.mark.parametrize('role, status', [('organization_admin', 502), ('org_user', 200)])
def test_an_administrator_hears_that_the_mail_did_not_go(web, monkeypatch, role, status):
    monkeypatch.setattr(web.otp, 'verify_token', lambda _: ({'role': role}, None), raising=False)
    monkeypatch.setattr(web.otp.email_service, 'send_email_sync', lambda **_: {'success': False, 'error': 'refused'})
    signed_in = {'Authorization': 'Bearer token'}
    assert web.post('resend-otp', headers=signed_in, email=KNOWN, purpose='verification')[0] == status
    assert web.post('resend-otp', email=KNOWN, purpose='verification')[0] == 200
