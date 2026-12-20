# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 TESAIoT Platform contributors.
#
# Originally derived from the TESAIoT Secure IoT Platform; relicensed under the
# Apache License, Version 2.0 by the copyright owner. See the NOTICE file in the
# distribution root for details.

"""
TESA IoT Platform - OTP Authentication Controller
Copyright (C) 2024-2025 TESA IoT Platform

OTP-based authentication endpoints for user verification and password reset
"""

import logging
import json
import os
import secrets
import threading
from urllib.parse import quote
from flask import Blueprint, request, jsonify
from datetime import datetime

from ..services.otp_service import OTPService
from ..services.email_service import EmailService
from ..services.user_service import find_by_id, new_password_hash
from ..core.auth import generate_token, verify_token
from ..core.database import get_db, get_redis
from ..core.rbac import RBAC
from ..utils.validation import get_proxy_client_ip

# Create blueprint
otp_auth_bp = Blueprint('otp_auth', __name__)
logger = logging.getLogger(__name__)

# Initialize services
otp_service = OTPService()
email_service = EmailService()


def _otp_rate_limit_response(result):
    """Build a 429 with Retry-After computed from the actual OTP rate window.

    Project rule: every 429 must tell the client when to retry.
    """
    retry_after = None
    info = getattr(result, 'rate_limit_info', None) or {}
    # rate_limit_info is either a single entry or a dict of entries.
    candidates = []
    if 'reset_time' in info:
        candidates.append(info.get('reset_time'))
    else:
        for entry in info.values():
            if isinstance(entry, dict) and entry.get('reset_time'):
                candidates.append(entry['reset_time'])
    for reset_iso in candidates:
        try:
            reset_dt = datetime.fromisoformat(str(reset_iso))
            seconds = int((reset_dt - datetime.utcnow()).total_seconds())
            if seconds > 0 and (retry_after is None or seconds < retry_after):
                retry_after = seconds
        except (ValueError, TypeError):
            continue
    if retry_after is None:
        # Fall back to the configured cooldown window
        retry_after = int(getattr(otp_service, 'cooldown_seconds', 30)) or 30

    response = jsonify({
        'error': f"{result.message} Retry after {retry_after} seconds.",
        'code': 'RATE_LIMIT_EXCEEDED',
        'retry_after_seconds': retry_after
    })
    response.headers['Retry-After'] = str(retry_after)
    return response, 429

@otp_auth_bp.route('/send-otp', methods=['POST'])
def send_otp():
    """
    Send OTP to user's email for verification.
    Used for new user activation and password reset.
    """
    data = request.get_json(silent=True) or {}
    # purpose: 'verification' or 'password_reset'
    return _send_otp(data.get('email'), data.get('purpose', 'verification'))


# One answer for every address, so that it says nothing about who has an account
_CODE_SENT = 'If the email belongs to an account, a verification code has been sent to it.'
_SESSION_OVER = 'This step has expired. Send a new code and try again.'
_SESSION_SECONDS = 1800


def _in_background(work):
    threading.Thread(target=work, daemon=True).start()


def _typed_email(value):
    """An address as sign-in reads it, or '' for anything that is not one."""
    return value.lower().strip() if isinstance(value, str) else ''


def send_reset_code(email):
    return _send_otp(email, 'password_reset')


def _send_otp(email, purpose, report_mail=False):
    try:
        email = _typed_email(email)
        if not email:
            return jsonify({'error': 'Email is required'}), 400
        if not getattr(email_service, 'config', {}).get('enabled', True):
            return jsonify({'error': 'Email is not set up on this server. Ask your administrator.'}), 503
        purpose = 'verification' if purpose == 'verification' else 'password_reset'
        
        db = get_db()
        user = db.users.find_one({'email': email})
        
        # Get client IP for rate limiting
        client_ip = get_proxy_client_ip()
        
        # A code is made for every address, so limits and later steps behave alike
        result = otp_service.generate_otp(
            identifier=email,
            ip_address=client_ip,
            context={'purpose': purpose},
            count_global=bool(user)
        )
        
        if not result.success:
            return _otp_rate_limit_response(result)  # 429 with Retry-After
        
        if user:
            def mail():
                return _mail_code(email, user, purpose, result.otp_code, client_ip)

            if not report_mail:
                # after the answer is on its way: the mail server takes its time
                _in_background(mail)
            elif not mail():
                return jsonify({'error': 'The e-mail could not be sent. Check the mail settings.'}), 502
        
        return jsonify({
            'success': True,
            'message': _CODE_SENT,
            'expires_in': getattr(result, 'expires_in', 600)
        }), 200
        
    except Exception as e:
        logger.error(f"Error in send_otp: {str(e)}")
        return jsonify({'error': 'Internal server error'}), 500


