# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""Only the reading lists the screens ask for are kept in Redis.

Each ``limit`` is its own key and a request may ask for up to 10000 rows, so caching
every size let one signed-in user fill Redis with copies of one device's readings.
"""

import sys
import types

import pytest

from loading import Api

USER = {'organization_id': 'org-1', 'email': 'member@one.test'}


class Rows(list):
    def sort(self, *_):
        return self


@pytest.fixture()
def read(monkeypatch):
    """services/device_service.py with a database that has one device and one reading."""
    kept = []
    api = Api('ce_api_cache_limit')
    db = types.SimpleNamespace(devices=types.SimpleNamespace(find_one=lambda *_: {'device_id': 'd1'}),
                               telemetry=types.SimpleNamespace(find=lambda *a, **k: Rows([{'v': 1}])))
    api.stand_in('core.database', get_db=lambda: db, get_redis=lambda: None)
    api.stand_in('core.rbac', RBAC=types.SimpleNamespace(is_platform_admin=lambda user: False))
    api.stand_in('services.audit_service')
    api.stand_in('services.public_key')
    api.stand_in('utils.data_fixes', fix_telemetry_data=lambda rows: list(rows))
    api.stand_in('services.telemetry_cache_service', telemetry_cache_service=types.SimpleNamespace(
        get_telemetry_from_cache=lambda *_: None,
        set_telemetry_cache=lambda device, rows, limit: kept.append(limit)))
    # its helpers are imported as ``api.*``; stand in for them for the length of this test
    for name in ('api', 'api.tolerance_methods', 'api.tolerance_methods.exception_handling',
                 'api.tolerance_methods.retry', 'api.tolerance_methods.validation'):
        monkeypatch.setitem(sys.modules, name, api.stand_in(f'helpers.{name}'))
    service = api.load('services.device_service')

    def ask(limit):
        del kept[:]
        assert service.get_device_telemetry('d1', USER, limit) == [{'v': 1}]
        return kept

    return ask


@pytest.mark.parametrize('limit', [1, 20, 50, 100])
def test_the_sizes_the_screens_ask_for_are_kept(read, limit):
    assert read(limit) == [limit]


@pytest.mark.parametrize('limit', [101, 9999, 10000])
def test_a_larger_read_is_answered_and_not_kept(read, limit):
    assert read(limit) == []
