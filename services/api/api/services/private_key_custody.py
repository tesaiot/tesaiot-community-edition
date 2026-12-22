# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""Recording and reading the private key of a device certificate."""

import logging

logger = logging.getLogger(__name__)


def _vault_store():
    from .vault_private_key_storage_service import vault_private_key_storage_service
    return vault_private_key_storage_service


def key_fields(device, private_key_pem, algorithm=None, key_store=None):
    """The ``$set`` and ``$unset`` parts of the device update that records a new key."""
    if not private_key_pem:
        return {}, {}
    device_id = device.get('device_id') or str(device.get('_id'))
    try:
        store = key_store or _vault_store()
        store.store_private_key(
            device_id=device_id,
            private_key_pem=private_key_pem,
            organization_id=device.get('organization_id'),
            algorithm=algorithm,
            metadata={'issued_via': 'certificate_service'},
        )
    except Exception as error:
        logger.warning("Private key of device %s kept in its row: Vault did not take it (%s)",
                       device_id, type(error).__name__)
        return {'private_key': private_key_pem}, {}
    return {'private_key_in_vault': True}, {'private_key': ''}


def read_key(device, requester=None, key_store=None):
    """The PEM of the device's private key; None when there is none."""
    if device.get('private_key'):
        return device['private_key']
    device_id = device.get('device_id') or str(device.get('_id'))
    try:
        store = key_store or _vault_store()
        held = store.retrieve_private_key(device_id=device_id, organization_id=device.get('organization_id'),
                                          requester=requester)
    except Exception as error:
        logger.warning("Private key of device %s could not be read from Vault (%s)", device_id, type(error).__name__)
        return None
    return (held or {}).get('private_key_pem')


def key_fits_certificate(private_key_pem, certificate_pem):
    """False only when both can be read and the key is not the certificate's."""
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import serialization
        key = serialization.load_pem_private_key(private_key_pem.encode('utf-8'), password=None)
        certificate = x509.load_pem_x509_certificate(certificate_pem.encode('utf-8'))
    except Exception:
        return True   # nothing to compare (an encrypted key, another format)
    form = (serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return key.public_key().public_bytes(*form) == certificate.public_key().public_bytes(*form)


KEY_MISMATCH = {'error': 'The private key on record does not belong to the current certificate. '
                         'Issue a new certificate for the device.', 'code': 'PRIVATE_KEY_MISMATCH'}


def has_key(device, key_store=None):
    """True when the device has a private key, in its row or in Vault."""
    if device.get('private_key') or device.get('private_key_in_vault'):
        return True
    try:
        store = key_store or _vault_store()
        return bool(store.key_exists(device.get('device_id') or str(device.get('_id')),
                                     device.get('organization_id')))
    except Exception:
        return False
