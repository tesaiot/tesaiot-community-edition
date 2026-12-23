# SPDX-License-Identifier: Apache-2.0
"""The MQTT bridge logs in to the API once, not at every start.

The API counts every login attempt of an address, successful or not, and allows five
in 15 minutes. A bridge that logged in at each start was locked out for about twelve
minutes at the sixth restart in a row, and sent nothing meanwhile. The token the API
gave is kept in a small file of the bridge's own volume and used again while it is
valid; the API still checks it on every request, and a token it refuses is dropped
and the bridge logs in again.
"""
import base64
import importlib.util
import json
import os
import stat
import sys
import time
import types
from pathlib import Path

import pytest

BRIDGE = Path(__file__).resolve().parents[3] / 'mqtt-bridge' / 'mqtt_telemetry_bridge.py'


def jwt(exp):
    def part(obj):
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip('=')
    return f"{part({'alg': 'HS256'})}.{part({'exp': exp, 'sub': 'x'})}.signature"


class Answer:
    def __init__(self, status_code=200, body=None, headers=None):
        self.status_code, self.body, self.headers, self.text = status_code, body, headers or {}, ''

    def json(self):
        return self.body


@pytest.fixture
def make(monkeypatch, tmp_path):
    """make() starts a bridge the way a restart does; `logins` counts the login requests."""
    requests = types.ModuleType('requests')
    requests.exceptions = types.SimpleNamespace(Timeout=TimeoutError, ConnectionError=ConnectionError)
    paho = types.ModuleType('paho')
    paho.mqtt = types.ModuleType('paho.mqtt')
    paho.mqtt.client = types.ModuleType('paho.mqtt.client')
    for name, module in (('requests', requests), ('paho', paho),
                         ('paho.mqtt', paho.mqtt), ('paho.mqtt.client', paho.mqtt.client)):
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setenv('BRIDGE_API_USER', 'bridge@localhost')
    monkeypatch.setenv('BRIDGE_API_PASSWORD', 'not-a-real-password')
    state = tmp_path / 'state'
    state.mkdir()
    monkeypatch.setenv('API_TOKEN_FILE', str(state / 'api-token'))
    spec = importlib.util.spec_from_file_location('bridge_login_under_test', BRIDGE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.signal, 'signal', lambda *a: None)

    box = types.SimpleNamespace(logins=0, token_exp=time.time() + 24 * 3600, refuse=set(), module=module,
                                file=state / 'api-token', state=state)

    def post(url, json=None, timeout=None):
        box.logins += 1
        return Answer(200, {'token': jwt(box.token_exp) + str(box.logins)})

    def request(method, url, json=None, headers=None, timeout=None):
        token = headers['Authorization'].split(' ', 1)[1]
        return Answer(401 if token in box.refuse else 200, {})

    requests.post, requests.request = post, request

    def start():
        return module.MQTTTelemetryBridge()
    box.start = start
    return box


def test_seven_restarts_in_a_row_make_one_login(make):
    for _ in range(7):
        bridge = make.start()
        assert bridge.ensure_authenticated()
    assert make.logins == 1


def test_the_token_file_is_private(make):
    make.start().ensure_authenticated()
    assert stat.S_IMODE(os.stat(make.file).st_mode) == 0o600


def test_an_expired_token_is_not_used_again(make):
    make.token_exp = time.time() - 10
    make.start().ensure_authenticated()
    make.token_exp = time.time() + 24 * 3600
    bridge = make.start()
    assert bridge.ensure_authenticated()
    assert make.logins == 2


def test_a_token_close_to_its_end_is_not_used_again(make):
    make.token_exp = time.time() + 60  # inside the refresh margin
    make.start().ensure_authenticated()
    make.token_exp = time.time() + 24 * 3600
    make.start().ensure_authenticated()
    assert make.logins == 2


def test_a_token_of_another_account_or_password_is_not_used(make, monkeypatch):
    make.start().ensure_authenticated()
    monkeypatch.setenv('BRIDGE_API_PASSWORD', 'another-password')
    make.start().ensure_authenticated()
    assert make.logins == 2
    monkeypatch.setenv('BRIDGE_API_USER', 'someone@localhost')
    make.start().ensure_authenticated()
    assert make.logins == 3


