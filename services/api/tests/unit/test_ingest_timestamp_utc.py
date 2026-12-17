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
