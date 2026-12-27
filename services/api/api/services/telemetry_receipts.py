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


def take_receipt(cursor, receipt, timestamp):
    """True when (device, log, seq) is new, and is now recorded in this transaction."""
    global _pruned_at
    # the table is made here too, for an installation made before it existed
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
    if _pruned_at is None or time.monotonic() - _pruned_at >= _PRUNE_EVERY:
        cursor.execute("DELETE FROM telemetry_seq WHERE time < now() - %s", (RECEIPT_KEPT,))
        _pruned_at = time.monotonic()
    cursor.execute(
        "INSERT INTO telemetry_seq (device_id, log, seq, time) VALUES (%s, %s, %s, %s) "
        "ON CONFLICT DO NOTHING RETURNING 1", (*receipt, timestamp))
    return cursor.fetchone() is not None