def _mail_code(email, user, purpose, otp_code, client_ip):
    try:
        link = f'https://{os.getenv("TESA_ADMIN_DOMAIN", "admin.localhost")}/auth/verify?email={quote(email)}'
        if purpose == 'verification':
            template = 'otp_verification'
            subject = 'Verify Your TESA IoT Platform Account'
        else:
            template = 'password_reset'
            subject = 'Reset Your TESA IoT Platform Password'
            link += '&reset=true'
        
        email_result = email_service.send_email_sync(
            to_email=email,
            subject=subject,
            template_name=template,
            template_data={
                'user_name': user.get('name', email.split('@')[0]),
                'otp_code': otp_code,
                'request_ip': client_ip,
                'request_time': datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC'),
                'verification_url': link,
                'reset_url': link
            }
        )
        if not email_result['success']:
            logger.error(f"Failed to send OTP email to {email}: {email_result.get('error')}")
        return bool(email_result['success'])
    except Exception as e:
        logger.error(f"Failed to send OTP email to {email}: {str(e)}")
        return False

@otp_auth_bp.route('/verify-otp', methods=['POST'])
def verify_otp():
    """
    Verify OTP code entered by user.
    Returns a temporary token for password setup if successful.
    """
    try:
        data = request.get_json()
        email = data.get('email')
        otp_code = data.get('otp')
        
        # Debug logging
        logger.info(f"Verify OTP request - Email: {email}")
        
        if not email or not otp_code:
            return jsonify({'error': 'Email and OTP code are required'}), 400
        
        # Normalize email to lowercase for consistency
        email = email.lower().strip()
        logger.info(f"Normalized email: {email}")
        
        # Verify OTP
        result = otp_service.verify_otp(
            identifier=email,
            otp_code=otp_code,
            context={'purpose': 'verification'}
        )
        
        if not result.success:
            return jsonify({'error': result.message}), 400
        
        # Update user verification status
        db = get_db()
        user = db.users.find_one({'email': email})
        
        if not user:
            return jsonify({'error': 'User not found'}), 404
        
        # Mark email as verified
        db.users.update_one(
            {'_id': user['_id']},
            {
                '$set': {
                    'email_verified': True,
                    'email_verified_at': datetime.utcnow(),
                    'updated_at': datetime.utcnow()
                }
            }
        )
        
        # A one-time session for the password step, held by the server for 30 minutes
        session_id = secrets.token_urlsafe(32)
        
        # Store session state in Redis with user binding
        redis_client = get_redis()
        if redis_client:
            session_data = {
                'user_id': str(user['_id']),
                'email': email,
                'purpose': 'password_setup',
                'otp_verified': True,
                'created_at': datetime.utcnow().isoformat(),
                'ip_address': request.remote_addr,
                'user_agent': request.headers.get('User-Agent', '')
            }
            session_key = f'otp_session:{session_id}'
            redis_client.set(session_key, json.dumps(session_data), ex=_SESSION_SECONDS)
            logger.info(f"Created OTP session for {email}")
        
        temp_token = session_id
        
        return jsonify({
            'success': True,
            'message': 'Email verified successfully',
            'temp_token': temp_token,
            'user_id': str(user['_id']),
            'requires_password': not user.get('password_set', False)
        }), 200
        
    except Exception as e:
        logger.error(f"Error in verify_otp: {str(e)}")
        return jsonify({'error': 'Internal server error'}), 500

