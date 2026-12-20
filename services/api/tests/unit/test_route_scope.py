# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""Every route that takes an id, called from another organization.

route_probe.py runs the real application over an in-memory stand-in and calls
each route with the ids of an organization the caller does not belong to. A
route with an id in its path is listed below: CHECKED ones refuse, EXCEPTIONS
say why they do not need to. A new route is in neither list, so this fails
until somebody has looked at it.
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
REFUSED = (401, 403, 404, 405)
OUTSIDERS = ('outsider-admin', 'outsider-user', 'outsider-role-admin', 'outsider-org-user', 'outsider-key')
# what an account may change about itself
# refused to the organization's own administrator too, and why
NOT_FOR_THE_OWNER = frozenset("""
DELETE /api/v1/device-groups/<group_id>
GET /api/v1/device-groups/<group_id>
GET /api/v1/device-groups/<group_id>/devices
GET /api/v1/devices/<device_id>/groups
GET /api/v1/certificates/keys/download/<token>
GET /api/v1/certificates/self-service/batch-jobs/<job_id>
GET /api/v1/device/<device_id>/certificate/download
GET /api/v1/devices/<device_id>/public-key
GET /api/v1/devices/<device_id>/qrcode
GET /api/v1/certificates/self-service/renewal-status/<device_id>
POST /api/v1/certificates/self-service/renew/<device_id>
POST /api/v1/certificates/self-service/alerts/<alert_id>/acknowledge
POST /api/v1/devices/<device_id>/telemetry/authenticated
POST /api/v1/devices/<device_uuid>/telemetry
POST /api/v1/gateways/<gateway_id>/devices
POST /api/v1/gateways/<gateway_id>/telemetry/batch
GET /api/v1/users/<user_id>/activity
POST /api/v1/users/<user_id>/activate
POST /api/v1/users/<user_id>/deactivate
PUT /api/v1/users/<user_id>
POST /api/v1/monitoring/pools/reset/<pool_name>
""".strip().splitlines())
# The first ten: the stand-in holds no such group, token, job, file or key.
# Then: self-service is for the account that created the device; device and
# gateway routes take that key, not a session; some account routes are for
# another role, or refuse the body sent here; pools belong to the platform.
OWN_ACCOUNT = ('/api/v1/users/me', '/api/v1/users/me/preferences', '/api/v1/auth/profile')

