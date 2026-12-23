# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""Every route that takes a device's data follows that device's status.

status_probe.py sends to each of them with the device switched off and on.
Every route of the application that writes is listed here: it is either one the
probe sends to, or it is in NOT_SENDING. A new route is in neither, so this
fails until somebody has decided which it is.
"""

import json
import os
import subprocess
import sys

import pytest

for needed in ('flask', 'fastapi', 'a2wsgi', 'pymongo', 'redis', 'psycopg2', 'hvac', 'paho.mqtt.client',
               'cryptography', 'jwt'):
    pytest.importorskip(needed)

HERE = os.path.dirname(os.path.abspath(__file__))
NOT_ACTIVE = 'Device is not active'
FASTAPI = '/api/v1/device-management'

# Routes that take a reading or a report from a device, or for one. The probe sends to each.
SENDS = """
POST /api/v1/telemetry
POST /api/v1/telemetry/batch
POST /api/v1/telemetry/bridge
POST /api/v1/telemetry/bridge/batch
POST /api/v1/devices/telemetry
POST /api/v1/devices/status
POST /api/v1/devices/<device_id>/telemetry/ingest
POST /api/v1/devices/<device_id>/telemetry/authenticated
POST /api/v1/devices/<device_uuid>/telemetry
POST /api/v1/gateways/<gateway_id>/devices
POST /api/v1/gateways/<gateway_id>/telemetry/batch
POST /api/v1/proxy/ble/telemetry
POST /api/v1/device/telemetry
POST /api/v1/device/telemetry/batch
POST /api/v1/device/heartbeat
POST /api/v1/device/configuration
POST /api/v1/device/command/response
POST /api/v1/device-management/telemetry/ingest/{device_id}
POST /api/v1/device-management/telemetry/batch/ingest
PUT /api/v1/devices/<device_id>
POST /internal/v1/certificates/sign
""".strip().splitlines()

# These take nothing a device sends: accounts, sessions, managing devices and
# certificates, dashboards and logs of the console, and the broker's own hooks
# (which have the broker's secret and the broker's rules).
NOT_SENDING = """
PATCH /api/v1/device-groups/<group_id>
PATCH /api/v1/users/me
POST /api/dashboard/modularization/metrics/snapshot
POST /api/dashboard/security-audit
POST /api/v1/auth/change-password
POST /api/v1/auth/forgot-password
POST /api/v1/auth/login
POST /api/v1/auth/logout
POST /api/v1/auth/otp/forgot-password/reset
POST /api/v1/auth/otp/forgot-password/reset-password
POST /api/v1/auth/otp/forgot-password/send-otp
POST /api/v1/auth/otp/forgot-password/verify-otp
POST /api/v1/auth/otp/resend-otp
POST /api/v1/auth/otp/send-otp
POST /api/v1/auth/otp/set-initial-password
POST /api/v1/auth/otp/verify-otp
POST /api/v1/auth/refresh
POST /api/v1/auth/reset-password
POST /api/v1/auth/token
POST /api/v1/auth/validate-token
POST /api/v1/certificates/acme/renew
POST /api/v1/certificates/acme/settings
POST /api/v1/certificates/alerts
POST /api/v1/certificates/auto-renewal
POST /api/v1/certificates/auto-renewal/trigger
POST /api/v1/certificates/bulk
POST /api/v1/certificates/check-alerts
POST /api/v1/certificates/devices/<device_id>/certificate
POST /api/v1/certificates/devices/<device_id>/certificate/sign-csr
POST /api/v1/certificates/keys/distribute
POST /api/v1/certificates/keys/escrow
POST /api/v1/certificates/keys/escrow/<escrow_id>/release
POST /api/v1/certificates/keys/generate
POST /api/v1/certificates/self-service/alerts/<alert_id>/acknowledge
POST /api/v1/certificates/self-service/batch-renew
POST /api/v1/certificates/self-service/renew/<device_id>
POST /api/v1/certificates/test-notification
POST /api/v1/certificates/validate-csr
POST /api/v1/certificates/validate-ttl
POST /api/v1/dashboard/modularization/metrics/snapshot
POST /api/v1/dashboard/security-audit
POST /api/v1/device-groups
POST /api/v1/device-groups/<group_id>/devices
POST /api/v1/device/<device_id>/certificate/renew-request
POST /api/v1/devices/
POST /api/v1/devices/<device_id>/certificate/renew
POST /api/v1/devices/<device_id>/certificate/revoke
POST /api/v1/devices/<device_id>/commands/config
POST /api/v1/devices/<device_id>/csr-workflow/status
POST /api/v1/devices/<device_id>/logs/enhanced
POST /api/v1/devices/<device_id>/public-key
POST /api/v1/devices/<device_id>/regenerate-api-key
POST /api/v1/devices/<device_id>/reset-mqtt-password
POST /api/v1/devices/<device_id>/reset-password
POST /api/v1/devices/bulk-import
POST /api/v1/devices/bulk-import/validate-csv
POST /api/v1/devices/mtls/test
POST /api/v1/devices/provision/zero-touch
POST /api/v1/devices/qrcode/bulk
POST /api/v1/devices/qrcode/scan
POST /api/v1/devices/templates
POST /api/v1/emqx/acl
POST /api/v1/emqx/auth
POST /api/v1/emqx/disconnect
POST /api/v1/logs/console
POST /api/v1/logs/phase1/log
POST /api/v1/logs/storage/cleanup
POST /api/v1/monitoring/pools/reset/<pool_name>
POST /api/v1/organizations/<org_id>/api-keys
POST /api/v1/organizations/<org_id>/api-keys/<key_id>/rotate
POST /api/v1/setup/complete
POST /api/v1/setup/verify-token
POST /api/v1/users/
POST /api/v1/users/<user_id>/activate
POST /api/v1/users/<user_id>/deactivate
POST /api/v1/users/<user_id>/reset-password
POST /api/v1/users/create-with-otp
POST /api/v1/users/me/change-password
POST /api/v1/webhook/emqx/events
PUT /api/v1/auth/profile
PUT /api/v1/certificates/keys/rotation-policy
PUT /api/v1/certificates/policies/certificates
PUT /api/v1/devices/<device_id>/csr-workflow/step
PUT /api/v1/devices/<device_id>/status
PUT /api/v1/devices/auto-registration/settings
PUT /api/v1/devices/templates/<template_id>
PUT /api/v1/users/<user_id>
PUT /api/v1/users/me
PUT /api/v1/users/me/preferences
""".strip().splitlines()

# accepted, but the probe sees no stored reading: the route records something else, or stores later
NO_ROW = frozenset((
    '/api/v1/gateways/<gateway_id>/devices', '/api/v1/device/heartbeat', '/api/v1/device/configuration',
    '/api/v1/device/command/response', '/api/v1/devices/status', FASTAPI + '/telemetry/ingest/{device_id}',
    FASTAPI + '/telemetry/batch/ingest'))
# past the sign-in, refused only for what the stand-in does not hold or the body is not
REACHED = {'/api/v1/device/command/response': 'COMMAND_NOT_FOUND',
           '/internal/v1/certificates/sign': 'CSR_SIGNING_FAILED'}


@pytest.fixture(scope='module')
def probe():
    run = subprocess.run([sys.executable, '-B', os.path.join(HERE, 'status_probe.py')],
                         capture_output=True, text=True, timeout=900, cwd=os.path.dirname(os.path.dirname(HERE)))
    answers = [line for line in run.stdout.splitlines() if line.startswith('PROBE-RESULT ')]
    assert answers, run.stderr[-3000:]
    return json.loads(answers[-1][len('PROBE-RESULT '):])


def test_every_route_that_writes_is_listed(probe):
    found, listed = set(probe['writes']), set(SENDS) | set(NOT_SENDING)
    assert sorted(found - listed) == [], 'a route nobody has looked at'
    assert sorted(listed - found) == [], 'listed, but there is no such route'
    assert set(SENDS).isdisjoint(NOT_SENDING)


def test_the_application_looked_at_is_the_whole_one(probe):
    assert probe['blueprints']['expected'] > 20
    assert probe['blueprints']['missing'] == []


def test_every_listed_sending_route_is_sent_to(probe):
    assert sorted({f"{call['method']} {call['rule']}" for call in probe['calls']}) == sorted(SENDS)


def test_a_device_switched_off_is_refused_and_nothing_is_stored(probe):
    accepted = [f"{c['rule']} ({c['who']}): {c['off']['status']} {c['off']['stored']}" for c in probe['calls']
                if c['off']['stored'] or not (c['off']['status'] in (401, 403) or NOT_ACTIVE in c['off']['body'])]
    assert accepted == []


def test_nothing_is_stored_for_a_device_with_no_record(probe):
    """Deleted, or never registered. A child registered again after it was deleted is a new registration."""
    taken = [f"{c['rule']} ({c['who']}): {c['gone']['status']} {c['gone']['stored']}" for c in probe['calls']
             if c['who'] != 'gateway key, the same child again' and (c['gone']['stored'] or not (
                 c['gone']['status'] >= 400 or 'not found' in c['gone']['body'] or 'not attached' in c['gone']['body']))]
    assert taken == []


def test_the_same_calls_are_accepted_when_it_is_on(probe):
    """Or the test above would pass for a call that never worked."""
    failed = [f"{c['rule']} ({c['who']}): {c['on']['status']} {c['on']['body'][:120]}" for c in probe['calls']
              if not (c['rule'] in REACHED and REACHED[c['rule']] in c['on']['body'])
              and (c['on']['status'] >= 300 or NOT_ACTIVE in c['on']['body']
                   or (c['rule'] not in NO_ROW and not c['on']['stored']))]
    assert failed == []


def test_a_link_to_a_key_is_refused_once_its_device_is_switched_off(probe):
    off, on = probe['key_link']['off'], probe['key_link']['on']
    assert on['status'] == 200, on
    assert off['status'] == 403 and NOT_ACTIVE in off['body'], off


def test_keys_made_before_registration_can_be_fetched_and_a_deleted_devices_link_is_gone(probe):
    early, deleted = probe['key_link']['before registration'], probe['key_link']['deleted']
    assert early['status'] == 200, early
    assert deleted['deleted'] == 200, deleted
    assert deleted['removed'], deleted  # the stand-in only records a delete


def test_no_address_reads_for_a_device_switched_off(probe):
    """Nothing to list here: what answers its credential must also answer somebody with none."""
    reads = probe['reads']
    assert reads['count'] > 50
    assert reads['on'] == [200, 200]
    public = set(reads['answered'].pop('nobody'))
    assert {who: sorted(set(rules) - public) for who, rules in reads['answered'].items()} == \
        {who: [] for who in reads['answered']}
