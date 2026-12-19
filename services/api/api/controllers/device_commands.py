# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""
Commands to a device.

POST /api/v1/devices/<device_id>/commands/config publishes a JSON object to
device/<device_id>/commands/config, the topic a device (or a simulator of one)
subscribes to for its own settings and actions.

"Sent" means the broker acknowledged the message (QoS 1). It does not mean the
device received it or acted on it: the message is not retained, so a device that
is offline does not get it later.

Every command leaves two audit records (action device.command) with the same
command_id: "requested" before anything is published, then "success", "failure"
(not sent) or "unconfirmed". If the first cannot be written, nothing is sent.
"""

import json
import logging
import os
import threading
import uuid

import paho.mqtt.client as mqtt
from flask import Blueprint, g, jsonify, request

from ..core.auth import require_auth
from ..core.database import get_db
from ..core.rbac import Permission, require_permission
from ..services.audit_service import AuditAction, audit_log
from ..utils.validation import validate_device_id, validate_request_size

logger = logging.getLogger(__name__)

device_commands_bp = Blueprint('device_commands', __name__, url_prefix='/api/v1/devices')

# The most a command may be, in bytes of the published JSON. It is what the
# receivers can take: the released PSoC Edge firmware reads an MQTT payload into
# a 256-byte buffer and cuts anything longer at 255, and TESAIoT Scene's bridge
# to CE (PAYLOAD_MAX) refuses more than 255. A longer command would be "sent"
# and arrive broken or not at all.
COMMAND_MAX_BYTES = 255

# The request may be spaced out or \u-escaped, so it can be longer than what is published.
REQUEST_MAX_BYTES = 4096

# Seconds to wait for the broker to take the connection, and again for it to
# acknowledge the message.
BROKER_TIMEOUT = 5

# What _publish() can say, and the status the audit log gets for it.
SENT, NOT_SENT, UNCONFIRMED = 'success', 'failure', 'unconfirmed'


def _no_constant(name):
    raise ValueError(f'{name} is not JSON')


def _encode_command(raw):
    """The request body as the compact JSON to publish, or None if it is not a JSON object."""
    try:
        command = json.loads(raw.decode('utf-8'), parse_constant=_no_constant)
        if not isinstance(command, dict):
            return None, None
        payload = json.dumps(command, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8')
    except (ValueError, RecursionError):
        return None, None
    return command, payload


def _publish(device_id, topic, payload):
    """SENT, NOT_SENT (the message never left) or UNCONFIRMED (it did, and no
    acknowledgement came: it may or may not reach the device).

    Connects the same way the certificate route in devices.py does.
    """
    password = os.getenv('MQTT_PASSWORD')
    if not password:
        logger.error("MQTT_PASSWORD is not set; cannot authenticate to the MQTT broker")
        return NOT_SENT

    answered = threading.Event()
    refused = []

    def on_connect(client, userdata, flags, rc, *_):
        if rc != 0:
            refused.append(rc)
        answered.set()

    client = None
    handed_over = False
    try:
        # A random tail: two commands to one device at once must not share a client id.
        client = mqtt.Client(client_id=f"service-mqtt-bridge-cmd-{device_id}-{uuid.uuid4().hex[:8]}")
        client.username_pw_set(os.getenv('BRIDGE_MQTT_USERNAME', 'bridge-user'), password)
        client.on_connect = on_connect
        client.connect(os.getenv('TESA_MQTT_BROKER_HOST', 'tesa-emqx'),
                       int(os.getenv('TESA_MQTT_BROKER_PORT', '1883')), 60)
        client.loop_start()
        # Publish only on a connection the broker has accepted, so that
        # "not sent" is certain whenever it is said.
        if not answered.wait(BROKER_TIMEOUT) or refused:
            logger.error(f"Command to {topic} not sent: the broker did not accept the connection {refused}")
            return NOT_SENT
        handed_over = True
        result = client.publish(topic, payload, qos=1, retain=False)
        result.wait_for_publish(timeout=BROKER_TIMEOUT)
        return SENT if result.is_published() else UNCONFIRMED
    except Exception as error:
        logger.error(f"Command publish to {topic} failed: {error}")
        return UNCONFIRMED if handed_over else NOT_SENT
    finally:
        if client is not None:
            client.disconnect()
            client.loop_stop()


@device_commands_bp.route('/<device_id>/commands/config', methods=['POST'])
@require_auth
@require_permission(Permission.DEVICE_UPDATE)
@validate_request_size(max_size=REQUEST_MAX_BYTES)
def send_config_command(device_id: str):
    """
    Send a command to a device of the caller's organization.

    Permissions: DEVICE_UPDATE, signed-in users only (API keys are not accepted).
    Body: a JSON object, at most 255 bytes once written compactly.
    Returns: 202 the broker acknowledged the message; 502 it was not sent;
    504 it was handed to the broker and not acknowledged; 503 it was not sent
    because the audit log could not be written.
    """
    if not validate_device_id(device_id):
        return jsonify({'error': 'Invalid device ID format', 'code': 'INVALID_DEVICE_ID'}), 400

    db = get_db()
    if db is None:
        return jsonify({'error': 'Database connection unavailable'}), 500
    # A user in no organization reaches no device: a query for None would
    # match every device that has no organization_id.
    organization_id = g.current_user.get('organization_id')
    device = db.devices.find_one({
        'device_id': device_id,
        'organization_id': organization_id
    }) if organization_id else None
    if not device:
        return jsonify({'error': 'Device not found', 'code': 'DEVICE_NOT_FOUND'}), 404

    command, payload = _encode_command(request.get_data())
    if payload is None:
        return jsonify({'error': 'The command must be a JSON object', 'code': 'INVALID_COMMAND'}), 400
    if len(payload) > COMMAND_MAX_BYTES:
        return jsonify({
            'error': f'The command is {len(payload)} bytes; a device takes at most {COMMAND_MAX_BYTES}',
            'code': 'COMMAND_TOO_LARGE'
        }), 413

    topic = f'device/{device_id}/commands/config'
    # The command is stored as the text that is published: not every JSON object
    # can be a MongoDB document (an integer past 64 bits, a NUL in a key).
    details = {'command_id': uuid.uuid4().hex, 'command': payload.decode('utf-8'),
               'device_name': device.get('name')}

    def record(status):
        return audit_log(
            action=AuditAction.DEVICE_COMMAND,
            user=g.current_user,
            resource_type='device',
            resource_id=device_id,
            details=dict(details),
            status=status,
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent')
        )

    # audit_log() does not raise; it returns False when nothing was stored.
    if not record('requested'):
        return jsonify({
            'success': False,
            'error': 'The command was not sent: it could not be written to the audit log',
            'code': 'AUDIT_UNAVAILABLE'
        }), 503

    outcome = _publish(device_id, topic, payload)
    if not record(outcome):
        logger.error(f"Command {details['command_id']} to {device_id}: the result '{outcome}' was not recorded")

    if outcome == NOT_SENT:
        return jsonify({
            'success': False,
            'error': 'The command was not sent: the MQTT broker could not be reached or refused the connection',
            'code': 'COMMAND_NOT_SENT'
        }), 502
    if outcome == UNCONFIRMED:
        return jsonify({
            'success': False,
            'error': 'The command may or may not have been sent: the MQTT broker did not acknowledge it. '
                     'Check the telemetry of the device before sending it again',
            'code': 'COMMAND_UNCONFIRMED'
        }), 504

    return jsonify({'success': True, 'status': 'sent', 'topic': topic, 'bytes': len(payload)}), 202
