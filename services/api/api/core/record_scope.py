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
