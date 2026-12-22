# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""What a Server-TLS bundle may include, by the certificate policy.

The console shows this answer and the bundle routes apply it.
"""

import os

PASSWORD = 'allow_bundle_include_password'
API_KEY = 'allow_bundle_include_api_key'


def bundle_policy(db, organization_id):
    """``(values, sources)`` of the two settings: off, unless the environment or,
    above it, the organization's own policy turns them on."""
    values, sources = {}, {}
    for name in (PASSWORD, API_KEY):
        variable = name.upper()
        values[name] = os.environ.get(variable, 'false').lower() in ('1', 'true', 'yes')
        sources[name] = 'env' if variable in os.environ else 'default'
    saved = db.org_policies.find_one({'organization_id': organization_id}) \
        if db is not None and organization_id else None
    saved = saved.get('certificate') if saved else None
    if isinstance(saved, dict):
        for name in values:
            if name in saved:
                values[name], sources[name] = bool(saved[name]), 'org'
    return values, sources
