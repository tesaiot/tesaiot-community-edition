# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors
"""Store the readings the MQTT bridge sends in batches.

The rules are those of POST /api/v1/telemetry, applied to each reading; the
writes are grouped. A reading is reported "stored" only once it is written, and
the bridge acknowledges it to the broker only then. When a database is
unavailable this raises, the bridge keeps the readings and sends them again.

Two things make a reading a repeat, and only a repeat is not written twice:

- the bridge sends it again: the same ``key``, which it gives to one received
  message only, with ``redelivery``;
- the broker delivers it again (``dup``), after the bridge restarted: the same
  ``delivery`` (topic, packet id and payload) as a row of the last two hours,
  which is as long as the broker keeps a session.

A retained message (``retained``) is the broker handing over, whenever the bridge
subscribes, what a device sent earlier. It is stored only when it adds something:
not when the last row of that device and topic holds the same values and the
reading is not newer. One that differs is stored (the device sent it while the
bridge was down); a message that is not retained is never compared.

A reading may carry a receipt, {"log": "a3f9c1", "seq": 1042}: the device kept it
and sends it until told it is stored. (registry device id, log, seq) names it for
good, whatever the MQTT message was. "ack" in a result is what to tell the device;
a result without it means "say nothing", and the device sends the reading again.
MongoDB is written first, then the time series with its own record of receipts in
one transaction, so a stop in between is completed by the next sending.

Flask-free: the route passes in what it needs.
"""
from datetime import datetime, timedelta, timezone

import logging
import re
import time

import bson
from pymongo.errors import BulkWriteError, OperationFailure

logger = logging.getLogger(__name__)
SESSION = timedelta(hours=2)
_DUPLICATE_KEY = 11000
_index_ready = False
_LOG_NAME = re.compile(r'[A-Za-z0-9_-]{1,64}')
MAX_SEQ = 2 ** 53
# How long the time series keeps its record of a receipt; the graph rows are kept as long.
RECEIPT_KEPT = timedelta(days=90)
_bad_receipt_logged = {}


def parse_receipt(value):
    """(log, seq), or None when the receipt is not in the agreed form."""
    if not isinstance(value, dict):
        return None
    log, seq = value.get('log'), value.get('seq')
    if not isinstance(log, str) or not _LOG_NAME.fullmatch(log):
        return None
    if type(seq) is not int or not 0 <= seq <= MAX_SEQ:
        return None
    return log, seq


def _log_bad_receipt(device_id):
    """Once a minute for each device: a faulty device must not fill the log."""
    now = time.monotonic()
    if now - _bad_receipt_logged.get(device_id, -60) < 60:
        return
    if len(_bad_receipt_logged) >= 1000:
        _bad_receipt_logged.clear()
    _bad_receipt_logged[device_id] = now
    logger.warning(f"Reading of {str(device_id)[:64]} not stored: its receipt is not in the agreed form")


def ensure_indexes(db):
    """Also made by ``make init-db``, with the same options."""
    try:
        db.telemetry.create_index('relay_key', unique=True,
                                  partialFilterExpression={'relay_key': {'$exists': True}})
        db.telemetry.create_index('relay_delivery', sparse=True)
        db.telemetry.create_index('receipt_key', unique=True,
                                  partialFilterExpression={'receipt_key': {'$exists': True}})
    except OperationFailure as error:  # readings are still stored without them
        logger.warning(f"Telemetry indexes not made: {error}")


def settle(db, deliveries):
    """The broker has the bridge's acknowledgement for these: it will not deliver them again,
    so a later reading with the same topic, packet id and payload is a new one."""
    names = [name for name in deliveries if isinstance(name, str)]
    if names:
        db.telemetry.update_many({'relay_delivery': {'$in': names}}, {'$unset': {'relay_delivery': ''}})


