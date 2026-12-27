# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors
"""Which receipts the time series already holds.

A hypertable cannot have a unique key without its time column, and
device_telemetry has a row for each value, so the receipts have a plain table of
their own. It is written in the transaction that writes the graph rows.
"""
import time

from .relay_ingest import RECEIPT_KEPT

_PRUNE_EVERY = 24 * 60 * 60
_pruned_at = None
_made = False


def prepare_receipts(conn):
    """Make the table and drop old records, in a transaction of its own.

    Call it before the transaction that writes readings: the schema lock taken in
    the middle of one, after rows of telemetry_generic are written, can deadlock
    with a worker that is making the tables."""
    global _made, _pruned_at
    due = _pruned_at is None or time.monotonic() - _pruned_at >= _PRUNE_EVERY
    if _made and not due:
        return
    try:
        with conn.cursor() as cursor:
            if not _made:  # for an installation made before the table existed
                cursor.execute("SELECT pg_advisory_xact_lock(hashtext('tesaiot.telemetry_schema'))")
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS telemetry_seq (
                        device_id TEXT NOT NULL,
                        log TEXT NOT NULL,
                        seq BIGINT NOT NULL,
                        time TIMESTAMPTZ NOT NULL,
                        PRIMARY KEY (device_id, log, seq)
                    );
                    CREATE INDEX IF NOT EXISTS idx_telemetry_seq_time ON telemetry_seq (time);
                """)
            if due:
                cursor.execute("DELETE FROM telemetry_seq WHERE time < now() - %s", (RECEIPT_KEPT,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    _made = True
    if due:
        _pruned_at = time.monotonic()


def take_receipt(cursor, receipt, timestamp):
    """True when (device, log, seq) is new, and is now recorded in this transaction."""
    cursor.execute(
        "INSERT INTO telemetry_seq (device_id, log, seq, time) VALUES (%s, %s, %s, %s) "
        "ON CONFLICT DO NOTHING RETURNING 1", (*receipt, timestamp))
    return cursor.fetchone() is not None


def receipt_recorded(receipt):
    """Whether the time series holds (device, log, seq). Raises when it cannot be asked."""
    from ..core.database import get_postgres
    conn = get_postgres()
    if not conn:
        raise RuntimeError('TimescaleDB not available')
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT to_regclass('telemetry_seq') IS NOT NULL")
            found = cursor.fetchone()[0]
            if found:
                cursor.execute("SELECT 1 FROM telemetry_seq WHERE device_id = %s AND log = %s AND seq = %s",
                               receipt)
                found = cursor.fetchone() is not None
        conn.commit()
        return found
    except Exception:
        conn.rollback()
        raise
