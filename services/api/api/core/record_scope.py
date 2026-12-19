# Copyright TESAIoT Platform contributors
# SPDX-License-Identifier: Apache-2.0
"""Who may read which logged records, and how much of each one."""

from .rbac import RBAC, Role

_WHERE_FROM = ('ip_address', 'client_ip', 'user_agent')


def organisation_filter(user):
    """
    The filter to add to a query over logged records.

    {} for the platform's administrator, the user's own organisation for
    everyone else, None when nothing may be read: a role this platform does not
    know, or a user in no organisation.
    """
    if RBAC.is_platform_admin(user):
        return {}
    role = RBAC.canonicalize_role(user.get('role'))
    if role not in {known.value for known in Role} or not user.get('organization_id'):
        return None
    return {'organization_id': user['organization_id']}


def hide_origin(user, records):
    """Leave out where somebody connected from, unless the user is an administrator."""
    if RBAC.reads_whole_audit_log(user):
        return records
    for record in records:
        for part in (record, record.get('metadata'), record.get('details')):
            if isinstance(part, dict):
                for key in _WHERE_FROM:
                    part.pop(key, None)
    return records


def own_devices(db, scope):
    """The filter for records kept per device, from an organisation_filter."""
    if not scope:
        return {}
    return {'device_id': {'$in': db.devices.distinct('device_id', scope)}}


def reads_device(db, device_id, scope):
    """Whether this device's records are inside the scope."""
    return not scope or db.devices.find_one({'device_id': device_id, **scope}) is not None


def reaches_device(db, ref, user):
    """Whether the user may act on the device that ``ref`` (a device id, or its
    database id) names. It looks the device up in the order issuance does.
    A super administrator reaches every organization's, as for revocation."""
    if user.get('role') == 'super_admin':
        return True
    scope = organisation_filter(user)
    if scope is None:
        return False
    if not scope:
        return True
    from bson import ObjectId

    device = None
    if len(ref) == 24 and ObjectId.is_valid(ref):
        device = db.devices.find_one({'_id': ObjectId(ref)})
    device = device or db.devices.find_one({'device_id': ref})
    return bool(device) and device.get('organization_id') == scope['organization_id']