def test_a_token_the_api_refuses_is_dropped_and_the_bridge_logs_in_again(make):
    first = make.start()
    first.ensure_authenticated()
    make.refuse.add(first.api_token)
    again = make.start()
    assert again.api_token == first.api_token  # reused at start
    response = again.api_request('GET', 'http://api/x', None)
    assert response.status_code == 200  # 401 -> new login -> retried
    assert make.logins == 2
    assert again.api_token != first.api_token
    assert make.start().api_token == again.api_token  # and the new one is kept


@pytest.mark.parametrize('content', ['', 'not json', '{"token": 5}', '[]', '{"token": "a.b.c"}'])
def test_a_damaged_token_file_is_ignored(make, content):
    make.file.write_text(content)
    bridge = make.start()
    assert bridge.api_token is None
    assert bridge.ensure_authenticated()
    assert make.logins == 1


def test_a_directory_that_cannot_be_written_does_not_stop_the_bridge(make, monkeypatch):
    monkeypatch.setenv('API_TOKEN_FILE', str(make.state / 'missing' / 'api-token'))
    bridge = make.start()
    assert bridge.ensure_authenticated()
    assert make.logins == 1


def test_without_a_token_file_setting_nothing_is_kept(make, monkeypatch):
    monkeypatch.setenv('API_TOKEN_FILE', '')
    make.start().ensure_authenticated()
    make.start().ensure_authenticated()
    assert make.logins == 2
    assert not make.file.exists()


def test_the_file_holds_no_plain_hash_of_the_password_and_a_new_salt_each_time(make):
    import hashlib
    password = 'not-a-real-password'
    make.start().ensure_authenticated()
    first = make.file.read_text()
    kept = json.loads(first)
    assert set(kept) == {'owner', 'salt', 'check', 'bind', 'token'}
    assert password not in first
    for plain in (password, f'api-token:{password}', f'{password}\n'):
        for digest in (hashlib.sha256, hashlib.sha1, hashlib.md5, hashlib.sha512):
            blob = digest(plain.encode())
            assert blob.hexdigest() not in first
            assert base64.b64encode(blob.digest()).decode() not in first
    assert len(base64.b64decode(kept['salt'])) == 32
    make.file.unlink()
    make.start().ensure_authenticated()
    assert json.loads(make.file.read_text())['salt'] != kept['salt']
    assert json.loads(make.file.read_text())['check'] != kept['check']


def test_a_file_with_a_wrong_check_or_a_short_salt_is_not_used(make):
    make.start().ensure_authenticated()
    kept = json.loads(make.file.read_text())
    for change in ({'check': base64.b64encode(b'x' * 32).decode()}, {'salt': base64.b64encode(b'x' * 8).decode()},
                   {'salt': 'not base64 !!'}):
        make.file.write_text(json.dumps({**kept, **change}))
        assert make.start().api_token is None


def test_the_token_never_reaches_the_log(make, caplog):
    import logging
    caplog.set_level(logging.DEBUG)
    first = make.start()
    first.ensure_authenticated()
    again = make.start()
    again.api_request('GET', 'http://api/x', None)
    assert first.api_token not in caplog.text
    assert 'not-a-real-password' not in caplog.text


def test_the_real_start_uses_the_kept_token(make, monkeypatch):
    """start_bridge is what runs at every start: seven starts, one login (the red team's case)."""
    class Started(Exception):
        pass

    def stop(*a, **k):
        raise Started

    for _ in range(7):
        bridge = make.start()
        monkeypatch.setattr(bridge, 'connect_mqtt', lambda: True)
        monkeypatch.setattr(make.module.threading, 'Thread', stop)
        with pytest.raises(Started):
            bridge.start_bridge()
    assert make.logins == 1


def test_a_token_put_into_the_file_by_hand_is_not_used(make):
    make.start().ensure_authenticated()
    kept = json.loads(make.file.read_text())
    kept['token'] = jwt(time.time() + 24 * 3600) + 'forged'
    make.file.write_text(json.dumps(kept))
    bridge = make.start()
    assert bridge.api_token is None


