# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""Names reserved for platform services."""

import os

# Names reserved for platform services, matched as prefixes without regard to case.
INTERNAL_CLIENT_ID_PREFIXES = (
    'mqtt-bridge',
    'service-mqtt-bridge',
    'grafana-mqtt',
    'analytics-service',
    'tesa-protected-update-service',
    'protected-update-service',
    'protected-update',
    'ota-mqtt-publisher',
    'tesa-ota-service',
    'ota-service',
)


def is_internal_client_id(client_id) -> bool:
    """Whether a broker client id has the shape of one of the platform's own clients."""
    return isinstance(client_id, str) and client_id.lower().startswith(INTERNAL_CLIENT_ID_PREFIXES)


# Prefixes a device id may not start with (compared without regard to case).
RESERVED_DEVICE_ID_PREFIXES = ('tesa_mqtt_',) + INTERNAL_CLIENT_ID_PREFIXES

# The user names of platform services: the defaults and the environment's.
_DEFAULT_SERVICE_USERNAMES = ('mqtt-bridge', 'bridge-user', 'mqtt_user')
_SERVICE_USERNAME_VARIABLES = ('BRIDGE_MQTT_USERNAME', 'MQTT_USERNAME', 'PROTECTED_UPDATE_MQTT_USERNAME')


def is_platform_service_name(name) -> bool:
    """Whether ``name`` is the user name of a platform service (compared without regard to case)."""
    if not isinstance(name, str) or not name:
        return False
    names = set(_DEFAULT_SERVICE_USERNAMES)
    names.update(os.getenv(variable, '').strip().lower() for variable in _SERVICE_USERNAME_VARIABLES)
    return name.lower() in names