CHECKED = """
GET /api/v1/certificates/device/<device_id>/status
GET /api/v1/certificates/devices/<device_id>/certificate
POST /api/v1/certificates/devices/<device_id>/certificate
GET /api/v1/certificates/devices/<device_id>/certificate/download/<download_type>
GET /api/v1/certificates/devices/<device_id>/certificate/info
POST /api/v1/certificates/devices/<device_id>/certificate/sign-csr
GET /api/v1/certificates/devices/<device_id>/history
GET /api/v1/certificates/keys/download/<token>
GET /api/v1/certificates/keys/escrow/<escrow_id>
GET /api/v1/certificates/keys/sessions/<session_id>
POST /api/v1/certificates/self-service/alerts/<alert_id>/acknowledge
GET /api/v1/certificates/self-service/batch-jobs/<job_id>
POST /api/v1/certificates/self-service/renew/<device_id>
GET /api/v1/certificates/self-service/renewal-status/<device_id>
GET /api/v1/certificates/statistics/organization/<org_id>
DELETE /api/v1/device-groups/<group_id>
GET /api/v1/device-groups/<group_id>
GET /api/v1/device-groups/<group_id>/devices
POST /api/v1/device-management/telemetry/ingest/{device_id}
GET /api/v1/device-management/telemetry/latest/{device_id}
GET /api/v1/device-management/telemetry/query/{device_id}
GET /api/v1/device/<device_id>/certificate/alerts
GET /api/v1/device/<device_id>/certificate/download
GET /api/v1/device/<device_id>/certificate/health
POST /api/v1/device/<device_id>/certificate/renew-request
GET /api/v1/device/<device_id>/certificate/renewal-status/<request_id>
GET /api/v1/device/<device_id>/certificate/status
GET /api/v1/device/devices/<device_id>/telemetry/last
DELETE /api/v1/devices/<device_id>
GET /api/v1/devices/<device_id>
PUT /api/v1/devices/<device_id>
GET /api/v1/devices/<device_id>/analytics
POST /api/v1/devices/<device_id>/certificate/renew
POST /api/v1/devices/<device_id>/certificate/revoke
POST /api/v1/devices/<device_id>/commands/config
GET /api/v1/devices/<device_id>/credentials
GET /api/v1/devices/<device_id>/csr-workflow/status
POST /api/v1/devices/<device_id>/csr-workflow/status
PUT /api/v1/devices/<device_id>/csr-workflow/step
GET /api/v1/devices/<device_id>/error-patterns
GET /api/v1/devices/<device_id>/groups
GET /api/v1/devices/<device_id>/health
GET /api/v1/devices/<device_id>/logs
POST /api/v1/devices/<device_id>/logs/enhanced
GET /api/v1/devices/<device_id>/logs/stream
GET /api/v1/devices/<device_id>/mqtt-quic-server-tls-bundle.zip
GET /api/v1/devices/<device_id>/password/view/<token>
GET /api/v1/devices/<device_id>/public-key
POST /api/v1/devices/<device_id>/public-key
GET /api/v1/devices/<device_id>/qrcode
POST /api/v1/devices/<device_id>/regenerate-api-key
POST /api/v1/devices/<device_id>/reset-mqtt-password
POST /api/v1/devices/<device_id>/reset-password
GET /api/v1/devices/<device_id>/server-tls-bundle.zip
PUT /api/v1/devices/<device_id>/status
GET /api/v1/devices/<device_id>/telemetry
POST /api/v1/devices/<device_id>/telemetry/authenticated
POST /api/v1/devices/<device_id>/telemetry/ingest
GET /api/v1/devices/<device_id>/telemetry/last
POST /api/v1/devices/<device_uuid>/telemetry
POST /api/v1/gateways/<gateway_id>/devices
POST /api/v1/gateways/<gateway_id>/telemetry/batch
GET /api/v1/logs/device/<device_id>
POST /api/v1/monitoring/pools/reset/<pool_name>
GET /api/v1/organizations/<org_id>
GET /api/v1/organizations/<org_id>/api-keys
POST /api/v1/organizations/<org_id>/api-keys
DELETE /api/v1/organizations/<org_id>/api-keys/<key_id>
GET /api/v1/organizations/<org_id>/api-keys/<key_id>/metrics
POST /api/v1/organizations/<org_id>/api-keys/<key_id>/rotate
GET /api/v1/organizations/<org_id>/api-keys/<key_id>/usage
GET /api/v1/telemetry/unified/<device_id>
DELETE /api/v1/users/<user_id>
PUT /api/v1/users/<user_id>
POST /api/v1/users/<user_id>/activate
GET /api/v1/users/<user_id>/activity
POST /api/v1/users/<user_id>/deactivate
POST /api/v1/users/<user_id>/reset-password
""".strip().split('\n')

EXCEPTIONS = {
    'DELETE /api/v1/device-groups/<group_id>/devices':
        "the group is looked up in the caller's own organization; an empty request is refused as incomplete (400)",
    'PATCH /api/v1/device-groups/<group_id>':
        'as above',
    'POST /api/v1/device-groups/<group_id>/devices':
        'as above',
    'POST /api/v1/certificates/keys/escrow/<escrow_id>/release':
        'an empty request is refused as incomplete (400); release needs a token and a named user',
    'PUT /api/v1/devices/templates/<template_id>':
        'the provisioning service is not part of this edition: every caller gets an error',
    'DELETE /api/v1/devices/templates/<template_id>':
        'as above',
    'GET /api/v1/devices/provisioning/status/<session_id>':
        'as above',
    'GET /api/v1/devices/schemas/<schema_type>':
        'a fixed schema, the same for everyone',
    'GET /api/v1/devices/<device_id>/logs/enhanced':
        "answers another organization's device as one with no logs",
    'GET /api/v1/devices/<device_id>/logs/enhanced/errors':
        'as above',
    'GET /api/v1/platform-admin/organizations/<org_id>/configuration':
        'fixed community defaults; nothing stored is read',
    'GET /api/v1/ui-customization/organizations/<org_id>/ui-configuration':
        'as above',
    'WEBSOCKET /api/v1/device-management/telemetry/stream/{device_id}':
        'not reachable: the module is served through WSGI, which carries no websockets',
}


@pytest.fixture(scope='module')
def routes():
    run = subprocess.run([sys.executable, '-B', os.path.join(HERE, 'route_probe.py')],
                         capture_output=True, text=True, timeout=900, cwd=os.path.dirname(os.path.dirname(HERE)))
    answers = [line for line in run.stdout.splitlines() if line.startswith('PROBE-RESULT ')]
    assert answers, run.stderr[-3000:]
    return json.loads(answers[-1][len('PROBE-RESULT '):])


def name(route):
    return f"{route['method']} {route['rule']}"


def calls(route, actors):
    for actor, answer in route.items():
        if isinstance(answer, dict) and actor.split('/')[0] in actors:
            yield actor, answer


