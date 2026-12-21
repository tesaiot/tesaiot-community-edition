# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""GET /api/v1/devices/<id>?fields=metadata: the metadata of a device and
nothing else. The full read counts every telemetry row of the device and looks
up the newest one; the MQTT bridge asks for the metadata alone before each
retained status, so this read must not touch the telemetry collection. Same
login, permission and organization check as the full read. The real route; the
database is a stand-in that records what is asked of it.
"""

import types

import pytest

flask = pytest.importorskip('flask')
pytest.importorskip('jwt')
pytest.importorskip('bson')
pytest.importorskip('jsonschema')

from loading import Api, Collection  # noqa: E402

USERS = {
    'one': {'role': 'organization_admin', 'organization_id': 'org-1', 'email': 'one@example.com'},
    'two': {'role': 'organization_admin', 'organization_id': 'org-2', 'email': 'two@example.com'},
    'viewer': {'role': 'user', 'organization_id': 'org-1', 'email': 'viewer@example.com'},
}


class Telemetry:
    """Stands for the telemetry collection: any use of it is recorded."""

    def __init__(self):
        self.used = []

    def count_documents(self, *args, **kwargs):
        self.used.append('count_documents')
        return 1_000_000

    def find_one(self, *args, **kwargs):
        self.used.append('find_one')
        return None

    def find(self, *args, **kwargs):
        self.used.append('find')
        return []

# What the full read answered, byte for byte, before the light read was added (taken from the code of
# 18826e98 with this same fixture): a read without the parameter, or with another value, must not change.
GOLDEN = {
    ('one', 'pump-1'): (200, b'{"_id":"id-1","actuatorSchema":null,"api_key_prefix":null,"api_key_regenerated_at":null,"auth_mode":"mtls","certificate_algorithm":"ECC-P256","certificate_generation_method":null,"certificate_info":{"algorithm":"ECC-P256","serial":"01:02","serialNumber":"01:02","status":"unknown"},"certificate_serial":"01:02","consumer_name":null,"csr_provided":null,"device_id":"pump-1","generation_method":null,"id":"pump-1","metadata":{"certificate_algorithm":"ECC-P256","zone":"a"},"name":"Pump","organization_id":"org-1","status":"active","tags":[],"telemetrySchema":null,"telemetry_summary":{"last_update":null,"total_records":1000000},"trustm_uid":null,"type":"sensor","uuid":"uuid-1"}\n'),
    ('one', 'bare-1'): (200, b'{"_id":"id-2","actuatorSchema":null,"api_key_prefix":null,"api_key_regenerated_at":null,"auth_mode":"mtls","certificate_generation_method":null,"consumer_name":null,"csr_provided":null,"device_id":"bare-1","generation_method":null,"id":"bare-1","metadata":{},"name":"Bare","organization_id":"org-1","status":"active","tags":[],"telemetrySchema":null,"telemetry_summary":{"last_update":null,"total_records":1000000},"trustm_uid":null,"type":"sensor","uuid":"uuid-2"}\n'),
    ('two', 'pump-1'): (403, b'{"error":"Access denied"}\n'),
    ('one', 'nothing-1'): (404, b'{"error":"Device not found"}\n'),
}


@pytest.fixture
def world():
    devices = Collection(
        {'_id': 'id-1', 'uuid': 'uuid-1', 'device_id': 'pump-1', 'organization_id': 'org-1', 'name': 'Pump', 'status': 'active',
         'metadata': {'zone': 'a', 'certificate_algorithm': 'ECC-P256'}, 'certificate_serial': '01:02'},
        {'_id': 'id-2', 'uuid': 'uuid-2', 'device_id': 'bare-1', 'organization_id': 'org-1', 'name': 'Bare'},
        {'_id': 'id-3', 'uuid': 'uuid-3', 'device_id': 'null-1', 'organization_id': 'org-1', 'name': 'Null', 'metadata': None},
    )
    telemetry = Telemetry()
    caller = {'user': USERS['one']}

    def require_auth(view):
        def signed_in(*args, **kwargs):
            flask.g.current_user = caller['user']
            return view(*args, **kwargs)
        signed_in.__name__ = view.__name__
        return signed_in

    routes = Api('ce_api_device_metadata')
    routes.stand_in('core.database', get_db=lambda: types.SimpleNamespace(devices=devices, telemetry=telemetry),
                    get_redis=lambda: None)
    routes.stand_in('core.auth', require_auth=require_auth, require_role=lambda *_: (lambda view: view),
                    require_auth_or_api_key=require_auth)
    for name in ('core.access_guard', 'core.record_scope', 'services.device_service',
                 'services.telemetry_cache_service', 'services.device_logs_service',
                 'services.notification_acl_service', 'utils.bulk_create'):
        routes.stand_in(name)
    routes.stand_in('utils.timefmt', iso_from_utc_naive=lambda value: 'T')
    routes.load('utils.data_fixes')
    routes.load('core.rbac')
    routes.load('utils.validation')
    app = flask.Flask('device-metadata')
    app.register_blueprint(routes.load('controllers.devices').devices_bp, url_prefix='/d')
    client = app.test_client()

    def read(device, user='one', query='?fields=metadata'):
        caller['user'] = USERS[user]
        return client.get(f'/d/{device}{query}')

    return types.SimpleNamespace(read=read, telemetry=telemetry, app=app)


def test_the_metadata_is_answered_without_touching_the_telemetry(world):
    answer = world.read('pump-1')
    assert answer.status_code == 200, answer.get_data(as_text=True)
    assert answer.get_json() == {'device_id': 'pump-1', 'metadata': {'zone': 'a', 'certificate_algorithm': 'ECC-P256'}}
    assert world.telemetry.used == []   # no count of the device's rows, no newest-row look-up


def test_the_full_read_still_counts_the_telemetry(world):
    # control: the stand-in does notice a use, and the plain read is unchanged
    answer = world.read('pump-1', query='')
    assert answer.status_code == 200
    assert answer.get_json()['telemetry_summary']['total_records'] == 1_000_000
    assert 'count_documents' in world.telemetry.used


def test_another_field_name_gives_the_full_read(world):
    answer = world.read('pump-1', query='?fields=other')
    assert answer.status_code == 200 and 'telemetry_summary' in answer.get_json()


@pytest.mark.parametrize('device', ['bare-1', 'null-1'])
def test_a_device_without_metadata_has_an_empty_one(world, device):
    answer = world.read(device)
    assert answer.status_code == 200
    assert answer.get_json() == {'device_id': device, 'metadata': {}}
    assert world.telemetry.used == []


def test_a_device_of_another_organization_is_refused_and_nothing_is_read(world):
    answer = world.read('pump-1', user='two')
    assert answer.status_code == 403
    assert 'ECC-P256' not in answer.get_data(as_text=True)
    assert world.telemetry.used == []


def test_a_missing_device_is_not_found(world):
    assert world.read('nothing-1').status_code == 404
    assert world.telemetry.used == []


def test_a_caller_who_may_not_view_devices_is_refused(world):
    answer = world.read('pump-1', user='viewer')
    full = world.read('pump-1', user='viewer', query='')
    assert answer.status_code == full.status_code   # the light read is no wider than the full one
    if full.status_code != 200:
        assert 'ECC-P256' not in answer.get_data(as_text=True)


@pytest.mark.parametrize('user, device', [('one', 'pump-1'), ('one', 'bare-1'), ('two', 'pump-1'), ('one', 'nothing-1')])
@pytest.mark.parametrize('query', ['', '?fields=other', '?fields=', '?fields=metadata,tags', '?other=1'])
def test_a_read_without_the_parameter_answers_byte_for_byte_as_before(world, user, device, query):
    answer = world.read(device, user=user, query=query)
    assert (answer.status_code, answer.get_data()) == GOLDEN[(user, device)]


@pytest.mark.parametrize('user', ['two'])
@pytest.mark.parametrize('device', ['pump-1', 'nothing-1', 'x' * 65])
def test_the_light_read_is_refused_exactly_as_the_full_read_is(world, user, device):
    light = world.read(device, user=user)
    full = world.read(device, user=user, query='')
    assert (light.status_code, light.get_data()) == (full.status_code, full.get_data())
    assert light.status_code in (400, 403, 404)


def test_both_reads_are_one_view_behind_one_set_of_checks(world):
    rules = [r for r in world.app.url_map.iter_rules() if r.rule == '/d/<device_id>' and 'GET' in r.methods]
    assert len(rules) == 1   # no second route that could skip the login, permission or organization check
