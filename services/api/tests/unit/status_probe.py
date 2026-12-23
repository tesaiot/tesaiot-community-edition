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
# without it the platform's own services' routes are left out of the application
os.environ['INTERNAL_SERVICE_SECRET'] = 'probe-internal-' + 'i' * 32

import route_probe as probe  # noqa: E402  (builds the application)

from api.services.api_key_security_service import APIKeySecurityService  # noqa: E402
from cryptography import x509  # noqa: E402
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402

DEVICE, GATEWAY, CHILD, ORG = probe.DEVICE, probe.GATEWAY, probe.CHILD, probe.TENANT
DAK = 'tesa_dak_tenant_' + 'c' * 32        # the key the console hands out
GATEWAY_KEY = 'tesa_dak_tenant_' + 'g' * 32
NEWER = 'tesaiot_dev_' + 'd' * 48          # the other kind of device key
STANDARD = 'tenant-standard-key-' + 'e' * 32  # a key of the organization that names no device
RELAY = {'_id': probe.oid(50), 'email': 'bridge@tenant.test', 'role': 'service', 'organization_id': ORG}
FASTAPI = '/api/v1/device-management'


def signing_request(name):
    builder = x509.CertificateSigningRequestBuilder().subject_name(
        x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)]))
    signed_request = builder.sign(ec.generate_private_key(ec.SECP256R1()), hashes.SHA256())
    return signed_request.public_bytes(serialization.Encoding.PEM).decode()


def later():
    return datetime.utcnow() + timedelta(days=1)


CHILD_MAC = 'AA:BB:CC:00:00:01'
# the id of the device's secure element, which it may use in its MQTT topic in place of its own
CHIP = 'tenant-chip-abc'
BY_CHIP = {'device_id': CHIP.replace('abc', 'ABC'), 'data': {'temperature': 20}}


def record_id(name):
    probe.seed()
    return str(next(d['_id'] for d in probe.DB['devices'].docs if d['device_id'] == name))


def arrange(off, gone=()):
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
        device['certificate_serial'] = f'{name}-serial'  # no two certificates share one
        if name == DEVICE:
            device['trustm_uid'] = CHIP
        if name == CHILD:
            device['ble_mac'] = CHILD_MAC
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
    # deleting a device removes its record; keys made for it may be left behind
    db['devices'].docs[:] = [d for d in db['devices'].docs if d['device_id'] not in gone]


def certificate():
    return {'X-MTLS-Gateway': MARKER, 'X-Client-Verify': 'SUCCESS', 'X-Client-S-DN': f'CN={DEVICE}',
            'X-Client-Serial': f'{DEVICE}-serial', 'X-Device-ID': DEVICE}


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
    ('/api/v1/devices/telemetry', None, {'data': READING},
     {**BY_DEVICE, 'newer key': lambda: {'X-API-KEY': NEWER}}, DEVICE),
    ('/api/v1/telemetry/bridge', None, ONE, ON_BEHALF, DEVICE),
    ('/api/v1/telemetry/bridge/batch', None,
     {'messages': [{'key': 'k-1', 'redelivery': False, 'body': ONE}]}, {'relay': ON_BEHALF['relay']}, DEVICE),
    ('/api/v1/telemetry', None, BY_CHIP, {'relay, by the chip id': ON_BEHALF['relay']}, DEVICE),
    ('/api/v1/telemetry/bridge', None, BY_CHIP, {'relay, by the chip id': ON_BEHALF['relay']}, DEVICE),
    ('/api/v1/telemetry/bridge/batch', None,
     {'messages': [{'key': 'k-2', 'redelivery': False, 'body': BY_CHIP}]}, {'relay, by the chip id': ON_BEHALF['relay']}, DEVICE),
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
    # a switched-off child registered again, its address written another way
    ('/api/v1/gateways/<gateway_id>/devices', f'/api/v1/gateways/{GATEWAY}/devices',
     {'ble_mac': CHILD_MAC.lower().replace(':', '-'), 'device_name': 'child again'},
     {'gateway key, the same child again': lambda: {'X-Gateway-API-Key': GATEWAY_KEY}}, CHILD),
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
    # the bridge writes what a device says about itself on its status topic
    ('/api/v1/devices/<device_id>', f'/api/v1/devices/{DEVICE}', {'status': 'online', 'metadata': {'firmware': '2'}},
     {'relay': ON_BEHALF['relay']}, DEVICE),
    ('/api/v1/devices/<device_id>', f'/api/v1/devices/{record_id(DEVICE)}', {'metadata': {'firmware': '3'}},
     {'relay, by the record id': ON_BEHALF['relay']}, DEVICE),
    # a certificate for a device, asked for by one of the platform's own services
    ('/internal/v1/certificates/sign', None, {'device_id': DEVICE, 'csr': signing_request(DEVICE)},
     {'internal service': lambda: {'X-Internal-Service': 'mqtt-bridge',
                                   'X-Service-Secret': os.environ['INTERNAL_SERVICE_SECRET']}}, DEVICE),
]
# every other address above takes a POST
METHODS = {'/api/v1/devices/<device_id>': 'PUT'}