@pytest.mark.parametrize('content', ['[' * 5000 + ']' * 5000, '{"a":' * 3000, 'x' * 100000,
                                     json.dumps({'owner': 'x', 'token': 'a.b.c', 'salt': 5}),
                                     '\ud800'.encode('utf-8', 'surrogatepass').decode('latin-1')])
def test_nothing_in_the_file_can_stop_the_bridge(make, content):
    make.file.write_bytes(content.encode('utf-8', 'surrogatepass') if isinstance(content, str) else content)
    bridge = make.start()
    assert bridge.api_token is None
    assert bridge.ensure_authenticated()
    assert make.logins == 1


def test_a_far_future_expiry_does_not_stop_the_bridge(make):
    make.start().ensure_authenticated()
    kept = json.loads(make.file.read_text())
    make.file.write_text(json.dumps({**kept, 'token': 'a.' + base64.urlsafe_b64encode(b'{"exp": 1e999}').decode() + '.c'}))
    assert make.start().api_token is None


def test_the_temporary_file_is_not_a_name_somebody_can_plant(make):
    tenant = make.state / 'tenant'
    tenant.write_text('keep me')
    for name in (f'api-token.{os.getpid()}.tmp', f'api-token.{os.getpid() + 1}.tmp'):
        os.symlink(tenant, make.state / name)
    make.start().ensure_authenticated()
    assert tenant.read_text() == 'keep me'
    assert make.file.exists()
    assert sorted(path.name for path in make.state.iterdir() if path.name.startswith('.api-token-')) == []


def test_a_failure_to_keep_the_token_does_not_cost_extra_logins(make, monkeypatch, caplog):
    bridge = make.start()
    monkeypatch.setattr(bridge, 'password_keys', lambda salt: (_ for _ in ()).throw(ValueError('boom')))
    assert bridge.ensure_authenticated()
    assert make.logins == 1  # not three: the failure is not a failed login
    assert not make.file.exists()
    assert 'cannot be kept' in caplog.text


def test_a_token_forged_by_someone_who_reads_the_file_is_not_used(make):
    """Whoever can write the volume sees salt, check and bind; without the password none of them lets a token be bound."""
    import hashlib
    import hmac as hmac_module
    make.start().ensure_authenticated()
    kept = json.loads(make.file.read_text())
    salt, check = base64.b64decode(kept['salt']), base64.b64decode(kept['check'])
    forged = jwt(time.time() + 24 * 3600) + 'forged'
    keys = [check, salt, hashlib.sha256(check).digest(), hashlib.sha256(salt + check).digest(), b'', kept['check'].encode()]
    for key in keys:
        bind = hmac_module.new(key, forged.encode(), hashlib.sha256).digest()
        make.file.write_text(json.dumps({**kept, 'token': forged, 'bind': base64.b64encode(bind).decode()}))
        assert make.start().api_token is None


def test_a_fifo_in_place_of_the_file_does_not_hang_the_start(make):
    import threading
    os.mkfifo(make.file)
    started = []
    worker = threading.Thread(target=lambda: started.append(make.start()), daemon=True)
    worker.start()
    worker.join(10)
    assert started, 'the start hangs on a FIFO'
    assert started[0].api_token is None


def test_a_link_in_place_of_the_file_is_not_followed(make):
    make.start().ensure_authenticated()
    real = make.state / 'real'
    make.file.rename(real)
    os.symlink(real, make.file)
    assert make.start().api_token is None


def test_a_temporary_file_left_by_a_killed_start_is_removed(make):
    left = make.state / '.api-token-abc123'
    left.write_text('{"token": "x"}')
    other = make.state / 'unrelated'
    other.write_text('keep')
    make.start()
    assert not left.exists()
    assert other.read_text() == 'keep'


def test_a_file_of_an_older_build_costs_one_login_and_no_warning(make, caplog):
    owner = make.start().token_owner()
    make.file.write_text(json.dumps({'owner': owner, 'token': 'a.b.c', 'salt': 'AA==', 'check': 'AA=='}))
    bridge = make.start()
    assert bridge.api_token is None
    assert 'is not used' not in caplog.text
    assert bridge.ensure_authenticated()
    assert make.logins == 1
