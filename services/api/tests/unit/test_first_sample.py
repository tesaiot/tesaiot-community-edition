# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""Each API worker prepares the TimescaleDB tables with the first sample it
stores. Two workers doing that at the same moment must both keep their sample.

The database is stood in for with the two PostgreSQL behaviours that matter:
CREATE TABLE IF NOT EXISTS fails while another transaction is creating the same
table, and pg_advisory_xact_lock waits until the holder commits or rolls back.
"""

import datetime
import threading
import types

import pytest

from loading import Api


class Server:
    def __init__(self):
        self.lock = threading.Lock()
        self.creating = {}  # table -> the connection that has not committed it yet
        self.tables = set()
        self.on_first_create = None


class Connection:
    def __init__(self, server):
        self.server, self.locked, self.rows = server, False, 0
        self.pending = []

    def cursor(self):
        return Cursor(self)

    def _end(self):
        for table in self.pending:
            self.server.creating.pop(table, None)
        self.pending = []
        if self.locked:
            self.locked = False
            self.server.lock.release()

    def commit(self):
        self.server.tables.update(self.pending)
        self.rows += 1
        self._end()

    def rollback(self):
        self._end()


class Cursor:
    def __init__(self, connection):
        self.connection = connection

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, sql, params=None):
        connection, server = self.connection, self.connection.server
        if 'pg_advisory_xact_lock' in sql and not connection.locked:
            assert server.lock.acquire(timeout=10)
            connection.locked = True
        for table in ('telemetry_generic', 'device_telemetry_metadata'):
            if f'CREATE TABLE IF NOT EXISTS {table} ' not in sql or table in server.tables:
                continue
            if server.creating.setdefault(table, connection) is not connection:
                raise RuntimeError('duplicate key value violates unique constraint "pg_type_typname_nsp_index"')
            connection.pending.append(table)
            meanwhile, server.on_first_create = server.on_first_create, None
            if meanwhile:
                meanwhile()

    def executemany(self, *_):
        pass


def worker(name, server):
    """The integration as one worker process holds it, with its own connection."""
    connection = Connection(server)
    api = Api(f'ce_api_first_sample_{name}')
    devices = types.SimpleNamespace(find_one=lambda *_: {'type': 'sensor'})
    api.stand_in('core.database', get_postgres=lambda: connection,
                 get_db=lambda: types.SimpleNamespace(devices=devices))
    api.stand_in('services.timescaledb_auto_schema', TimescaleDBAutoSchema=lambda _: None)
    integration = api.load('services.telemetry_timescale_integration').TelemetryTimescaleIntegration()

    def store():
        return integration.store_telemetry(name, datetime.datetime.now(datetime.timezone.utc), {'seq': 1}, {}, 'org')

    return store


@pytest.fixture(autouse=True)
def enabled(monkeypatch):
    monkeypatch.setenv('ENABLE_AUTO_TIMESCALE_SCHEMA', 'true')
    monkeypatch.setenv('ENABLE_DUAL_STORAGE', 'true')


def test_two_first_samples_at_the_same_moment_are_both_stored():
    server = Server()
    first, second = worker('first', server), worker('second', server)
    stored = []
    other = threading.Thread(target=lambda: stored.append(second()))

    def meanwhile():  # the other worker starts while this one is still creating the tables
        other.start()
        other.join(0.5)

    server.on_first_create = meanwhile
    assert first() is True
    other.join(10)
    assert stored == [True]
