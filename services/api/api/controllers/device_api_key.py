# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 TESAIoT Platform contributors.
#
# Originally derived from the TESAIoT Secure IoT Platform; relicensed under the
# Apache License, Version 2.0 by the copyright owner. See the NOTICE file in the
# distribution root for details.

"""
TESA IoT Platform - Device API Key Controller
Copyright (C) 2024-2025 Wiroon Sriborrirux, Founder, BDH Corporation.


Device API Key Management Controller
Handles API key generation, validation, and management for HTTPS devices
like Raspberry Pi that don't use MQTT certificates.
"""

from flask import Blueprint, request, jsonify, g
import logging
from functools import wraps

from ..services.api_key_service import (
    validate_device_api_key
)
from ..core.database import get_db
from ..services.telemetry_cache_service import invalidate_telemetry_cache_on_ingest
from ..utils.timefmt import now_utc
from ..core.auth import require_api_key_or_mtls, require_auth

logger = logging.getLogger(__name__)

# Create Blueprint
device_api_key_bp = Blueprint('device_api_key', __name__, url_prefix='/api/v1/devices')

def require_api_key(f):
    """
    Decorator to require valid API key for device endpoints.
    """
    @wraps(f)
    def decorated_function(*args, **kwargs):
        # Check for API key in headers
        api_key = request.headers.get('X-API-Key') or request.headers.get('Authorization')
        
        if not api_key:
            return jsonify({
                'error': 'API key required',
                'message': 'Please provide API key in X-API-Key header'
            }), 401
        
        # Remove "Bearer " prefix if present
        if api_key.startswith('Bearer '):
            api_key = api_key[7:]
        
        # Validate API key
        validation_result = validate_device_api_key(api_key)
        
        if not validation_result['valid']:
            return jsonify({
                'error': 'Invalid API key',
                'message': validation_result['reason']
            }), 401
        
        # Store device info in request context
        g.device_id = validation_result['device_id']
        g.device = validation_result['device']
        g.organization_id = validation_result['organization_id']
        g.api_key_permissions = validation_result['permissions']
        
        return f(*args, **kwargs)
    
    return decorated_function

@device_api_key_bp.route('/telemetry', methods=['POST'])
@require_api_key_or_mtls
def submit_telemetry():
    """
    Submit telemetry data using API key authentication.
    
    This endpoint is used by devices like Raspberry Pi that connect
    via HTTPS instead of MQTT.
    
    Expected payload:
    {
        "timestamp": "2025-06-30T10:00:00Z",
        "data": {
            "temperature": 22.5,
            "humidity": 65.0,
            "cpu_usage": 45.2
        },
        "metadata": {
            "firmware_version": "1.0.0",
            "location": "Lab-A"
        }
    }
    
    Returns:
        JSON response confirming data submission
    """
    try:
        # Check permissions: a client certificate is the device itself, a key says what it may do
        if g.get('auth_method') != 'mtls' and 'device:telemetry:publish' not in g.get('api_key_permissions', []):
            return jsonify({
                'error': 'Insufficient permissions',
                'required': 'device:telemetry:publish'
            }), 403
        
        telemetry_data = request.get_json()
        
        if not telemetry_data:
            return jsonify({
                'error': 'No telemetry data provided'
            }), 400
        
        # Validate required fields
        if 'data' not in telemetry_data:
            return jsonify({
                'error': 'Missing telemetry data field'
            }), 400
        
        # Add device context
        telemetry_data['device_id'] = g.device_id
        telemetry_data['organization_id'] = g.organization_id
        telemetry_data['received_at'] = now_utc()
        telemetry_data['source'] = 'https_api'
        
        # Store in database
        db = get_db()
        result = db.telemetry.insert_one(telemetry_data)
        invalidate_telemetry_cache_on_ingest(g.device_id)  # reads must not hide this row
        from .telemetry import record_https_sample
        record_https_sample(g.device_id, telemetry_data, g.organization_id)
        
        # Update device last activity
        db.devices.update_one(
            {'device_id': g.device_id},
            {
                '$set': {
                    'last_telemetry': now_utc(),
                    'last_activity': now_utc()
                }
            }
        )
        
        logger.info(f"Telemetry received from device: {g.device_id}")
        
        return jsonify({
            'message': 'Telemetry data received successfully',
            'device_id': g.device_id,
            'telemetry_id': str(result.inserted_id),
            'timestamp': telemetry_data['received_at'].isoformat()
        }), 201
        
    except Exception as e:
        logger.error(f"Failed to process telemetry from device {g.device_id}: {e}")
        return jsonify({
            'error': 'Failed to process telemetry data',
            'message': str(e)
        }), 500

