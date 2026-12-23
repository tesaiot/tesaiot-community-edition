# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""A reading ingested without a timestamp must be stored as the instant it arrived.

BSON dates are UTC and pymongo hands them back naive, so every reader declares them
UTC. A writer that stores ``datetime.now()`` in an ``Asia/Bangkok`` container is
therefore read back seven hours in the future.

CI runs this suite with TZ=Asia/Bangkok and with TZ=UTC.
"""

import ast
import os
import sys
import types
import importlib.util
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

_HERE = os.path.dirname(os.path.abspath(__file__))
_API_DIR = os.path.abspath(os.path.join(_HERE, '..', '..', 'api'))


def _timefmt():
    spec = importlib.util.spec_from_file_location(
        'timefmt_under_test', os.path.join(_API_DIR, 'utils', 'timefmt.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Collection:
    def __init__(self, found=None):
        self.found = found
        self.inserted = []

    def find_one(self, *args, **kwargs):
        return self.found

    def insert_one(self, doc):
        self.inserted.append(doc)

    def update_one(self, *args, **kwargs):
        pass


def _load_ingest(monkeypatch, db, timeseries):
    """Compile ingest_device_telemetry alone: importing its module needs Flask and Mongo."""
    with open(os.path.join(_API_DIR, 'services', 'device_service.py'), encoding='utf-8') as fh:
        tree = ast.parse(fh.read())
    wanted = [n for n in tree.body
              if isinstance(n, ast.FunctionDef) and n.name == 'ingest_device_telemetry']
    assert wanted, 'ingest_device_telemetry not found'

    for name in ('pkg', 'pkg.services', 'pkg.controllers'):
        package = types.ModuleType(name)
        package.__path__ = []
        monkeypatch.setitem(sys.modules, name, package)
    controller = types.ModuleType('pkg.controllers.telemetry')
    controller.store_telemetry_timeseries = lambda *args: timeseries.append(args) or True
    monkeypatch.setitem(sys.modules, 'pkg.controllers.telemetry', controller)

    logs = types.ModuleType('pkg.services.device_logs_service')
    logs.device_logs_service = types.SimpleNamespace(add_device_log=lambda **kwargs: None)
    monkeypatch.setitem(sys.modules, 'pkg.services.device_logs_service', logs)

    class _Result:
        def __init__(self, ok, *args, **kwargs):
            self.ok = ok

        def __bool__(self):
            return bool(self.ok)

    namespace = {
        '__name__': 'pkg.services.device_service',
        '__package__': 'pkg.services',
        'datetime': datetime,
        'timezone': timezone,
        'timedelta': timedelta,
        'get_db': lambda: db,
        'device_out_of_service': lambda device: False,
        'TelemetryIngestResult': _Result,
        'ConnectionFailure': ConnectionError,
        'ServerSelectionTimeoutError': TimeoutError,
        'WriteError': ValueError,
        'ObjectId': types.SimpleNamespace(is_valid=lambda value: False),
        'logger': types.SimpleNamespace(
            debug=lambda *a, **k: None, info=lambda *a, **k: None,
            warning=lambda *a, **k: None, error=lambda *a, **k: None),
        'invalidate_telemetry_cache_on_ingest': lambda device_id: None,
    }
    exec(compile(ast.Module(body=wanted, type_ignores=[]), 'device_service.py', 'exec'), namespace)
    return namespace['ingest_device_telemetry']


def test_ingest_stores_the_instant_of_arrival(monkeypatch):
    db = types.SimpleNamespace(
        devices=_Collection(found={'device_id': 'd1', 'organization_id': 'o1'}),
        telemetry=_Collection())
    timeseries = []
    ingest = _load_ingest(monkeypatch, db, timeseries)

    before = datetime.now(timezone.utc)
    assert ingest('d1', {'data': {'level': 55}}, {'role': 'super_admin'})
    after = datetime.now(timezone.utc)

    stored = db.telemetry.inserted[0]['timestamp']
    assert stored.tzinfo is not None, 'a naive time is stored as if it were UTC'
    assert before <= stored <= after

    # What a reader sees after the pymongo round trip.
    from_mongo = stored.astimezone(timezone.utc).replace(tzinfo=None)
    served = datetime.fromisoformat(_timefmt().iso_from_utc_naive(from_mongo).replace('Z', '+00:00'))
    assert abs(served - stored) < timedelta(seconds=1)

    assert timeseries[0][1] == stored


def test_today_starts_at_local_midnight():
    timefmt = _timefmt()
    now = datetime(2026, 12, 17, 4, 8, 55, tzinfo=timezone.utc)
    start = timefmt.start_of_local_day(now)

    assert start.tzinfo is not None
    local = start.astimezone()
    assert (local.hour, local.minute, local.second) == (0, 0, 0)
    assert local.date() == now.astimezone().date()
    assert timedelta(0) <= now - start < timedelta(days=1)


def test_start_of_local_day_refuses_a_naive_time():
    timefmt = _timefmt()
    try:
        timefmt.start_of_local_day(datetime(2026, 12, 17, 4, 8, 55))
    except timefmt.NaiveDatetimeError:
        return
    raise AssertionError('a naive time has no single local day')


def _async_method(path, class_name, method_name, namespace):
    """Compile one method of a class alone, so its module's imports are not needed."""
    with open(path, encoding='utf-8') as fh:
        tree = ast.parse(fh.read())
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == class_name)
    method = next(n for n in cls.body
                  if isinstance(n, ast.AsyncFunctionDef) and n.name == method_name)
    exec(compile(ast.Module(body=[method], type_ignores=[]), path, 'exec'), namespace)
    return namespace[method_name]


def test_dashboard_repository_counts_today_from_local_midnight():
    import asyncio

    timefmt = _timefmt()
    path = os.path.join(_API_DIR, 'modules', 'dashboard', 'repositories',
                        'dashboard_stats_repository.py')
    count_today = _async_method(path, 'DashboardStatsRepository', '_get_data_points_today',
                                {'datetime': datetime, 'Dict': Dict, 'Any': Any,
                                 'start_of_local_day': timefmt.start_of_local_day})
    seen = []

    async def _execute_count_query(collection, query):
        seen.append((collection, query))
        return 3

    repo = types.SimpleNamespace(db=object(), logger=None,
                                 _execute_count_query=_execute_count_query)
    assert asyncio.run(count_today(repo, {'organization_id': 'o1'})) == 3

    collection, query = seen[0]
    assert collection == 'telemetry'
    assert query['organization_id'] == 'o1'
    start = query['timestamp']['$gte']
    assert start.tzinfo is not None, 'a naive midnight is compared as UTC'
    assert start == timefmt.start_of_local_day()


def test_api_key_routes_take_time_from_an_aware_clock():
    path = os.path.join(_API_DIR, 'controllers', 'device_api_key.py')
    with open(path, encoding='utf-8') as fh:
        tree = ast.parse(fh.read())
    naive = [node.lineno for node in ast.walk(tree)
             if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Attribute) and node.func.attr in ('now', 'utcnow')
             and isinstance(node.func.value, ast.Name) and node.func.value.id == 'datetime'
             and not node.args and not node.keywords]
    assert not naive, f'naive datetime.now()/utcnow() at line(s) {naive}'