def effects(answer):
    """Everything a call did to the victim's data, or to the services around it."""
    return [e for e in answer['events'] if not e.startswith(('read:', 'count:')) and e != 'redis:get']


def test_every_route_with_an_id_is_listed(routes):
    found = {name(r) for r in routes if r['arguments'] and not r['rule'].startswith('/static/')}
    listed = set(CHECKED) | set(EXCEPTIONS)
    assert sorted(found - listed) == [], 'a route nobody has looked at'
    assert sorted(listed - found) == [], 'listed, but there is no such route'
    assert set(CHECKED).isdisjoint(EXCEPTIONS)


def test_another_organization_is_refused(routes):
    let_in = [(name(r), actor, answer['status'])
              for r in routes if name(r) in CHECKED
              for actor, answer in calls(r, OUTSIDERS) if answer['status'] not in REFUSED]
    assert let_in == []


def test_another_organization_reads_and_changes_nothing(routes):
    touched = [(name(r), actor, effects(answer), answer['leaked'])
               for r in routes
               for actor, answer in calls(r, OUTSIDERS) if answer['leaked'] or effects(answer)]
    assert touched == []


def test_a_view_only_account_changes_only_itself_and_gets_no_secret(routes):
    touched = [(name(r), actor, effects(answer))
               for r in routes if r['rule'] not in OWN_ACCOUNT
               for actor, answer in calls(r, ('viewer',))
               if effects(answer) and (r['method'] != 'GET' or answer['leaked'])]
    assert touched == []


def test_a_view_only_account_can_still_look_after_itself(routes):
    mine = OWN_ACCOUNT + ('/api/v1/auth/logout', '/api/v1/auth/refresh', '/api/v1/auth/change-password',
                          '/api/v1/users/me/change-password')
    seen = {r['rule'] for r in routes if r['rule'] in mine and r['method'] != 'GET'}
    assert seen == set(mine)
    refused = [(name(r), answer['status']) for r in routes if r['rule'] in mine and r['method'] != 'GET'
               for _, answer in calls(r, ('viewer',)) if answer['status'] == 403]
    assert refused == []


def answered(routes, rule, actor):
    return next(r[actor]['status'] for r in routes if name(r) == rule)


def test_the_organization_itself_is_let_in(routes):
    shut = [(name(r), r['owner']['status']) for r in routes
            if name(r) in CHECKED and r['owner']['status'] in REFUSED and name(r) not in NOT_FOR_THE_OWNER]
    assert shut == []


@pytest.mark.parametrize('actor', ['own-admin', 'own-org-user'])
def test_a_member_still_edits_their_organizations_device(routes, actor):
    for method in ('PUT', 'DELETE'):
        assert answered(routes, f'{method} /api/v1/devices/<device_id>', actor) not in REFUSED


def test_a_member_issues_credentials_only_for_their_own_devices(routes):
    asked = [r for r in routes if 'own-colleague' in r and r['method'] == 'POST']
    assert {name(r) for r in asked} == {f'POST /api/v1/devices/<device_id>/{ending}' for ending in
                                        ('reset-password', 'reset-mqtt-password', 'regenerate-api-key')}
    for r in asked:
        assert r['own-colleague']['status'] == 403, r['endpoint']
        assert r['own-org-user']['status'] not in REFUSED, r['endpoint']


def test_a_member_sets_the_status_of_only_their_own_device(routes):
    status = next(r for r in routes if name(r) == 'PUT /api/v1/devices/<device_id>/status')
    assert status['own-colleague']['status'] in REFUSED
    assert status['own-org-user']['status'] == 200


def test_an_administrator_edits_a_user_of_their_organization(routes):
    user = next(r for r in routes if name(r) == 'PUT /api/v1/users/<user_id>')
    assert [user[actor + '/edit']['status'] for actor in ('owner', 'own-admin')] == [200, 200]


def test_an_organization_key_reads_its_own_and_no_other(routes):
    reading = 'GET /api/v1/devices/<device_id>/telemetry/last'
    assert answered(routes, reading, 'own-key') == 200
    assert answered(routes, reading, 'outsider-key') in REFUSED


def test_no_listing_gives_another_organizations_rows(routes):
    """Routes with no id in the path: the answer must not carry the rows."""
    carried = [(name(r), actor) for r in routes if not r['arguments']
               for actor, answer in calls(r, OUTSIDERS)
               if answer['leaked'] or any(e.startswith('timeseries:') for e in answer['events'])]
    assert carried == []



def test_the_key_routes_that_never_answered_are_gone(routes):
    assert [name(r) for r in routes if r['rule'].startswith('/api/v1/api-keys')] == []
