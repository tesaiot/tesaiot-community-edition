# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""Bring stored credential records to the current format at start-up.

Can be run again at any time. Secret values are never logged.
"""

import hashlib
import logging
from datetime import datetime

logger = logging.getLogger(__name__)

PASSWORD_FIELDS = ('mqtt_password', 'authentication.mqtt_password')
API_KEY_FIELDS = ('api_key', 'https_api_key', 'authentication.api_key')
KEY_FIELD = 'private_key'
FIELDS = PASSWORD_FIELDS + API_KEY_FIELDS + (KEY_FIELD,)


def _value(row, dotted):
    for part in dotted.split('.'):
        if not isinstance(row, dict) or part not in row:
            return False, None
        row = row[part]
    return True, row


def _hash_password(password):
    """(hash, algorithm), made as services/device_service._migrate_password_to_hash makes it."""
    try:
        import os
        import sys
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))))
        from security.security_utils import SecurityUtils
        return SecurityUtils.hash_password(password), 'argon2id'
    except Exception:
        import bcrypt
        return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt(rounds=12)).decode('utf-8'), 'bcrypt'


def _key_store():
    from ..services.vault_private_key_storage_service import vault_private_key_storage_service
    return vault_private_key_storage_service


def _covered(keys, db, device_id, row, key):
    """Where a hash that the sign-in would verify this key with is: 'record', 'row' or None."""
    # core.auth takes, per device, the first active record with the key's prefix
    record = db.device_auth.find_one(
        {'device_id': device_id, 'api_key_prefix': keys.extract_prefix(key), 'is_active': True})
    if record and record.get('api_key_hash') and keys.verify_api_key(key, record['api_key_hash']):
        return 'record'
    if row.get('api_key_hash') and keys.verify_api_key(key, row['api_key_hash']):
        return 'row'
    return None


def _scrub_row(db, row, key_store, counts):
    from ..services.api_key_security_service import APIKeySecurityService as keys

    device_id = row.get('device_id')
    sets, unsets = {}, {}

    # 1) passwords
    clear = []
    for name in PASSWORD_FIELDS:
        present, value = _value(row, name)
        if present:
            unsets[name] = ''
            if isinstance(value, str) and value:
                clear.append(value)
    if clear and not row.get('password_hash'):
        password_hash, algorithm = _hash_password(clear[0])
        sets.update(password_hash=password_hash, password_algorithm=algorithm,
                    password_migrated=True, password_migrated_at=datetime.utcnow())
        counts['passwords_hashed'] += 1

    # 2) API keys
    for name in API_KEY_FIELDS:
        present, value = _value(row, name)
        if not present:
            continue
        if not (isinstance(value, str) and value):
            unsets[name] = ''
            continue
        current = {**row, **sets}
        held = _covered(keys, db, device_id, current, value)
        if held == 'row' and current.get('api_key_prefix') != keys.extract_prefix(value):
            sets['api_key_prefix'] = keys.extract_prefix(value)   # the sign-in finds a row's hash by this
        if held is None:
            if 'api_key_hash' in sets:
                # the row holds one hash and it is used; this key keeps its field
                counts['keys_kept'] += 1
                continue
            sets.update(api_key_hash=keys.hash_api_key(value), api_key_prefix=keys.extract_prefix(value),
                        api_key_migrated_at=datetime.utcnow())
            counts['api_keys_hashed'] += 1
        unsets[name] = ''

    # 3) private keys
    present, pem = _value(row, KEY_FIELD)
    if present:
        if not (isinstance(pem, str) and pem):
            unsets[KEY_FIELD] = ''
        else:
            try:
                held = key_store.retrieve_private_key(device_id=device_id, organization_id=row.get('organization_id'))
                held_pem = (held or {}).get('private_key_pem')
                if held_pem is None:
                    key_store.store_private_key(
                        device_id=device_id, private_key_pem=pem, organization_id=row.get('organization_id'),
                        metadata={'issued_via': 'migration'})
                    held = key_store.retrieve_private_key(device_id=device_id, organization_id=row.get('organization_id'))
                    held_pem = (held or {}).get('private_key_pem')
                    counts['keys_moved'] += 1
                if held_pem == pem:
                    unsets[KEY_FIELD] = ''
                    sets['private_key_in_vault'] = True
                else:
                    counts['keys_kept'] += 1
            except Exception as error:
                counts['keys_kept'] += 1
                logger.warning("Private key of device %s stays in its row: Vault not usable (%s)",
                               device_id, type(error).__name__)

    if not unsets:
        return
    update = {'$unset': unsets}
    if sets:
        update['$set'] = sets
    db.devices.update_one({'_id': row['_id']}, update)
    counts['rows_changed'] += 1


def _scrub_consumer_record(db, record, key_store, counts):
    from ..services.api_key_security_service import APIKeySecurityService as keys

    value = record.get('api_key')
    update = {'$unset': {'api_key': ''}}
    if isinstance(value, str) and value:
        held, sets = record.get('api_key_hash'), {}
        if not held:
            held = keys.hash_api_key(value)
            sets['api_key_hash'] = held
        if keys.verify_api_key(value, held):
            if record.get('api_key_prefix') != keys.extract_prefix(value):
                sets['api_key_prefix'] = keys.extract_prefix(value)
        else:
            device_id = record.get('device_id')
            row = db.devices.find_one({'device_id': device_id}) or {}
            if not _covered(keys, db, device_id, row, value):
                counts['keys_kept'] += 1
                return
        if sets:
            update['$set'] = sets
            counts['api_keys_hashed'] += 'api_key_hash' in sets
    db.device_auth.update_one({'_id': record['_id']}, update)
    counts['records_changed'] += 1


def _scrub_key_record(db, record, key_store, counts):
    value = record.get('key')
    update = {'$unset': {'key': ''}}
    if isinstance(value, str) and value:
        digest = hashlib.sha256(value.encode('utf-8')).hexdigest()   # what core.auth looks up
        held = record.get('key_hash')
        if not held:
            update['$set'] = {'key_hash': digest}
            counts['api_keys_hashed'] += 1
        elif held != digest and record.get('status') == 'active':
            counts['keys_kept'] += 1   # nothing to change here
            return
    db.api_keys.update_one({'_id': record['_id']}, update)
    counts['records_changed'] += 1


def _scrub_certificate_record(db, record, key_store, counts):
    pem = record.get('private_key_pem')
    if isinstance(pem, str) and pem:
        device_id = record.get('device_id')
        device = db.devices.find_one({'device_id': device_id}) if device_id else None
        # downloads look in Vault under the device's organisation
        where = dict(device_id=device_id,
                     organization_id=(device or {}).get('organization_id') or record.get('organization_id'))
        if not device_id:
            counts['keys_kept'] += 1
            return
        store = key_store or _key_store()
        held_pem = (store.retrieve_private_key(**where) or {}).get('private_key_pem')
        if held_pem is None and not (device or {}).get(KEY_FIELD):
            latest = db.device_certificates.find_one({'device_id': device_id}, sort=[('issued_at', -1)])
            if latest and latest.get('_id') == record.get('_id'):
                store.store_private_key(private_key_pem=pem, metadata={'issued_via': 'migration'}, **where)
                held_pem = (store.retrieve_private_key(**where) or {}).get('private_key_pem')
                counts['keys_moved'] += 1
        if held_pem != pem:
            counts['keys_kept'] += 1
            return
        if device and not device.get('private_key_in_vault'):
            db.devices.update_one({'_id': device['_id']}, {'$set': {'private_key_in_vault': True}})
    db.device_certificates.update_one({'_id': record['_id']}, {'$unset': {'private_key_pem': ''}})
    counts['records_changed'] += 1


RECORD_SWEEPS = (
    ('device_auth', 'api_key', _scrub_consumer_record),
    ('api_keys', 'key', _scrub_key_record),
    ('device_certificates', 'private_key_pem', _scrub_certificate_record),
)


def scrub_device_secrets(db, key_store=None):
    """Go over the device rows and the records beside them once. Returns the counts of what was changed."""
    counts = dict(rows_changed=0, records_changed=0, passwords_hashed=0, api_keys_hashed=0,
                  keys_moved=0, keys_kept=0)
    try:
        rows = db.devices.find({'$or': [{name: {'$exists': True}} for name in FIELDS]})
        for row in rows:
            try:
                _scrub_row(db, row, key_store or _key_store(), counts)
            except Exception as error:
                logger.error("Device %s: credentials not migrated (%s)", row.get('device_id'), type(error).__name__)
    except Exception as error:
        logger.error("Device rows not migrated (%s)", type(error).__name__)
    # after the rows: a row's key is judged by the records as the sign-in saw them
    for collection, field, scrub in RECORD_SWEEPS:
        try:
            for record in getattr(db, collection).find({field: {'$exists': True}}):
                try:
                    scrub(db, record, key_store, counts)
                except Exception as error:
                    # the type alone: a database error's text can quote the document
                    logger.error("%s record %s not migrated (%s)", collection, record.get('_id'), type(error).__name__)
        except Exception as error:
            logger.error("%s not migrated (%s)", collection, type(error).__name__)
    if any(counts.values()):
        logger.info("Stored credentials migrated: %s", counts)
    return counts
