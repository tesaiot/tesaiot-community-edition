# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""Send to every route that takes a device's data, with the device switched off and on.

Run as a program (test_route_device_status.py runs it in its own process, for
the reason route_probe.py gives). It uses the real application and the
in-memory stand-in of route_probe.py. Prints one JSON document.
"""

import hashlib
import hmac
import json
import os
import sys
import time
from datetime import datetime, timedelta

MARKER = 'probe-gateway-marker-' + 'm' * 32
os.environ['MTLS_GATEWAY_SECRET'] = MARKER

import route_probe as probe  # noqa: E402  (builds the application)

from api.services.api_key_security_service import APIKeySecurityService  # noqa: E402

DEVICE, GATEWAY, CHILD, ORG = probe.DEVICE, probe.GATEWAY, probe.CHILD, probe.VICTIM
DAK = 'tesa_dak_victim_' + 'c' * 32        # the key the console hands out
GATEWAY_KEY = 'tesa_dak_victim_' + 'g' * 32
NEWER = 'tesaiot_dev_' + 'd' * 48          # the other kind of device key
STANDARD = 'victim-standard-key-' + 'e' * 32  # a key of the organization that names no device
RELAY = {'_id': probe.oid(50), 'email': 'bridge@victim.test', 'role': 'service', 'organization_id': ORG}
FASTAPI = '/api/v1/device-management'


def later():
    return datetime.utcnow() + timedelta(days=1)


def arrange(off):
    """Fresh data; the devices named in ``off`` are switched off."""
    probe.seed()
    db = probe.DB
    db['users'].docs.append(dict(RELAY, is_active=True, status='active'))
    db['device_auth'].docs.clear()
    db['api_keys'].docs.clear()
    for device in db['devices'].docs:
        name = device['device_id']
        device['status'] = 'inactive' if name in off else 'active'
        device['auth_type'] = 'server_tls'
        key = GATEWAY_KEY if name == GATEWAY else DAK if name == DEVICE else None
        if key:
            hashed = APIKeySecurityService.hash_api_key(key)
            prefix = APIKeySecurityService.extract_prefix(key)
            device.update(api_key_hash=hashed, api_key_prefix=prefix)
            db['device_auth'].docs.append({'device_id': name, 'api_key_hash': hashed, 'api_key_prefix': prefix,
                                           'is_active': True})
    db['api_keys'].docs.append({
        '_id': probe.oid(60), 'key_hash': hashlib.sha256(NEWER.encode()).hexdigest(), 'status': 'active',
        'key_type': 'device_api_key', 'device_id': DEVICE, 'organization_id': ORG, 'expires_at': later(),
        'permissions': ['device:telemetry:publish', 'device:status:update']})
    db['api_keys'].docs.append({
        '_id': probe.oid(61), 'key_hash': hashlib.sha256(STANDARD.encode()).hexdigest(), 'status': 'active',
        'organization_id': ORG, 'expires_at': later(), 'permissions': []})


def certificate():
    return {'X-MTLS-Gateway': MARKER, 'X-Client-Verify': 'SUCCESS', 'X-Client-S-DN': f'CN={DEVICE}',
            'X-Client-Serial': 'victim-serial', 'X-Device-ID': DEVICE}


def account(person=None):
    return {'Authorization': 'Bearer ' + probe.token(person or probe.PEOPLE['owner'])}


def signed(name, body):
    stamp, nonce = str(int(time.time() * 1000)), f'nonce-{time.time_ns()}'
    signature = hmac.new(DAK.encode(), f'{name}{stamp}{nonce}{body}'.encode(), hashlib.sha256).hexdigest()
    return {'X-Device-API-Key': DAK, 'X-Device-ID': name, 'X-Device-UUID': name, 'X-Device-Signature': signature,
            'X-Timestamp': stamp, 'X-Nonce': nonce}


READING = {'temperature': 20}
ONE = {'device_id': DEVICE, 'data': READING}
POINTS = {'telemetry_type': 'metrics', 'data_points': [{'value': 1}]}
BY_DEVICE = {'console key': lambda: {'X-API-KEY': DAK}, 'certificate': certificate}
ON_BEHALF = {'account': account, 'relay': lambda: account(RELAY)}

# (route as the application names it, address, body, {who: headers}, whose status decides)
SENDS = [
    ('/api/v1/telemetry', None, ONE,
     {**BY_DEVICE, 'newer key': lambda: {'X-API-KEY': NEWER}, 'organization standard key': lambda: {'X-API-KEY': STANDARD},
      **ON_BEHALF}, DEVICE),
    ('/api/v1/telemetry/batch', None, {'telemetry': [ONE]},
     {'console key': BY_DEVICE['console key'], 'newer key': lambda: {'X-API-KEY': NEWER},
      'organization standard key': lambda: {'X-API-KEY': STANDARD}}, DEVICE),
    # the web server does not pass a client certificate on to this address
    ('/api/v1/devices/telemetry', None, {'data': READING},
     {'console key': BY_DEVICE['console key'], 'newer key': lambda: {'X-API-KEY': NEWER}}, DEVICE),
    ('/api/v1/telemetry/bridge', None, ONE, ON_BEHALF, DEVICE),
    ('/api/v1/telemetry/bridge/batch', None,
     {'messages': [{'key': 'k-1', 'redelivery': False, 'body': ONE}]}, {'relay': ON_BEHALF['relay']}, DEVICE),
    ('/api/v1/devices/<device_id>/telemetry/ingest', f'/api/v1/devices/{DEVICE}/telemetry/ingest', {'data': READING},
     {'account': account}, DEVICE),
    ('/api/v1/devices/<device_id>/telemetry/authenticated', f'/api/v1/devices/{DEVICE}/telemetry/authenticated',
     READING, {'signed key': 'sign'}, DEVICE),
    ('/api/v1/devices/<device_uuid>/telemetry', f'/api/v1/devices/{DEVICE}/telemetry', READING,
     {'signed key': 'sign'}, DEVICE),
    ('/api/v1/gateways/<gateway_id>/telemetry/batch', f'/api/v1/gateways/{GATEWAY}/telemetry/batch',
     {'devices': [{'device_uuid': CHILD, 'telemetry': READING}]},
     {'gateway key, child': lambda: {'X-Gateway-API-Key': GATEWAY_KEY}}, CHILD),
    ('/api/v1/gateways/<gateway_id>/telemetry/batch', f'/api/v1/gateways/{GATEWAY}/telemetry/batch',
     {'devices': [{'device_uuid': CHILD, 'telemetry': READING}]},
     {'gateway key, gateway': lambda: {'X-Gateway-API-Key': GATEWAY_KEY}}, GATEWAY),
    ('/api/v1/gateways/<gateway_id>/devices', f'/api/v1/gateways/{GATEWAY}/devices',
     {'ble_mac': 'AA:BB:CC:00:00:09', 'device_name': 'child nine'},
     {'gateway key, registering': lambda: {'X-Gateway-API-Key': GATEWAY_KEY}}, GATEWAY),
    ('/api/v1/proxy/ble/telemetry', None, {'device_data': {'device_id': DEVICE, 'telemetry': READING}},
     {'account and organization key': lambda: {**account(), 'X-Organization-API-Key': probe.KEYS['own-key'][1]}},
     DEVICE),
    ('/api/v1/device/telemetry', None, {'data': READING}, BY_DEVICE, DEVICE),
    ('/api/v1/device/telemetry/batch', None, {'telemetry': [{'data': READING}]}, BY_DEVICE, DEVICE),
    ('/api/v1/device/heartbeat', None, {'status': 'ok'}, BY_DEVICE, DEVICE),
    ('/api/v1/device/configuration', None, {'version': '1', 'status': 'applied'}, BY_DEVICE, DEVICE),
    ('/api/v1/device/command/response', None, {'command_id': 'c-1', 'status': 'completed'}, BY_DEVICE, DEVICE),
    ('/api/v1/devices/status', None, {'status': 'online'}, {'newer key': lambda: {'X-API-KEY': NEWER}}, DEVICE),
    (FASTAPI + '/telemetry/ingest/{device_id}', f'{FASTAPI}/telemetry/ingest/{DEVICE}?priority=critical', POINTS,
     {'account': account}, DEVICE),
    (FASTAPI + '/telemetry/batch/ingest', f'{FASTAPI}/telemetry/batch/ingest', [dict(POINTS, device_id=DEVICE)],
     {'account': account}, DEVICE),
]


def stored():
    """Did the call add a reading anywhere?"""
    return sorted({f'{kind}:{detail}' for kind, detail in probe.EVENTS
                   if (kind == 'write' and 'telemetry' in detail) or
                   (kind == 'timeseries' and detail.lower().startswith('insert'))
                   or (kind == 'redis' and 'telemetry' in detail)})


def send(client, address, body, headers, off):
    arrange(off)
    probe.EVENTS.clear()
    probe.CALLER['org'] = ORG
    text = json.dumps(body)
    headers = signed(DEVICE, text) if headers == 'sign' else headers()
    response = client.post(address, data=text, content_type='application/json', headers=headers)
    answer = response.get_data(as_text=True)
    response.close()
    return {'status': response.status_code, 'stored': stored(), 'body': answer[:400]}


def main():
    client = probe.app.test_client()
    calls = []
    for rule, address, body, senders, whose in SENDS:
        for who, headers in senders.items():
            calls.append({'rule': rule, 'who': who,
                          'off': send(client, address or rule, body, headers, (whose,)),
                          'on': send(client, address or rule, body, headers, ())})
    writes = sorted({f'{method} {rule}' for method, rule, _endpoint, _arguments in probe.routes()
                     if method in ('POST', 'PUT', 'PATCH')})
    sys.__stdout__.write('\nPROBE-RESULT ' + json.dumps({'calls': calls, 'writes': writes}, default=str) + '\n')
    sys.__stdout__.flush()
    probe.LOGS.cleanup()


if __name__ == '__main__':
    import logging
    logging.disable(logging.CRITICAL)
    main()
    os._exit(0)