def _milliseconds(moment):
    """MongoDB keeps milliseconds, so a repeat can be matched by time only at that precision."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.replace(microsecond=moment.microsecond // 1000 * 1000)


def _receipt_key(receipt):
    """One string for (device, log, seq); log and seq cannot hold the separator."""
    return '|'.join(str(part) for part in receipt)


def _document(reading):
    document = {
        'device_id': reading['device_id'],
        'timestamp': reading['timestamp'],
        'data': reading['data'],
        'metadata': reading['metadata'],
        'organization_id': reading['organization_id'],
        'source': 'api_v1_telemetry',
        'created_at': datetime.utcnow(),
        'relay_key': reading['key'],
    }
    if reading['delivery']:
        document['relay_delivery'] = reading['delivery']
    if reading.get('topic'):
        document['relay_topic'] = reading['topic']
    if reading.get('receipt'):
        document['receipt_key'] = _receipt_key(reading['receipt'])
    return document


# Longest wait for the look-up below, in milliseconds. A look-up that has to walk past
# a million rows of another topic takes about two seconds; a normal one takes about
# two milliseconds (measured, MongoDB 8.0, one device, 1,000,000 rows).
LOOKUP_MS = 50


def _repeat_of_retained(db, reading):
    """True when this retained reading adds nothing to what is stored.

    It adds nothing when the device's own time names a row that holds the same values,
    or when the last row of that device and topic holds the same values and this is not
    newer. Rows made before the topic was kept carry none: they count for every topic.
    When the look-up fails or takes too long the reading is stored, as it was before."""
    try:
        if reading.get('device_time') and db.telemetry.find_one(
                {'device_id': reading['device_id'], 'timestamp': reading['timestamp'], 'data': reading['data']},
                max_time_ms=LOOKUP_MS) is not None:
            return True
        query = {'device_id': reading['device_id']}
        if reading.get('topic'):
            query['$or'] = [{'relay_topic': reading['topic']}, {'relay_topic': {'$exists': False}}]
        # the order of the (device_id, timestamp) index: another order sorts every row of the device
        last = db.telemetry.find_one(query, sort=[('timestamp', -1)], max_time_ms=LOOKUP_MS)
        if last is None or last.get('data') != reading['data']:
            return False
        if reading.get('device_time') and _milliseconds(last['timestamp']) < reading['timestamp']:
            return False  # the device says it is newer
        return True
    except Exception as error:
        logger.warning(f"Retained reading of {reading['device_id']} stored without the check: {error}")
        return False


def _earlier(db, readings):
    """The stored row of each reading that is a repeat, by its index."""
    plain = [r for r in readings if not r['receipt']]
    keys = [r['key'] for r in plain if r['redelivery']]
    deliveries = [r['delivery'] for r in plain if r['dup'] and r['delivery']]
    receipts = [_receipt_key(r['receipt']) for r in readings if r['receipt']]
    by_key, by_delivery, by_receipt = {}, {}, {}
    if receipts:
        for row in db.telemetry.find({'receipt_key': {'$in': receipts}}):
            by_receipt[row['receipt_key']] = row
    if keys:
        for row in db.telemetry.find({'relay_key': {'$in': keys}}):
            by_key[row['relay_key']] = row
    if deliveries:
        for row in db.telemetry.find({'relay_delivery': {'$in': deliveries},
                                      'created_at': {'$gte': datetime.utcnow() - SESSION}}):
            by_delivery[row['relay_delivery']] = row
    found = {}
    for reading in readings:
        if reading['receipt']:  # the receipt alone says whether it is a repeat
            row = by_receipt.get(_receipt_key(reading['receipt']))
        else:
            row = by_key.get(reading['key']) if reading['redelivery'] else None
            if row is None and reading['dup']:
                row = by_delivery.get(reading['delivery'])
        if row is not None:
            found[reading['index']] = row
    return found


def _ack(reading):
    return {'log': reading['receipt'][1], 'seq': reading['receipt'][2]}


def store(db, messages, validate, may_send, series_form, write_series,
          drop_telemetry_read_cache, on_new, out_of_service=None, judge_time=None,
          receipt_recorded=None):
    """Store a batch.

    ``messages``: [{"key", "delivery", "redelivery", "dup", "body"}]
    ``validate(body)``: (ok, error, reading), as validate_telemetry_data
    ``may_send(device)``: whether the sender may write for this device
    ``out_of_service(device)``: whether a registered device takes no readings now
    ``series_form(reading)``: (data, metadata) as the time-series store takes them
    ``write_series(rows)``: "written", "present" or "failed" for each row
    ``drop_telemetry_read_cache(device_id)``: forget what the read routes cached
    ``on_new(readings)``: the readings this call added, once they are stored
    ``judge_time(body)``: None, "too_old" or "bad_time", for a reading with a receipt
    ``receipt_recorded((device, log, seq))``: whether the time series holds it already

    Returns one {"status": "stored" | "rejected"} for each message, in order.
    """
    global _index_ready
    results = [None] * len(messages)
    readings = []
    unread = []  # with a receipt and no usable values: answered once the sender is checked

    def reject(index, error, ack=None):
        results[index] = {'status': 'rejected', 'error': error}
        if ack:
            results[index]['ack'] = ack

    def refuse(index, receipt, why):
        """Tell the device this reading will not be taken."""
        if receipt:
            reject(index, why, {'log': receipt[-2], 'seq': receipt[-1], 'why': why})
        else:
            reject(index, 'bad_receipt', {'why': 'bad_receipt'})

    for index, message in enumerate(messages):
        try:
            key, body = str(message['key']), message['body']
            ok, error, reading = validate(body)
        except (KeyError, TypeError):
            reject(index, 'Invalid message')
            continue
        receipt = None  # none sent; False: sent but not in the agreed form
        if isinstance(body, dict) and 'receipt' in body:
            receipt = parse_receipt(body['receipt']) or False
            if not receipt:
                _log_bad_receipt(body.get('device_id'))
        if not ok:
            reject(index, error)
            if receipt is not None and isinstance(body.get('device_id'), str):
                unread.append((index, receipt, error, body['device_id']))
            continue
        reading['receipt'] = receipt
        delivery = message.get('delivery')
        topic = message.get('topic')
        reading.update(index=index, key=key, delivery=str(delivery) if delivery else None,
                       redelivery=bool(message.get('redelivery')), dup=bool(message.get('dup')),
                       topic=topic if isinstance(topic, str) and topic else None,
                       retained=bool(message.get('retained')),
                       device_time=body.get('device_timestamp') is not None,
                       timestamp=_milliseconds(reading['timestamp']))
        readings.append(reading)

    names = sorted({reading['device_id'] for reading in readings} | {name for *_, name in unread})
    devices = {}
    for device in db.devices.find({'device_id': {'$in': names}}):
        devices.setdefault(device['device_id'], device)
    # a device may name itself by the id of its secure element
    others = [name for name in names if name not in devices]
    if others:
        spellings = sorted({form for name in others for form in (name, name.lower(), name.upper())})
        chips = {}
        for device in db.devices.find({'trustm_uid': {'$in': spellings}}):
            chip = str(device['trustm_uid']).lower()
            # a replaced board may have left its old record behind: the one in service counts
            if chip not in chips or (out_of_service and out_of_service(chips[chip])):
                chips[chip] = device
        devices.update({name: chips[name.lower()] for name in others if name.lower() in chips})

    for index, receipt, error, name in unread:
        device = devices.get(name)
        if may_send(device) and not (out_of_service and device and out_of_service(device)):
            refuse(index, (device['device_id'],) + receipt if receipt and device else receipt, 'bad_data')
            results[index]['error'] = error

    allowed = []
    for reading in readings:
        device = devices.get(reading['device_id'])
        if not may_send(device):
            reject(reading['index'], 'Device not found')
            continue
        if out_of_service and device and out_of_service(device):
            reject(reading['index'], 'Device is not active')
            continue
        if reading['receipt'] is False:
            refuse(reading['index'], False, 'bad_receipt')
            continue
        if reading['receipt']:  # the registry's id, whatever name the device used
            reading['receipt'] = (device['device_id'],) + reading['receipt']
        reading['device'] = device
        reading['organization_id'] = device.get('organization_id') if device else None
        # one reading the database cannot hold must not stop the others
        try:
            reading['series'] = series_form(reading)
            bson.encode(_document(reading))
        except Exception:
            if reading['receipt']:
                refuse(reading['index'], reading['receipt'], 'bad_data')
            else:
                reject(reading['index'], 'The reading holds a value that cannot be stored')
            continue
        allowed.append(reading)

    if not _index_ready:
        ensure_indexes(db)
        _index_ready = True

    earlier = _earlier(db, allowed)
    new, skipped, taking, refused = [], [], {}, set()
    for reading in allowed:
        row = earlier.get(reading['index'])
        receipt_key = _receipt_key(reading['receipt']) if reading['receipt'] else None
        if row is None and receipt_key:
            first = taking.get(receipt_key)  # the same reading twice in this batch
            if first:
                row = _document(first)
            else:
                why = judge_time(messages[reading['index']]['body']) if judge_time else None
                recorded = False
                if why == 'too_old' and receipt_recorded:
                    try:
                        recorded = receipt_recorded(reading['receipt'])
                    except Exception as error:  # this one waits; the others go on
                        logger.warning(f"Cannot look up a receipt of {reading['device_id']}: {error}")
                        refused.add(reading['index'])
                        reject(reading['index'], 'The record of receipts cannot be asked')
                        continue
                if recorded:
                    # MongoDB may have let its row go; the record of receipts says it was stored
                    refused.add(reading['index'])
                    results[reading['index']] = {'status': 'stored', 'ack': _ack(reading)}
                    continue
                if why:  # asked only now: a reading already stored stays stored
                    refused.add(reading['index'])
                    refuse(reading['index'], reading['receipt'], why)
                    continue
        reading['kept'] = row is not None
        if receipt_key:
            if row is None:
                taking[receipt_key] = reading
                new.append(reading)
            else:  # both stores get what was stored first
                reading['timestamp'] = _milliseconds(row['timestamp'])
                reading['data'], reading['metadata'] = row['data'], row['metadata']
                reading['series'] = series_form(reading)
        elif row is None and reading['retained'] and _repeat_of_retained(db, reading):
            skipped.append(reading)  # answered as stored: the broker must not send it again
        elif row is None:
            new.append(reading)
        else:  # keep the time it was first stored with
            reading['timestamp'] = _milliseconds(row['timestamp'])

    if new:
        try:
            db.telemetry.insert_many([_document(reading) for reading in new], ordered=False)
        except BulkWriteError as error:
            failures = error.details.get('writeErrors', [])
            if any(failure.get('code') != _DUPLICATE_KEY for failure in failures):
                raise
            for failure in failures:  # another request of the same reading got there first
                new[failure['index']]['kept'] = True
            taken = [reading for reading in new if reading['kept']]
            first = {row['relay_key']: row for row in db.telemetry.find(
                {'relay_key': {'$in': [reading['key'] for reading in taken]}})}
            receipts = [_receipt_key(reading['receipt']) for reading in taken if reading['receipt']]
            same = {row['receipt_key']: row for row in db.telemetry.find(
                {'receipt_key': {'$in': receipts}})} if receipts else {}
            for reading in taken:  # the time it was first stored with, so it is found again
                if reading['receipt']:
                    row = same.get(_receipt_key(reading['receipt']))
                    if row is not None:
                        reading['timestamp'] = _milliseconds(row['timestamp'])
                        reading['data'], reading['metadata'] = row['data'], row['metadata']
                        reading['series'] = series_form(reading)
                elif reading['key'] in first:
                    reading['timestamp'] = _milliseconds(first[reading['key']]['timestamp'])
            new = [reading for reading in new if not reading['kept']]
    if new:
        # after the rows are stored, as for a single reading
        for name in sorted({reading['device_id'] for reading in new}):
            drop_telemetry_read_cache(name)
        # a reading with a receipt may still turn out unstorable: its records wait for that
        plain = [reading for reading in new if not reading['receipt']]
        if plain:
            on_new(plain)

    left_out = {reading['index'] for reading in skipped} | refused
    # older than the record of receipts is kept: its graph rows are gone as well
    oldest = datetime.now(timezone.utc) - RECEIPT_KEPT
    expired = {reading['index'] for reading in allowed
               if reading['receipt'] and reading['index'] not in left_out and reading['timestamp'] < oldest}
    for reading in allowed:
        if reading['index'] in expired:
            results[reading['index']] = {'status': 'stored', 'ack': _ack(reading)}
    left_out |= expired
    allowed = [reading for reading in allowed if reading['index'] not in left_out]
    rows = []
    for reading in allowed:
        data, metadata = reading['series']
        device = reading['device']
        rows.append({
            'device_id': reading['device_id'],
            'device_type': device.get('type', 'sensor') if device else None,
            'timestamp': reading['timestamp'],
            'data': data,
            'metadata': metadata,
            'organization_id': reading['organization_id'],
            'check': reading['kept'],
            'receipt': reading['receipt'],
        })
    held = [reading for reading in new if reading['receipt']]
    try:
        outcomes = write_series(rows) if rows else []
    except Exception:
        if held:  # their rows are in MongoDB, and the next sending finds them there
            on_new(held)
        raise

    for reading in skipped:
        results[reading['index']] = {'status': 'stored', 'skipped': 'retained message already stored'}
    unstorable = [reading for reading, outcome in zip(allowed, outcomes) if outcome == 'unstorable']
    if unstorable:  # refused means kept nowhere
        gone = {_receipt_key(r['receipt']) for r in unstorable}
        kept = [reading for reading in held if _receipt_key(reading['receipt']) not in gone]
        if kept:  # before the removal: if that fails, these are not new the next time
            on_new(kept)
        held = []
        db.telemetry.delete_many({'receipt_key': {'$in': list(gone)}})
        for name in sorted({r['device_id'] for r in unstorable}):
            drop_telemetry_read_cache(name)
    if held:
        on_new(held)
    for reading, outcome in zip(allowed, outcomes):
        if outcome == 'unstorable':
            refuse(reading['index'], reading['receipt'], 'bad_data')
            continue
        results[reading['index']] = {'status': 'stored'}
        if outcome == 'failed':
            results[reading['index']]['warning'] = 'timeseries_write_failed'
        elif reading['receipt']:  # stored everywhere it is kept
            results[reading['index']]['ack'] = _ack(reading)
    return results
