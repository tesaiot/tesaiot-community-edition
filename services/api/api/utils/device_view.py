# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""The fields of a device that a read or an update answers with."""

# The fields the device list shows (see format_device in services/device_service.py)
# and the ones the detail page and its tabs read besides.
SHOWN = frozenset({
    # identity
    '_id', 'id', 'uuid', 'device_id', 'name', 'type', 'status', 'description', 'tags',
    'organization_id', 'organization', 'location', 'location_details', 'metadata',
    'manufacturer', 'model', 'protocol', 'network_type', 'firmware_version',
    'created_at', 'updated_at', 'created_by', 'owner_email', 'owner_id', 'status_updated_at',
    'auto_registered', 'auto_registration_timestamp', 'auto_registration_user',
    # activity
    'last_seen', 'last_telemetry', 'last_activity', 'last_connected', 'connection_status',
    'telemetry_summary', 'telemetrySchema', 'actuatorSchema',
    # how it signs in (names and dates, not secrets)
    'auth_mode', 'auth_type', 'has_api_key', 'consumer_name', 'https_consumer_name',
    'api_key_prefix', 'api_key_hint', 'api_key_regenerated_at', 'api_key_created', 'api_key_revoked',
    'api_key_id', 'password_created_at', 'password_updated_at', 'password_algorithm',
    'password_reset_at', 'password_reset_count', 'credentials_updated_at', 'credentials_updated_by',
    # certificate (public parts) and public key
    'certificate_status', 'certificate_algorithm', 'certificate_generation_method', 'generation_method',
    'csr_provided', 'certificate_csr', 'certificate_info', 'certificate_serial', 'certificate_issued_at',
    'certificate_expires_at', 'certificate_expiry', 'certificate_cn', 'certificate_ttl',
    'certificate_download_count', 'certificate_revoked_at', 'certificate_revoked_by',
    'certificate_revoke_reason', 'certificate_revoked_in_vault', 'certificate_last_validated',
    'certificate_vault_validated', 'last_certificate_renewal', 'certificate', 'certificate_chain',
    'device_public_key', 'device_public_key_uploaded', 'key_encryption_enabled', 'key_registration_status',
    'key_registered_at', 'key_fingerprint', 'key_algorithm', 'encryption_tier', 'private_key_in_vault',
    # secure element
    'trustm_uid', 'trust_m_uid', 'trust_profile', 'factory_certificate',
})


KEY_NAMES = ('private_key', 'private_key_pem')


def public_device_view(device):
    """The device row reduced to the fields that are shown; the row is left as it is."""
    view = {name: value for name, value in (device or {}).items() if name in SHOWN}
    info = view.get('certificate_info')
    if isinstance(info, dict) and any(name in info for name in KEY_NAMES):
        view['certificate_info'] = {k: v for k, v in info.items() if k not in KEY_NAMES}
    return view
