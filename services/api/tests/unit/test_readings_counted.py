"""Every HTTPS reading reaches the time-series store, and is counted as what it was."""
import ast
import importlib.util
import sys
import types
from pathlib import Path

import pytest

flask = pytest.importorskip('flask')
pytest.importorskip('jsonschema')

_API = Path(__file__).resolve().parents[2] / 'api'


@pytest.fixture()
def telemetry(monkeypatch):
    """controllers/telemetry.py loaded by path, with no database behind it."""
    root = 'ce_api_counted'
    for name in ('', '.controllers', '.core', '.services', '.utils'):
        package = types.ModuleType(root + name)
        package.__path__ = [str(_API / name.lstrip('.'))]
        monkeypatch.setitem(sys.modules, root + name, package)
    database = types.ModuleType(root + '.core.database')
    database.get_db = lambda: types.SimpleNamespace(
        devices=types.SimpleNamespace(find_one=lambda query: {'organization_id': 'org-9'}))
    database.get_postgres = database.get_redis = lambda: None
    auth = types.ModuleType(root + '.core.auth')
    for name in ('require_api_key', 'require_api_key_or_mtls', 'require_auth', 'require_telemetry_ingest'):
        setattr(auth, name, lambda f: f)
    cache = types.ModuleType(root + '.services.telemetry_cache_service')
    cache.invalidate_telemetry_cache_on_ingest = lambda device_id: None
    for module in (database, auth, cache):
        monkeypatch.setitem(sys.modules, module.__name__, module)

    def load(*parts):
        name = '.'.join((root,) + parts)
        spec = importlib.util.spec_from_file_location(name, _API.joinpath(*parts).with_suffix('.py'))
        module = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, module)
        spec.loader.exec_module(module)
        return module

    load('utils', 'validation')
    load('utils', 'timefmt')
    return load('controllers', 'telemetry')


def _metadata_as(telemetry, auth_method, metadata):
    with flask.Flask('t').test_request_context():
        flask.g.auth_method = auth_method
        return telemetry._server_transport(metadata)


@pytest.mark.parametrize('claim', [{'source': 'mqtt_bridge_vault'}, {'forwarded_by': 'mqtt'}, {}])
@pytest.mark.parametrize('auth_method', ['api_key', 'mtls', None])
def test_a_device_cannot_name_its_own_transport(telemetry, auth_method, claim):
    stored = _metadata_as(telemetry, auth_method, claim)
    assert telemetry.transport_of(stored.get('forwarded_by'), stored.get('source')) == 'https'


def test_the_bridge_account_is_believed(telemetry):
    stored = _metadata_as(telemetry, 'service_relay', {'source': 'mqtt_bridge_vault'})
    assert telemetry.transport_of(stored.get('forwarded_by'), stored.get('source')) == 'mqtt'


def test_nested_values_are_flattened_at_any_depth(telemetry):
    assert telemetry.flatten_telemetry_data({'accel': {'x': 1, 'raw': {'y': 2}}, 't': 3}) == {
        'accel_x': 1, 'accel_raw_y': 2, 't': 3}


def test_an_https_route_sample_is_written_with_its_organisation(telemetry, monkeypatch):
    written = []
    monkeypatch.setattr(telemetry, 'store_telemetry_timeseries', lambda *args: written.append(args) or True)
    assert telemetry.record_https_sample('dev-1', {'data': {'t': 1}})
    assert telemetry.record_https_sample('dev-1', {'t': 2}, 'org-1')
    assert [(a[0], a[2], a[4]) for a in written] == [('dev-1', {'t': 1}, 'org-9'), ('dev-1', {'t': 2}, 'org-1')]
    assert not telemetry.record_https_sample('dev-1', None)


def test_no_function_stores_a_reading_the_dashboard_cannot_count():
    """A source check: whatever inserts into `telemetry` also writes the time series."""
    missing = []
    for path in _API.rglob('*.py'):
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            body = ast.unparse(node)
            if 'telemetry.insert_one(' not in body and 'telemetry.insert_many(' not in body:
                continue
            if node.name == 'store_mongodb_telemetry':  # its callers write both
                continue
            if path.name == 'relay_ingest.py' and 'write_series(' in body:
                continue  # the writer is passed in; checked below
            if 'record_https_sample(' not in body and 'store_telemetry_timeseries(' not in body:
                missing.append(f'{path.relative_to(_API)}:{node.name}')
    assert missing == []

    route = (_API / 'controllers' / 'telemetry.py').read_text()
    writer = next(ast.unparse(node) for node in ast.walk(ast.parse(route))
                  if isinstance(node, ast.FunctionDef) and node.name == '_relay_series')
    assert 'write_series=_relay_series' in route
    assert 'store_batch(' in writer and 'store_timescaledb_metrics(' in writer
    # and the rows handed to it are marked with the transport the server saw
    assert '_server_transport(reading[' in route
