# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""Rules for the names and types of devices registered through a gateway."""

import re
import unicodedata

MAX_DEVICE_NAME_LENGTH = 100

_ALLOWED_PUNCTUATION = frozenset("-_.():/ #'&,+°")


def validate_device_name(value) -> str:
    """Return the name trimmed, or raise ``ValueError`` saying why it is refused."""
    if not isinstance(value, str):
        raise ValueError('Device name must be a string')
    name = value.strip(' ')
    if not name:
        raise ValueError('Device name must not be empty')
    if len(name) > MAX_DEVICE_NAME_LENGTH:
        raise ValueError(f'Device name must be at most {MAX_DEVICE_NAME_LENGTH} characters')
    for char in name:
        if char in _ALLOWED_PUNCTUATION:
            continue
        # L: letters, M: combining marks (Thai vowels and tone marks), N: digits and numerals
        if unicodedata.category(char)[0] in 'LMN':
            continue
        raise ValueError("Device name may contain only letters, digits, spaces and - _ . ( ) : / # ' & , + °")
    return name


_BLE_MAC = re.compile(r'^[0-9A-Fa-f]{2}(?:[:-]?[0-9A-Fa-f]{2}){5}$')
_DEVICE_TYPE = re.compile(r'^[A-Za-z0-9_.-]{1,50}$')

DEFAULT_GATEWAY_MAX_CHILD_DEVICES = 500


def validate_ble_mac(value) -> str:
    """Return a BLE address in any of the usual spellings, or raise ``ValueError``."""
    if not isinstance(value, str) or not _BLE_MAC.fullmatch(value):
        raise ValueError('BLE MAC address is not valid')
    return value


def validate_device_type(value) -> str:
    """Return a device type that is a plain token, or raise ``ValueError``."""
    if not isinstance(value, str) or not _DEVICE_TYPE.fullmatch(value):
        raise ValueError('Device type may contain only letters, digits and _ . - (at most 50)')
    return value


def gateway_child_limit() -> int:
    """How many child devices one gateway may hold (``GATEWAY_MAX_CHILD_DEVICES``, default 500)."""
    import os
    try:
        limit = int(os.environ.get('GATEWAY_MAX_CHILD_DEVICES', ''))
    except ValueError:
        return DEFAULT_GATEWAY_MAX_CHILD_DEVICES
    return limit if limit > 0 else DEFAULT_GATEWAY_MAX_CHILD_DEVICES
