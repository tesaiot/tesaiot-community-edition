# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""One bad value or one odd record must not take the others with it."""

import datetime
import types

import pytest

from loading import Api, Collection


class _Postgres:
    """One shared connection: after a failed statement it refuses everything
    until the transaction, or its savepoint, is rolled back."""

    def __init__(self, refuses):
        self.refuses, self.aborted, self.saved, self.pending, self.rows = refuses, False, 0, [], []

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, sql, params=None):
        word = ' '.join(sql.split())
        if word.startswith('ROLLBACK TO SAVEPOINT'):
            self.aborted = False
            del self.pending[self.saved:]
            return
        if self.aborted:
            raise RuntimeError('current transaction is aborted')
        if word.startswith('SAVEPOINT'):
            self.saved = len(self.pending)
        elif word.startswith('INSERT INTO'):
            table = word.split()[2]
            if table == self.refuses:
                self.aborted = True
                raise RuntimeError('value refused')
            self.pending.append(table)

    def commit(self):
        if not self.aborted:
            self.rows += self.pending
        self.rollback()

    def rollback(self):
        self.pending, self.aborted = [], False


@pytest.fixture(scope='module')
def api():
    api = Api('ce_api_failures')
    state = types.SimpleNamespace(postgres=None, devices=[])
    db = types.SimpleNamespace(devices=Collection({'device_id': 'pump-1', 'type': 'pump'}))
    db.devices.find = lambda query: state.devices
    api.stand_in('core.database', get_db=lambda: db, get_postgres=lambda: state.postgres)
    api.stand_in('services.notification_acl_service')
    state.store = api.load('services.telemetry_timescale_integration')
    state.monitoring = api.load('services.certificate_monitoring_service')
    return state


def store(api, refuses):
    api.postgres = _Postgres(refuses)
    service = api.store.TelemetryTimescaleIntegration.__new__(api.store.TelemetryTimescaleIntegration)
    service.enabled, service._schema_ready = True, True
    service.should_store_in_timescale = lambda _: (True, 'telemetry_generic')
    stored = service.store_telemetry('pump-1', datetime.datetime(2026, 12, 20), {'t': 1.5}, {}, 'org-1')
    return stored, api.postgres


def test_a_refused_metric_keeps_the_reading(api):
    stored, postgres = store(api, 'device_telemetry')
    assert stored and postgres.rows == ['telemetry_generic', 'device_telemetry_metadata']


def test_a_refused_reading_leaves_the_connection_usable(api):
    stored, postgres = store(api, 'telemetry_generic')
    assert not stored and not postgres.aborted


def test_a_certificate_without_an_expiry_date_does_not_empty_the_list(api):
    service = api.monitoring.CertificateMonitoringService.__new__(api.monitoring.CertificateMonitoringService)
    days = {'revoked': None, 'soon': 3, 'later': 20}
    api.devices = [{'device_id': name} for name in days]
    service._get_certificate_status = lambda d: {'urgency': 'critical', 'device_id': d['device_id'],
                                                 'days_until_expiry': days[d['device_id']]}
    service.db = types.SimpleNamespace(devices=types.SimpleNamespace(find=lambda query: api.devices))
    assert [c['device_id'] for c in service.check_expiring_certificates()] == ['soon', 'later', 'revoked']
