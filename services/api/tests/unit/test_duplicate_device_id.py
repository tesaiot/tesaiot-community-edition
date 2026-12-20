# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""POST /api/v1/devices with the ID of a device that exists answers 409 and
creates nothing. The real route and its validators; the database and the device
service are stood in for.
"""

import types

import pytest

flask = pytest.importorskip('flask')
pytest.importorskip('jwt')
pytest.importorskip('bson')
pytest.importorskip('jsonschema')

from loading import Api, Collection  # noqa: E402


@pytest.fixture
def world():
    devices = Collection({'device_id': 'pump-1', 'organization_id': 'org-2'})
    created = []

    def create_device(data, user):
        if devices.find_one({'device_id': data.get('device_id')}):
            return None  # what the real one hands back when the unique index refuses the insert
        created.append(data)
        return {'device_id': data.get('device_id', 'generated'), 'name': data['name']}

    def require_auth(view):
        def signed_in(*args, **kwargs):
            flask.g.current_user = {'role': 'organization_admin', 'organization_id': 'org-1', 'email': 'x@example.com'}
            return view(*args, **kwargs)
        signed_in.__name__ = view.__name__
        return signed_in

    routes = Api('ce_api_duplicate_device')
    routes.stand_in('core.database', get_db=lambda: types.SimpleNamespace(devices=devices), get_redis=lambda: None)
    routes.stand_in('core.auth', require_auth=require_auth, require_role=lambda *_: (lambda view: view),
                    require_auth_or_api_key=require_auth)
    for name in ('core.access_guard', 'core.record_scope', 'services.device_service',
                 'services.telemetry_cache_service', 'services.device_logs_service',
                 'services.notification_acl_service', 'utils.bulk_create', 'utils.timefmt'):
        routes.stand_in(name)
    routes.stand_in('services.device_service', create_device=create_device)
    routes.stand_in('utils.data_fixes', fix_device_data=dict)
    routes.load('core.rbac')
    routes.load('utils.validation')
    app = flask.Flask('duplicate-device')
    app.register_blueprint(routes.load('controllers.devices').devices_bp, url_prefix='/d')
    client = app.test_client()

    def add(**more):
        return client.post('/d/', json={'name': 'Pump', 'type': 'sensor', **more})

    return types.SimpleNamespace(add=add, created=created)


def test_an_id_in_use_is_a_conflict_and_nothing_is_created(world):
    answer = world.add(device_id='pump-1')
    assert answer.status_code == 409, answer.get_data(as_text=True)
    assert answer.get_json()['code'] == 'DEVICE_ID_EXISTS'
    assert world.created == []


@pytest.mark.parametrize('more', [{'device_id': 'pump-2'}, {}])
def test_a_free_or_absent_id_creates_the_device(world, more):
    answer = world.add(**more)
    assert answer.status_code == 201, answer.get_data(as_text=True)
    assert len(world.created) == 1
