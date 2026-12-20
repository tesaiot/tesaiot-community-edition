# Copyright TESAIoT Platform contributors
# SPDX-License-Identifier: Apache-2.0
"""What a logged-in caller may reach, checked once for every such request.

A route still checks its own permissions; this is the floor under all of them,
so a new route that names a device, an organization or a user is covered
without doing anything:

- what the request names must belong to the caller's organization;
- an account that may only view changes nothing but its own settings;
- answers that hand out or replace a secret need the right to manage it.

The platform's administrator, a super administrator and the service account
(the MQTT bridge) work across organizations.
"""

from bson import ObjectId

from .rbac import RBAC, Permission

# every other role, and one nobody knows, changes nothing but its own account
WRITERS = ('platform_admin', 'super_admin', 'service', 'organization_admin', 'org_admin', 'admin',
           'manager', 'org_user', 'device')
READS = ('GET', 'HEAD', 'OPTIONS')

# what anyone may do to their own account, and reads that are sent as a POST
OPEN_TO_ALL = frozenset({
    'auth.logout', 'auth.refresh_token', 'auth_profile.update_profile', 'auth_profile.change_password',
    'users.update_current_user_profile', 'users.update_user_preferences', 'users.change_own_password',
    'certificates.validate_certificate_ttl',
})
OPEN_PREFIXES = ('otp_auth.',)
# routes that already answer only within the caller's organization, in their own
# way: the log readers show another organization's device as one with no logs,
# and the phone proxy ties the reading to the caller's own API key and devices.
# What an account may change is still checked for them.
CHECKS_ITSELF = frozenset({
    'device_logs.get_enhanced_device_logs', 'device_logs.get_device_error_logs', 'logs.get_device_logs',
    'device_auth.mobile_proxy_telemetry',
})

# GETs that answer with a private key or password, or replace one
CERTIFICATE_FILES = frozenset({'certificate_downloads.download_certificate_component'})
PUBLIC_FILES = ('ca-chain', 'device-cert', 'mqtt-broker-cert', 'endpoints')
SECRET_READS = {
    'server_tls_bundle.download_server_tls_bundle': Permission.DEVICE_UPDATE,
    'mqtt_quic_server_tls_bundle.download_mqtt_quic_server_tls_bundle': Permission.DEVICE_UPDATE,
    'device_api_key.download_server_tls_bundle_compat': Permission.DEVICE_UPDATE,
    'devices.view_device_password': Permission.DEVICE_UPDATE,
    'certificates.download_key_with_token': Permission.CERTIFICATE_DOWNLOAD,
}

DEVICE_PATH = ('device_id', 'device_uuid', 'gateway_id')

NOT_FOUND = (404, {'error': 'DEVICE_NOT_FOUND', 'code': 'DEVICE_NOT_FOUND', 'message': 'Device not found'})
NO_SUCH = (404, {'error': 'NOT_FOUND', 'code': 'NOT_FOUND', 'message': 'Not found'})
FORBIDDEN = (403, {'error': 'Insufficient permissions', 'code': 'AUTH_FORBIDDEN'})


def crosses_organizations(user):
    return user.get('role') in ('super_admin', 'service') or RBAC.is_platform_admin(user)


def _by_any_id(collection, fields, value):
    """Every document that ``value`` names, by any of the ways routes accept."""
    found = [collection.find_one({field: value}) for field in fields]
    if len(value) == 24 and ObjectId.is_valid(value):
        found.append(collection.find_one({'_id': ObjectId(value)}))
    return [document for document in found if document]


def key_may_send_for(record, bound_device, device):
    """A standard API key names no device, so it sends only for the devices of
    its own organization. A device credential is already held to
    ``bound_device``, and an account to its organization, before the handler."""
    if record is None or bound_device:
        return True
    organization = record.get('organization_id')
    return bool(organization and device and device.get('organization_id') == organization)


def devices_named(db, value):
    return _by_any_id(db.devices, ('device_id', 'certificate_serial'), value)


def _strings(value):
    if isinstance(value, str):
        return [part for part in value.split(',') if part]
    if isinstance(value, (list, tuple)):
        return [item for item in value if isinstance(item, str)]
    return []


def named_in(query, body):
    """(device ids, organization ids) carried in the query string or a JSON body."""
    devices, organizations = [], []
    sources = [query or {}, body if isinstance(body, dict) else {}]
    entries = body if isinstance(body, list) else []
    if isinstance(body, dict):
        for key in ('devices', 'device_data', 'items'):
            value = body.get(key)
            entries = entries + (value if isinstance(value, list) else [value])
    sources += [entry for entry in entries if isinstance(entry, dict)]
    for source in sources:
        for key in ('device_id', 'device_ids', 'device_uuid'):
            devices += _strings(source.get(key))
        for key in ('organization_id', 'org_id'):
            organizations += _strings(source.get(key))
    return devices, organizations


def _other_organization(db, value, own):
    if value == own:
        return False
    found = _by_any_id(db.organizations, ('organization_id', '_id'), value)
    return any(own not in (o.get('organization_id'), str(o.get('_id'))) for o in found)


def own_identifiers(db, user, requested):
    """The devices a listing may cover: ``requested`` as given for those who
    work across organizations, otherwise only the caller's own (all of them
    when nothing was named)."""
    if crosses_organizations(user):
        return requested
    own = user.get('organization_id') or user.get('organization')
    devices = list(db.devices.find({'organization_id': own}, {'device_id': 1, 'name': 1})) if own else []
    if not requested:
        return [d['device_id'] for d in devices if d.get('device_id')]
    known = {str(d[key]) for d in devices for key in ('device_id', 'name', '_id') if d.get(key)}
    return [value for value in requested if value in known]


def _reaches_path(db, path, own):
    """The answer for something named in the URL that is not the caller's."""
    for name in DEVICE_PATH:
        if name in path:
            found = devices_named(db, str(path[name]))
            if not own or not found or any(d.get('organization_id') != own for d in found):
                return NOT_FOUND
    if 'org_id' in path and (not own or _other_organization(db, str(path['org_id']), own)):
        return NO_SUCH
    if 'user_id' in path:
        found = _by_any_id(db.users, ('_id',), str(path['user_id']))
        if not own or not found or any(u.get('organization_id') != own for u in found):
            return NO_SUCH
    return None


def refusal(db, user, method, endpoint, path=None, query=None, body=None):
    """(status, answer) when the request must not go on, else None."""
    role = user.get('role') or 'user'
    path = path or {}
    if not crosses_organizations(user) and endpoint not in CHECKS_ITSELF:
        own = user.get('organization_id') or user.get('organization')
        refused = _reaches_path(db, path, own)
        if refused:
            return refused
        devices, organizations = named_in(query, body)
        for value in devices:
            if any(d.get('organization_id') != own for d in devices_named(db, value)):
                return NOT_FOUND
        if any(_other_organization(db, value, own) for value in organizations):
            return NO_SUCH
    if role not in WRITERS and method not in READS and endpoint not in OPEN_TO_ALL \
            and not str(endpoint).startswith(OPEN_PREFIXES):
        return FORBIDDEN
    if endpoint in CERTIFICATE_FILES:
        kind = path.get('download_type') or path.get('file_type')
        if kind not in PUBLIC_FILES and not RBAC.has_permission(role, Permission.CERTIFICATE_DOWNLOAD):
            return FORBIDDEN
    if endpoint in SECRET_READS and not RBAC.has_permission(role, SECRET_READS[endpoint]):
        return FORBIDDEN
    return None