@otp_auth_bp.route('/set-initial-password', methods=['POST'])
def set_initial_password():
    """
    Set initial password for newly verified user.
    Requires temporary token from OTP verification.
    """
    try:
        data = request.get_json()
        temp_token = data.get('temp_token')
        password = data.get('password')
        
        if not temp_token or not password:
            return jsonify({'error': 'Token and password are required'}), 400
        
        # Validate password strength
        if len(password) < 8:
            return jsonify({'error': 'Password must be at least 8 characters long'}), 400
        
        # Take the session: one request can use it
        redis_client = get_redis()
        session_key = f'otp_session:{temp_token}'
        session_json = redis_client.getdel(session_key)
        session_data = json.loads(session_json) if session_json else {}
        if session_data.get('purpose') != 'password_setup' or not session_data.get('otp_verified'):
            return jsonify({'error': _SESSION_OVER, 'code': 'SESSION_EXPIRED'}), 401
        
        email = session_data.get('email')
        user_id = session_data.get('user_id')
        
        # Optional: Validate session binding for extra security
        if request.remote_addr != session_data.get('ip_address'):
            logger.warning(f"Session IP mismatch for {email}: {request.remote_addr} != {session_data.get('ip_address')}")
            # For now, just log it, don't block (some users may have changing IPs)
        
        # Get user
        db = get_db()
        user = find_by_id(db, user_id)
        
        if not user:
            return jsonify({'error': 'User not found'}), 404
        
        password_hash = new_password_hash(user, password)
        if not password_hash:
            redis_client.set(session_key, session_json, ex=_SESSION_SECONDS)
            return jsonify({'error': 'Failed to set password'}), 500
        
        # Update user record
        update_data = {
            'password_set': True,
            'password_set_at': datetime.utcnow(),
            'updated_at': datetime.utcnow(),
            'is_active': True
        }
        update_data['password_hash'] = password_hash
        
        db.users.update_one(
            {'_id': user['_id']},
            {'$set': update_data}
        )
        
        # Generate login token
        login_token = generate_token(
            user_data={
                'user_id': str(user['_id']),
                'email': user['email'],
                'username': user.get('username', user['email'].split('@')[0]),
                'role': user.get('role', 'user'),
                'organization_id': user.get('organization_id')
            }
        )
        
        return jsonify({
            'success': True,
            'message': 'Password set successfully. You can now login.',
            'token': login_token,
            'user': {
                'id': str(user['_id']),
                'email': user['email'],
                'name': user.get('name'),
                'role': user.get('role')
            }
        }), 200
        
    except Exception as e:
        logger.error(f"Error in set_initial_password: {str(e)}")
        return jsonify({'error': 'Internal server error'}), 500

@otp_auth_bp.route('/forgot-password/send-otp', methods=['POST'])
def forgot_password_send_otp():
    """
    Send OTP for password reset.
    """
    try:
        data = request.get_json()
        email = data.get('email')
        
        if not email:
            return jsonify({'error': 'Email is required'}), 400
        
        return _send_otp(email, 'password_reset')
        
    except Exception as e:
        logger.error(f"Error in forgot_password_send_otp: {str(e)}")
        return jsonify({'error': 'Internal server error'}), 500

@otp_auth_bp.route('/forgot-password/reset', methods=['POST'])
def reset_password_with_otp():
    """
    Reset password using OTP verification.
    """
    try:
        data = request.get_json()
        email = _typed_email(data.get('email'))
        otp_code = data.get('otp')
        new_password = data.get('new_password')
        
        if not all([email, otp_code, new_password]):
            return jsonify({'error': 'Email, OTP, and new password are required'}), 400
        
        # Validate password strength
        if len(new_password) < 8:
            return jsonify({'error': 'Password must be at least 8 characters long'}), 400
        
        # Verify OTP
        result = otp_service.verify_otp(
            identifier=email,
            otp_code=otp_code,
            context={'purpose': 'password_reset'}
        )
        
        if not result.success:
            return jsonify({'error': result.message}), 400
        
        # Get user
        db = get_db()
        user = db.users.find_one({'email': email})
        
        if not user:
            return jsonify({'error': 'User not found'}), 404
        
        password_hash = new_password_hash(user, new_password)
        if not password_hash:
            return jsonify({'error': 'Failed to reset password'}), 500
        
        # Update user record
        update_data = {
            'password_reset_at': datetime.utcnow(),
            'updated_at': datetime.utcnow()
        }
        update_data['password_hash'] = password_hash
        
        db.users.update_one(
            {'_id': user['_id']},
            {'$set': update_data}
        )
        
        # Send confirmation email
        email_service.send_email_sync(
            to_email=email,
            subject='Password Reset Successful',
            template_name='password_reset_success',
            template_data={
                'user_name': user.get('name', email.split('@')[0]),
                'reset_time': datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')
            }
        )
        
        return jsonify({
            'success': True,
            'message': 'Password reset successfully. Please login with your new password.'
        }), 200
        
    except Exception as e:
        logger.error(f"Error in reset_password_with_otp: {str(e)}")
        return jsonify({'error': 'Internal server error'}), 500