# Compatibility route to serve Server‑TLS bundle under /api/v1/devices/<id>/server-tls-bundle.zip
@device_api_key_bp.route('/<device_id>/server-tls-bundle.zip', methods=['GET'])
@require_auth
def download_server_tls_bundle_compat(device_id: str):
    from .server_tls_bundle import download_server_tls_bundle as _impl
    return _impl(device_id)

@device_api_key_bp.route('/status', methods=['POST'])
@require_api_key
def update_status():
    """
    Update device status using API key authentication.
    
    Expected payload:
    {
        "status": "online",
        "health": "healthy",
        "details": {
            "uptime": 3600,
            "memory_usage": 45.2,
            "disk_usage": 23.1
        }
    }
    
    Returns:
        JSON response confirming status update
    """
    try:
        # Check permissions
        if 'device:status:update' not in g.api_key_permissions:
            return jsonify({
                'error': 'Insufficient permissions',
                'required': 'device:status:update'
            }), 403
        
        status_data = request.get_json()
        
        if not status_data:
            return jsonify({
                'error': 'No status data provided'
            }), 400
        
        # Update device status in database
        db = get_db()
        update_fields = {
            'last_activity': now_utc(),
            'status_updated_at': now_utc()
        }
        
        # Add status fields if provided
        if 'status' in status_data:
            # the device's own word; connection_status is what the broker says
            update_fields['reported_status'] = status_data['status']
        
        if 'health' in status_data:
            update_fields['health_status'] = status_data['health']
        
        if 'details' in status_data:
            update_fields['status_details'] = status_data['details']
        
        db.devices.update_one(
            {'device_id': g.device_id},
            {'$set': update_fields}
        )
        
        logger.info(f"Status updated for device: {g.device_id}")
        
        return jsonify({
            'message': 'Device status updated successfully',
            'device_id': g.device_id,
            'timestamp': update_fields['status_updated_at'].isoformat()
        }), 200
        
    except Exception as e:
        logger.error(f"Failed to update status for device {g.device_id}: {e}")
        return jsonify({
            'error': 'Failed to update device status',
            'message': str(e)
        }), 500

@device_api_key_bp.route('/config', methods=['GET'])
@require_api_key
def get_device_config():
    """
    Get device configuration using API key authentication.
    
    Returns:
        JSON response with device configuration
    """
    try:
        # Check permissions
        if 'device:config:read' not in g.api_key_permissions:
            return jsonify({
                'error': 'Insufficient permissions',
                'required': 'device:config:read'
            }), 403
        
        # Get device configuration
        device_config = g.device.get('config', {})
        
        # Remove sensitive fields
        safe_config = {k: v for k, v in device_config.items() if not k.startswith('_')}
        
        return jsonify({
            'device_id': g.device_id,
            'config': safe_config,
            'last_updated': g.device.get('config_updated_at', '').isoformat() if g.device.get('config_updated_at') else None
        }), 200
        
    except Exception as e:
        logger.error(f"Failed to get config for device {g.device_id}: {e}")
        return jsonify({
            'error': 'Failed to retrieve device configuration',
            'message': str(e)
        }), 500

# Administrative endpoints
