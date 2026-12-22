# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""`make smoke` judges the MQTT bridge by whether a reading gets through, not by what
the bridge printed when it started."""

import importlib.util
import json
import os
from types import SimpleNamespace

SCRIPT = os.path.join(os.path.dirname(__file__), '..', '..', '..', '..', 'scripts', 'smoke-test.py')
# a healthy bridge that started again and used the token it had kept
LOG = ('Using the API token kept by the last start (no login)\n'
       'Connected to MQTT broker at tesa-emqx:8885 via MQTTs (TLS)\n')


def test_the_bridge_check_follows_a_reading_through(monkeypatch):
    monkeypatch.setenv('ADMIN_EMAIL', 'admin@example.test')
    monkeypatch.setenv('ADMIN_PASSWORD', 'example-only')
    spec = importlib.util.spec_from_file_location('smoke_under_test', SCRIPT)
    smoke = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(smoke)

    sent, stored = [], []

    def http(method, url, token=None, body=None, timeout=15):
        if method == 'POST':
            return 201, json.dumps({'mqtt_password': 'example-only'})
        if method == 'GET':
            return 200, json.dumps({'items': stored})
        return 204, ''

    def publish(host, port, client_id, username, password, topic, payload):
        sent.append(topic)
        if arrives:
            stored.append(json.loads(payload))

    monkeypatch.setattr(smoke, 'http', http)
    monkeypatch.setattr(smoke, 'mqtt_publish', publish, raising=False)
    monkeypatch.setattr(smoke.subprocess, 'run', lambda *a, **k: SimpleNamespace(stdout=LOG, stderr='', returncode=0))
    monkeypatch.setattr(smoke.time, 'sleep', lambda seconds: None)
    smoke._state['token'] = 't'

    arrives = True
    assert smoke.c_mqtt_bridge()[0] is True
    assert sent and sent[0].endswith('/telemetry')

    arrives, stored[:] = False, []
    assert smoke.c_mqtt_bridge()[0] is False