@otp_auth_bp.route('/forgot-password/verify-otp', methods=['POST'])
def forgot_password_verify_otp():
    """
    Verify OTP for password reset and return temp token.
    """
    try:
        data = request.get_json()
        email = _typed_email(data.get('email'))
        otp_code = data.get('otp')
        
        if not email or not otp_code:
            return jsonify({'error': 'Email and OTP code are required'}), 400
        
        # Verify OTP
        result = otp_service.verify_otp(
            identifier=email,
            otp_code=otp_code,
            context={'purpose': 'password_reset'}
        )
        
        if not result.success:
            return jsonify({'error': result.message}), 400
        
        # Get user
        db = get_db()
        user = db.users.find_one({'email': email})
        
        if not user:
            return jsonify({'error': 'User not found'}), 404
        
        # A one-time reset session, held by the server for 30 minutes. It opens
        # the reset step and nothing else.
        temp_token = secrets.token_urlsafe(32)
        get_redis().set(
            f'otp_reset:{temp_token}',
            json.dumps({'user_id': str(user['_id']), 'email': email}),
            ex=_SESSION_SECONDS)
        
        return jsonify({
            'success': True,
            'message': 'OTP verified successfully',
            'temp_token': temp_token
        }), 200
        
    except Exception as e:
        logger.error(f"Error in forgot_password_verify_otp: {str(e)}")
        return jsonify({'error': 'Internal server error'}), 500

def finish_reset(temp_token, password):
    """Set the password a reset session allows: (body, status, user)."""
    if len(password) < 8:
        return {'error': 'Password must be at least 8 characters long'}, 400, None
    
    # Take the session: one request can use it
    redis_client = get_redis()
    session_key = f'otp_reset:{temp_token}'
    session_json = redis_client.getdel(session_key)
    if not session_json:
        return {'error': _SESSION_OVER, 'code': 'SESSION_EXPIRED'}, 400, None
    session = json.loads(session_json)
    user_id, email = session['user_id'], session['email']
    
    db = get_db()
    user = find_by_id(db, user_id)
    if not user:
        return {'error': 'User not found'}, 404, None
    
    password_hash = new_password_hash(user, password)
    if not password_hash:
        redis_client.set(session_key, session_json, ex=_SESSION_SECONDS)
        return {'error': 'Failed to reset password'}, 500, None
    
    db.users.update_one(
        {'_id': user['_id']},
        {'$set': {
            'password_hash': password_hash,
            'password_reset_at': datetime.utcnow(),
            'updated_at': datetime.utcnow()
        }}
    )
    logger.info(f"Password reset successfully for user: {email}")
    return {'success': True,
            'message': 'Password reset successfully. Please login with your new password.'}, 200, user


@otp_auth_bp.route('/forgot-password/reset-password', methods=['POST'])
def forgot_password_reset_password():
    """
    Reset password using temporary token from OTP verification.
    """
    try:
        data = request.get_json()
        temp_token = data.get('temp_token')
        password = data.get('password')
        
        if not temp_token or not password:
            return jsonify({'error': 'Temporary token and password are required'}), 400
        
        body, status, _ = finish_reset(temp_token, password)
        return jsonify(body), status
        
    except Exception as e:
        logger.error(f"Error in forgot_password_reset_password: {str(e)}")
        return jsonify({'error': 'Internal server error'}), 500

@otp_auth_bp.route('/resend-otp', methods=['POST'])
def resend_otp():
    """
    Resend OTP with cooldown protection. A new code replaces the old one.
    """
    data = request.get_json(silent=True) or {}
    # a signed-in administrator is told when the mail does not go out
    return _send_otp(data.get('email'), data.get('purpose', 'verification'), report_mail=_admin_is_asking())


def _admin_is_asking():
    header = request.headers.get('Authorization', '')
    if not header.startswith('Bearer '):
        return False
    payload, _ = verify_token(header[7:])
    return bool(payload) and RBAC.is_admin_role(payload.get('role'))
