"""A device's registered public key: what is accepted, whether it still applies,
and how a private key is handed over once one is registered."""

import json
from datetime import datetime, timezone

CURVES = {'secp256r1': 'ECDSA-P256', 'secp384r1': 'ECDSA-P384'}


def parse_public_key(pem):
    """(type, algorithm) of a usable PEM public key; ValueError for anything else."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec, rsa

    try:
        key = serialization.load_pem_public_key(pem.encode('ascii'))
    except Exception:
        raise ValueError('Not a readable PEM public key') from None
    if isinstance(key, rsa.RSAPublicKey) and key.key_size in (2048, 3072, 4096):
        return 'RSA', 'RSA'
    if isinstance(key, ec.EllipticCurvePublicKey) and key.curve.name in CURVES:
        return 'EC', CURVES[key.curve.name]
    raise ValueError('Use RSA 2048, 3072 or 4096, or EC P-256 or P-384')


def parse_flag(value, default):
    """A yes/no from a JSON body; the string "false" means no."""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in ('true', 'false'):
        return value.strip().lower() == 'true'
    raise ValueError('Use true or false')


def _as_utc(moment):
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def parse_expiry(value, now=None):
    """The expiry as aware UTC, or None; a time without an offset is UTC."""
    if value in (None, ''):
        return None
    if not isinstance(value, str):
        raise ValueError('Expiration date must be in ISO format')
    try:
        moment = _as_utc(datetime.fromisoformat(value.replace('Z', '+00:00')))
    except ValueError:
        raise ValueError('Expiration date must be in ISO format') from None
    if moment <= (now or datetime.now(timezone.utc)):
        raise ValueError('Expiration date must be in the future')
    return moment.astimezone(timezone.utc)


def usable_public_key(device, now=None):
    """The device's registered PEM, or None when there is none or it has expired."""
    registered = device.get('device_public_key')
    if not isinstance(registered, dict) or not registered.get('key'):
        return None
    expires = registered.get('expires_at')
    if expires and _as_utc(expires) <= (now or datetime.now(timezone.utc)):
        return None
    return registered['key']


def private_key_delivery(device, private_key, requested, policy, encrypt):
    """(content, filename, encrypted) for a private key download.

    Encrypted when the request asks or the organization's policy requires it;
    LookupError then if the device has no usable public key, ValueError if the
    key cannot be used. ``encrypt`` is called with (private_key, public_key)
    and answers None when it cannot encrypt.
    """
    device_id = device.get('device_id')
    if not (requested or (policy or {}).get('one_time_encrypted_key_delivery') is True):
        return private_key, f'{device_id}.key', False
    public_key = usable_public_key(device)
    if not public_key:
        raise LookupError('Register a current device public key to download the private key encrypted')
    sealed = encrypt(private_key, public_key)
    if not sealed:
        raise ValueError('The registered public key cannot be used for this device type')
    payload = {'device_id': device_id, 'encryption_method': 'hybrid', **sealed}
    return json.dumps(payload, indent=2), f'{device_id}-private-key-encrypted.json', True
