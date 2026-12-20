# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors
"""Store the readings the MQTT bridge sends in batches.

The rules are those of POST /api/v1/telemetry, applied to each reading; the
writes are grouped. A reading is reported "stored" only once it is written, and
the bridge acknowledges it to the broker only then. When a store is unavailable
this raises, the bridge keeps the readings and sends them again.

A repeat (the broker delivers again, or the bridge sends again) carries the same
``key`` and ``redelivery``; what is already written is not written twice. Two
readings with the same values that are not repeats are both kept.

Flask-free: the route passes in what it needs.
"""
from datetime import datetime, timezone

from pymongo.errors import BulkWriteError

_index_ready = False


def _milliseconds(moment):
    """MongoDB keeps milliseconds, so a repeat can be matched by time only at that precision."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.replace(microsecond=moment.microsecond // 1000 * 1000)


def store(db, messages, validate, may_send, series_form, write_series, drop_telemetry_read_cache):
    """Store a batch.

    ``messages``: [{"key": str, "redelivery": bool, "body": dict}]
    ``validate(body)``: (ok, error, reading), as validate_telemetry_data
    ``may_send(device)``: whether the sender may write for this device
    ``series_form(reading)``: (data, metadata) as the time-series store takes them
    ``write_series(rows)``: "written", "present" or "failed" for each row
    ``drop_telemetry_read_cache(device_id)``: forget what the read routes cached

    Returns (results, added): one {"status": "stored" | "rejected"} per message,
    in order, and the readings this call added.
    """
    global _index_ready
    results = [None] * len(messages)
    readings = []

    def reject(index, error):
        results[index] = {'status': 'rejected', 'error': error}

    for index, message in enumerate(messages):
        try:
            key, body = str(message['key']), message['body']
            ok, error, reading = validate(body)
        except (KeyError, TypeError):
            reject(index, 'Invalid message')
            continue
        if not ok:
            reject(index, error)
            continue
        reading.update(index=index, key=key, redelivery=bool(message.get('redelivery')),
                       timestamp=_milliseconds(reading['timestamp']))
        readings.append(reading)

    names = sorted({reading['device_id'] for reading in readings})
    devices = {}
    for device in db.devices.find({'device_id': {'$in': names}}):
        devices.setdefault(device['device_id'], device)

    allowed = []
    for reading in readings:
        device = devices.get(reading['device_id'])
        if not may_send(device):
            reject(reading['index'], 'Device not found')
            continue
        reading['device'] = device
        reading['organization_id'] = device.get('organization_id') if device else None
        allowed.append(reading)

    if not _index_ready:
        db.telemetry.create_index('relay_key', sparse=True)
        _index_ready = True

    repeats = [reading['key'] for reading in allowed if reading['redelivery']]
    earlier = {}
    if repeats:
        for document in db.telemetry.find({'relay_key': {'$in': repeats}}):
            earlier[document['relay_key']] = document

    new = []
    for reading in allowed:
        found = earlier.get(reading['key'])
        reading['kept'] = found is not None
        if found is None:
            new.append(reading)
        else:  # keep the time it was first stored with
            reading['timestamp'] = _milliseconds(found['timestamp'])

    refused = set()
    if new:
        try:
            db.telemetry.insert_many([{
                'device_id': reading['device_id'],
                'timestamp': reading['timestamp'],
                'data': reading['data'],
                'metadata': reading['metadata'],
                'organization_id': reading['organization_id'],
                'source': 'api_v1_telemetry',
                'created_at': datetime.utcnow(),
                'relay_key': reading['key'],
            } for reading in new], ordered=False)
        except BulkWriteError as error:
            for failure in error.details.get('writeErrors', []):
                reading = new[failure['index']]
                refused.add(reading['index'])
                reject(reading['index'], 'Could not be stored')
        # after the rows are stored, as for a single reading
        for name in sorted({reading['device_id'] for reading in new}):
            drop_telemetry_read_cache(name)

    accepted = [reading for reading in allowed if reading['index'] not in refused]
    rows = []
    for reading in accepted:
        data, metadata = series_form(reading)
        device = reading['device']
        rows.append({
            'device_id': reading['device_id'],
            'device_type': device.get('type', 'sensor') if device else None,
            'timestamp': reading['timestamp'],
            'data': data,
            'metadata': metadata,
            'organization_id': reading['organization_id'],
            'check': reading['kept'],
        })
    outcomes = write_series(rows) if rows else []

    added = []
    for reading, outcome in zip(accepted, outcomes):
        results[reading['index']] = {'status': 'stored'}
        if outcome == 'failed':
            results[reading['index']]['warning'] = 'timeseries_write_failed'
        if outcome != 'present':
            added.append(reading)
    return results, added