def stored(method):
    """Did the call add a reading anywhere, or (for a PUT) change the device?"""
    return sorted({f'{kind}:{detail}' for kind, detail in probe.EVENTS
                   if (kind == 'write' and ('telemetry' in detail or (method == 'PUT' and detail.startswith('devices.')))) or
                   (kind == 'timeseries' and detail.lower().startswith('insert'))
                   or (kind == 'redis' and 'telemetry' in detail)})


def send(client, method, address, body, headers, off, gone=()):
    arrange(off, gone)
    probe.EVENTS.clear()
    probe.CALLER['org'] = ORG
    text = json.dumps(body)
    headers = signed(DEVICE, text) if headers == 'sign' else headers()
    response = client.open(address, method=method, data=text, content_type='application/json', headers=headers)
    answer = response.get_data(as_text=True)
    response.close()
    return {'status': response.status_code, 'stored': stored(method), 'body': answer[:400]}


def key_link(client, off=(), name=DEVICE, delete=False):
    """A link made earlier to fetch a device's key: what it answers when used."""
    arrange(off)
    db = probe.DB
    for table in ('device_keys', 'key_download_tokens'):
        db[table].docs.clear()
    db['device_keys'].docs.append({'key_id': 'k-1', 'device_id': name, 'algorithm': 'ECC', 'generated_at': datetime.now(),
                                   'expires_at': later(), 'public_key_pem': 'public', 'key_fingerprint': 'f'})
    db['key_download_tokens'].docs.append({'token': 't-1', 'device_id': name, 'key_id': 'k-1', 'download_count': 0,
                                           'max_downloads': 3, 'expires_at': datetime.now() + timedelta(days=1)})
    deleted = removed = None
    if delete:
        probe.CALLER['org'] = ORG
        response = client.delete(f'/api/v1/devices/{name}', headers=account())
        deleted = response.status_code
        removed = ("write", "key_download_tokens.delete") in probe.EVENTS
        response.close()
    response = client.get('/api/v1/certificates/keys/download/t-1')
    answer = response.get_data(as_text=True)
    response.close()
    return {'status': response.status_code, 'body': answer[:400], 'deleted': deleted, 'removed': removed}


def reads(client):
    """Every address that can be read: which of them answer a device's own credential, switched off?"""
    credentials = {'nobody': dict, 'console key': BY_DEVICE['console key'], 'certificate': certificate,
                   'newer key': lambda: {'X-API-KEY': NEWER}}
    answered = {who: [] for who in credentials}
    # the control: the same credentials do read something while the device is on
    on = []
    for who in ('console key', 'certificate'):
        arrange(())
        probe.CALLER['org'] = ORG
        response = client.get('/api/v1/device/configuration', headers=credentials[who]())
        on.append(response.status_code)
        response.close()
    rules = sorted(rule for method, rule, _endpoint, _arguments in probe.routes() if method == 'GET')
    for rule in rules:
        for who, headers in credentials.items():
            arrange((DEVICE,))
            probe.CALLER['org'] = ORG
            response = client.get(probe.fill(rule), headers=headers(), buffered=False)
            if response.status_code < 300:
                answered[who].append(rule)
            response.close()
    return {'count': len(rules), 'answered': answered, 'on': on}


def left_out():
    """Blueprints the application is written to have that this run does not."""
    import importlib
    import re

    import api

    with open(api.__file__, encoding='utf-8') as source:
        expected = re.findall(r'from \.(controllers\.\w+) import (\w+_bp)\b', source.read())
    missing = []
    for module, name in expected:
        try:
            blueprint = getattr(importlib.import_module('api.' + module), name)
        except Exception as error:
            missing.append(f'{name}: {type(error).__name__}')
            continue
        if blueprint.name not in probe.app.blueprints:
            missing.append(name)
    return {'expected': len(expected), 'missing': missing}


def main():
    client = probe.app.test_client()
    calls = []
    for rule, address, body, senders, whose in SENDS:
        method = METHODS.get(rule, 'POST')
        for who, headers in senders.items():
            calls.append({'rule': rule, 'method': method, 'who': who,
                          'off': send(client, method, address or rule, body, headers, (whose,)),
                          'on': send(client, method, address or rule, body, headers, ()),
                          'gone': send(client, method, address or rule, body, headers, (), (whose,))})
    writes = sorted({f'{method} {rule}' for method, rule, _endpoint, _arguments in probe.routes()
                     if method in ('POST', 'PUT', 'PATCH')})
    sys.__stdout__.write('\nPROBE-RESULT ' + json.dumps({'calls': calls, 'writes': writes, 'reads': reads(client), 'blueprints': left_out(),
                                                   'key_link': {'off': key_link(client, (DEVICE,)), 'on': key_link(client),
                                                                'before registration': key_link(client, name='not-yet-registered'),
                                                                'deleted': key_link(client, delete=True)}},
                                                  default=str) + '\n')
    sys.__stdout__.flush()
    probe.LOGS.cleanup()


if __name__ == '__main__':
    import logging
    logging.disable(logging.CRITICAL)
    main()
    os._exit(0)
