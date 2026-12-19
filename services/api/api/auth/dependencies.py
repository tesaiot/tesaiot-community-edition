# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 TESAIoT Platform contributors.
#
# Originally derived from the TESAIoT Secure IoT Platform; relicensed under the
# Apache License, Version 2.0 by the copyright owner. See the NOTICE file in the
# distribution root for details.

import logging
import os
from fastapi import Depends, HTTPException, Request, status
from starlette.concurrency import run_in_threadpool
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
import jwt

from ..core import access_guard
from ..core.database import db_manager, get_redis
from ..core.rbac import RBAC
from .models import User

logger = logging.getLogger(__name__)

security = HTTPBearer()


def _user_from_token(credentials: HTTPAuthorizationCredentials) -> User:
    """
    Extract and validate the JWT token

    Compatible with Flask-JWT-Extended tokens.
    This is a SYNC function; run it in a thread pool.

    Args:
        credentials: HTTP Bearer token from Authorization header

    Returns:
        User model with validated user information

    Raises:
        HTTPException: If token is invalid or user not found
    """
    token = credentials.credentials

    try:
        # Decode JWT token (same secret as Flask-JWT-Extended)
        # Get JWT secret from environment variable
        secret_key = (
            os.environ.get('JWT_SECRET_KEY')
            or os.environ.get('JWT_SECRET')
            or os.environ.get('SECRET_KEY')
        )
        # SECURITY: Fail closed on any unset, placeholder, or weak/short secret.
        if (
            not secret_key
            or secret_key.startswith('CHANGEME')
            or len(secret_key) < 32
        ):
            logger.error("JWT secret is not configured or is too weak (CHANGEME*/<32 chars)")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Server authentication is not configured",
            )

        # PyJWT, the library the Flask path (core/auth.py) and Flask-JWT-Extended
        # already use. python-jose was carried for this one call and has an
        # unfixed advisory (CVE-2026-85394) plus ecdsa/pyasn1 below it. With the
        # algorithm pinned to HS256, PyJWT verifies the signature and the exp,
        # nbf, iat and aud claims (aud is rejected when present, because no
        # audience is configured), as python-jose did.
        try:
            payload = jwt.decode(
                token,
                secret_key,
                algorithms=['HS256']
            )
        except jwt.PyJWTError as e:
            logger.warning(f"JWT validation failed: {e}")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid authentication credentials",
                headers={"WWW-Authenticate": "Bearer"}
            )

        # Honour the logout blacklist. controllers/auth.py logout() calls
        # blacklist_token(), which writes blacklist_<token> into Redis, and the
        # Flask path (core/auth.py) checks it — this FastAPI path did not, so a
        # token kept working on every FastAPI-served route after its owner had
        # logged out. Fail closed only on an actual hit: if Redis is
        # unreachable, get_redis() returns None and behaviour is unchanged.
        try:
            redis_client = get_redis()
            if redis_client and redis_client.get(f"blacklist_{token}"):
                logger.warning("Blacklisted token used on a FastAPI route")
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Your session has been terminated. Please login again.",
                    headers={"WWW-Authenticate": "Bearer"},
                )
        except HTTPException:
            raise
        except Exception as redis_error:  # pragma: no cover - availability only
            logger.warning(f"Blacklist check unavailable: {redis_error}")

        # Extract user info from token
        user_id = payload.get('user_id') or payload.get('sub')
        email = payload.get('email')
        role = payload.get('role', 'user')
        org_id = payload.get('organization_id')

        if not user_id or not email:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token payload (missing user_id or email)"
            )

        # Query user from MongoDB to get full info (sync call)
        if db_manager.mongo_db is not None:
            try:
                users_collection = db_manager.mongo_db['users']
                user_doc = users_collection.find_one({'_id': user_id})

                if user_doc:
                    return User(
                        id=str(user_doc['_id']),
                        email=user_doc.get('email'),
                        role=RBAC.canonicalize_role(user_doc.get('role')),
                        org_id=user_doc.get('organization_id'),
                        name=user_doc.get('name')
                    )
            except Exception as db_error:
                logger.warning(f"Failed to query user from DB: {db_error}")
                # Continue to fallback

        # Fallback: use token payload if DB unavailable or user not found
        return User(
            id=user_id,
            email=email,
            role=RBAC.canonicalize_role(role),
            org_id=org_id or 'unknown',
            name=payload.get('name') or email.split('@')[0]
        )

    except HTTPException:
        raise  # Re-raise HTTPException as-is

    except Exception as e:
        logger.error(f"Unexpected error in get_current_user: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Authentication error"
        )


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(security)
) -> User:
    """
    FastAPI dependency: the logged-in user, held to the same floor as the Flask
    routes (see core/access_guard.py).
    """
    user = await run_in_threadpool(_user_from_token, credentials)
    body = None
    if request.method not in access_guard.READS:
        try:
            body = await request.json()
        except ValueError:
            body = None
    account = {'email': user.email, 'role': user.role, 'organization_id': user.org_id}
    handler = request.scope.get('endpoint')
    try:
        answer = await run_in_threadpool(
            access_guard.refusal, db_manager.mongo_db, account, request.method,
            f"device_management.{getattr(handler, '__name__', '')}",
            dict(request.path_params), dict(request.query_params), body)
    except Exception as e:  # cannot tell what the caller may reach: do not guess
        logger.error(f"Access check failed for {request.url.path}: {e}")
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Authorization unavailable")
    if answer:
        raise HTTPException(status_code=answer[0], detail=answer[1])
    return user
