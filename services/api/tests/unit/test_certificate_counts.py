"""The dashboard's certificate figures are counted from the caller's own device records."""
import importlib.util
import sys
import types
from datetime import datetime, timedelta
from pathlib import Path


def _service_module(monkeypatch):
    for name in ('certs', 'certs.core', 'certs.services'):
        package = types.ModuleType(name)
        package.__path__ = []
        monkeypatch.setitem(sys.modules, name, package)
    database = types.ModuleType('certs.core.database')
    database.get_db = database.get_vault = lambda: None
    acl = types.ModuleType('certs.services.notification_acl_service')
    acl.create_notification_safe = lambda *a, **k: None
    monkeypatch.setitem(sys.modules, database.__name__, database)
    monkeypatch.setitem(sys.modules, acl.__name__, acl)
    path = Path(__file__).resolve().parents[2] / 'api' / 'services' / 'certificate_monitoring_service.py'
    spec = importlib.util.spec_from_file_location('certs.services.certificate_monitoring_service', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_counts_only_the_scoped_devices_and_those_about_to_expire(monkeypatch):
    service = _service_module(monkeypatch).CertificateMonitoringService()
    in_days = lambda days: {'expires_at': (datetime.now() + timedelta(days=days, hours=1)).isoformat()}
    asked = []

    def find(query):
        asked.append(query)
        return [{'device_id': name, 'certificate_serial': name, 'certificate_info': in_days(days)}
                for name, days in (('soon', 10), ('later', 200), ('gone', -3))]

    service.db = types.SimpleNamespace(devices=types.SimpleNamespace(find=find))
    health = service.get_certificate_health_overview({'organization_id': 'org-1'})
    assert asked[0]['organization_id'] == 'org-1'
    assert (health['total_certificates'], health['expiring_soon'], health['expired']) == (3, 1, 1)


def test_only_a_known_unexpired_certificate_counts_as_valid(monkeypatch):
    service = _service_module(monkeypatch).CertificateMonitoringService()
    in_days = lambda days: {'expires_at': (datetime.now() + timedelta(days=days, hours=1)).isoformat()}
    rows = [('soon', in_days(0)), ('gone', in_days(-3)), ('undated', {}), ('fine', in_days(200))]
    service.db = types.SimpleNamespace(devices=types.SimpleNamespace(find=lambda query: [
        {'device_id': name, 'certificate_serial': name, 'certificate_info': info} for name, info in rows]))
    health = service.get_certificate_health_overview()
    assert (health['total_certificates'], health['active'], health['expired']) == (4, 2, 1)
    assert (health['expiring_soon'], health['expiring_critical'], health['expiring_urgent']) == (1, 1, 0)


def test_the_expiry_list_is_taken_from_the_scoped_devices(monkeypatch):
    service = _service_module(monkeypatch).CertificateMonitoringService()
    asked = []
    service.db = types.SimpleNamespace(devices=types.SimpleNamespace(find=lambda query: asked.append(query) or []))
    service.check_expiring_certificates({'organization_id': 'org-1'})
    service.generate_certificate_alerts({'organization_id': 'org-1'})
    service.get_certificate_renewal_candidates({'organization_id': 'org-1'})
    assert [query.get('organization_id') for query in asked] == ['org-1'] * 3
