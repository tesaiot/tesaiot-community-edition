# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""A device key's prefix comes from the start of the device id, so sensor-01 and
sensor-02 share it. Each key has to reach its own device and no other."""

import types

import pytest

pytest.importorskip('flask')
pytest.importorskip('jwt')

from loading import Api  # noqa: E402


@pytest.fixture(scope='module')
def api():
    loaded = Api('ce_api_device_keys')
    loaded.stand_in('core.database', get_db=lambda: None, get_redis=lambda: None, get_vault=lambda: None)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv('JWT_SECRET', 'test-only-signing-value-of-enough-length-0000')
        keys = loaded.load('services.api_key_security_service').APIKeySecurityService
        lookup = loaded.load('core.auth').validate_device_api_key
    return types.SimpleNamespace(keys=keys, lookup=lookup)


class Rows(list):
    def find(self, query):
        return [row for row in self if all(row.get(k) == v for k, v in query.items())]

    def find_one(self, query):
        return next(iter(self.find(query)), None)


def record(api, device, key, **more):
    return {'device_id': device, 'api_key_hash': api.keys.hash_api_key(key),
            'api_key_prefix': api.keys.extract_prefix(key), **more}


KEYS = {'sensor-01': 'tesa_dak_sensor-0_' + '1' * 32, 'sensor-02': 'tesa_dak_sensor-0_' + '2' * 32}


@pytest.fixture(params=['device_auth', 'devices'])
def store(request, api):
    """The key hash is in device_auth for a new device, and may be only on the device row."""
    devices = Rows({'device_id': d, 'status': 'active'} for d in KEYS)
    device_auth = Rows()
    if request.param == 'device_auth':
        device_auth.extend(record(api, d, k, is_active=True) for d, k in KEYS.items())
    else:
        for row in devices:
            row.update(record(api, row['device_id'], KEYS[row['device_id']]))
    return types.SimpleNamespace(devices=devices, device_auth=device_auth, kind=request.param)


@pytest.mark.parametrize('device', list(KEYS))
def test_each_key_reaches_its_own_device(api, store, device):
    assert api.lookup(store, KEYS[device])['device_id'] == device


def test_a_key_of_no_device_reaches_none(api, store):
    assert api.lookup(store, 'tesa_dak_sensor-0_' + '9' * 32) is None


def test_a_device_that_is_not_active_is_not_reached(api, store):
    store.devices[1]['status'] = 'inactive'
    assert api.lookup(store, KEYS['sensor-02']) is None
    assert api.lookup(store, KEYS['sensor-01'])['device_id'] == 'sensor-01'


def test_a_switched_off_record_is_not_used(api):
    devices = Rows([{'device_id': 'sensor-02', 'status': 'active'}])
    device_auth = Rows([record(api, 'sensor-02', KEYS['sensor-02'], is_active=False)])
    assert api.lookup(types.SimpleNamespace(devices=devices, device_auth=device_auth), KEYS['sensor-02']) is None


def test_only_the_record_a_new_key_is_written_to_counts(api):
    # a device made again under the same id leaves a second record behind
    devices = Rows([{'device_id': 'sensor-02', 'status': 'active'}])
    device_auth = Rows([record(api, 'sensor-02', KEYS['sensor-02'], is_active=True),
                        record(api, 'sensor-02', KEYS['sensor-01'], is_active=True)])
    db = types.SimpleNamespace(devices=devices, device_auth=device_auth)
    assert api.lookup(db, KEYS['sensor-02'])['device_id'] == 'sensor-02'
    assert api.lookup(db, KEYS['sensor-01']) is None
