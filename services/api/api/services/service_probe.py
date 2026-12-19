# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 TESAIoT Platform contributors.

"""Reachability of the platform services, as seen from the API.

The API runs without a Docker socket, so a service's state is only known if it
answers. Each probe is one short connection; a service with no probe is
'unknown' and is left out of the health score.
"""

import os
import socket
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, wait
from typing import Callable, Dict, Optional

PROBE_TIMEOUT = 1.0
CACHE_SECONDS = 10.0

_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix='probe')
_lock = threading.Lock()
_cache: Dict[str, object] = {'at': 0.0, 'result': None}


def _tcp(host: str, port: int) -> bool:
    with socket.create_connection((host, port), timeout=PROBE_TIMEOUT):
        return True


def _redis() -> bool:
    host = os.getenv('REDIS_HOST', 'tesa-redis')
    port = int(os.getenv('REDIS_PORT', '6379'))
    password = os.getenv('REDIS_PASSWORD', '')
    commands = ([['AUTH', password]] if password else []) + [['PING']]
    payload = b''.join(
        b'*%d\r\n' % len(command)
        + b''.join(b'$%d\r\n%s\r\n' % (len(part.encode()), part.encode()) for part in command)
        for command in commands
    )
    with socket.create_connection((host, port), timeout=PROBE_TIMEOUT) as conn:
        conn.sendall(payload)
        reply = b''
        while b'+PONG' not in reply:
            chunk = conn.recv(128)
            if not chunk or reply.startswith(b'-'):
                return False
            reply += chunk
    return True


def _http_ok(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=PROBE_TIMEOUT) as response:
            return response.status == 200
    except urllib.error.HTTPError as error:
        # Vault answers 429 on a healthy standby; sealed and uninitialised do not pass
        return error.code == 429


def _probes() -> Dict[str, Callable[[], bool]]:
    vault = os.getenv('VAULT_ADDR', 'http://tesa-vault:8200').rstrip('/')
    emqx = os.getenv('EMQX_STATUS_URL', 'http://tesa-emqx:18083/status')
    return {
        'mqtt_broker': lambda: _http_ok(emqx),
        'mongodb': lambda: _tcp(os.getenv('MONGODB_HOST', 'tesa-mongodb'),
                                int(os.getenv('MONGODB_PORT', '27017'))),
        'timescaledb': lambda: _tcp(os.getenv('POSTGRES_HOST', 'tesa-timescaledb'),
                                    int(os.getenv('POSTGRES_PORT', '5432'))),
        'redis': _redis,
        'vault': lambda: _http_ok(vault + '/v1/sys/health'),
    }


def _run(probe: Callable[[], bool]) -> Dict[str, object]:
    started = time.monotonic()
    try:
        up = probe()
    except Exception:
        up = False
    elapsed = round((time.monotonic() - started) * 1000)
    return {'status': 'healthy' if up else 'down', 'response_time_ms': elapsed if up else None}


def probe_services(probes: Optional[Dict[str, Callable[[], bool]]] = None) -> Dict[str, Dict[str, object]]:
    """Return {service: {status, response_time_ms}}; cached for a few seconds."""
    use_cache = probes is None
    with _lock:
        if use_cache and _cache['result'] is not None and time.monotonic() - _cache['at'] < CACHE_SECONDS:
            return _cache['result']
        futures = {name: _pool.submit(_run, probe) for name, probe in (probes or _probes()).items()}
        # A probe that has not answered by now (slow name lookup included) is down
        wait(futures.values(), timeout=PROBE_TIMEOUT + 0.5)
        result = {
            name: future.result() if future.done() else {'status': 'down', 'response_time_ms': None}
            for name, future in futures.items()
        }
        # This process is the API: if it runs this line, it is up
        result['api_gateway'] = {'status': 'healthy', 'response_time_ms': None}
        if use_cache:
            _cache.update(at=time.monotonic(), result=result)
        return result


def health_counts(statuses) -> Dict[str, Optional[int]]:
    """Score over the services that could be checked; 'unknown' does not count."""
    known = [status for status in statuses if status != 'unknown']
    healthy = sum(1 for status in known if status == 'healthy')
    return {
        'healthy': healthy,
        'checked': len(known),
        'score': round(healthy / len(known) * 100) if known else None,
    }
