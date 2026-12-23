# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""Whether a device is in service. Every route that takes a device's data asks here."""

import logging

logger = logging.getLogger(__name__)

# A device in one of these is out of service: nothing sent by it or for it is accepted.
_OUT_OF_SERVICE = frozenset((
    'revoked', 'blocked', 'suspended', 'disabled', 'inactive', 'maintenance', 'decommissioned', 'deleted'))
_IN_SERVICE = frozenset(('active', 'online', 'offline', 'registered'))

# the answer of a route that was asked to take data for such a device
NOT_ACTIVE = {'error': 'Device is not active', 'code': 'DEVICE_INACTIVE'}


def record_named(db, name):
    """The record of a device by its id, or by the id of its secure element
    (which the device may use in its MQTT topic in place of its own)."""
    found = db.devices.find_one({'device_id': name})
    if found:
        return found
    # a replaced board may have left its old record behind: the one in service counts
    rows = list(db.devices.find({'trustm_uid': {'$in': [name, name.lower(), name.upper()]}}))
    return next((row for row in rows if not device_out_of_service(row)), rows[0] if rows else None)


def device_out_of_service(device):
    """Is there no device, or one that was taken out of service?

    Only a status known to mean that refuses; any other is accepted and logged.
    """
    if not device:
        return True
    status = str(device.get('status') or '').strip().lower()
    if status in _OUT_OF_SERVICE:
        logger.warning("Device %s refused: status %s", device.get('device_id'), status)
        return True
    if status not in _IN_SERVICE:
        logger.warning("Device %s accepted with an unrecognised status %r", device.get('device_id'), status)
    return False
