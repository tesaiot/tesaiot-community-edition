# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""A device's MQTT session, as the broker reports it, on devices.connection_status.

The auth webhook writes 'connected' at CONNECT, and the broker publishes every
session's start and end on $SYS. This listener writes them.

Each write is one conditional update keyed on the session's connected_at
(broker_session_ms): the end of an older session never overwrites a newer one,
and a second API worker or a repeated event writes the same thing. A takeover
(the same client id connecting again) is not an end.

A session that ended while no listener was subscribed is settled on the next
subscription against the broker's client list, which needs EMQX_API_KEY and
EMQX_API_SECRET. Without them such a device keeps its old status until it
connects again.
"""

import json
import logging
import os
import re
import sys
import threading
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from ..core.database import get_db

logger = logging.getLogger(__name__)

FILTERS = ('$SYS/brokers/+/clients/+/connected', '$SYS/brokers/+/clients/+/disconnected')
MAX_BODY_BYTES = 4096
# A client id the broker's auth accepts for a platform service (utils.reserved_names).
CLIENT_ID_PREFIX = 'service-mqtt-bridge-presence-'
# An MQTT API token is not a device, and its name is not logged.
TOKEN_PREFIX = 'tesa_mqtt_'
TAKEOVER_REASONS = ('takenover', 'discarded')

# A device heard from this recently is not marked disconnected on the client list's
# word: it may hold its session under a client id other than the ones we ask about.
RECENTLY_SEEN = timedelta(minutes=2)
# HTTPS holds no session: a device counts as connected while it reports that way.
HTTPS_ONLINE = timedelta(minutes=5)
CLOCK_AHEAD = timedelta(minutes=1)

_TOPIC = re.compile(r'\$SYS/brokers/[^/]+/clients/([^/]{1,128})/(connected|disconnected)')
_reconciling = threading.Lock()
_client = None


def _ms(body, name):
    value = body.get(name)
    return value if type(value) is int and 0 < value < 1 << 53 else None


def read_event(topic, payload):
    """(client id, {'connected', 'at_ms', 'session_ms'}), or None for an event that says nothing."""
    match = _TOPIC.fullmatch(topic or '')
    if not match or not payload or len(payload) > MAX_BODY_BYTES:
        return None
    client_id, connected = match.group(1), match.group(2) == 'connected'
    try:
        body = json.loads(bytes(payload).decode('utf-8'))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(body, dict):
        return None
    if client_id.startswith(TOKEN_PREFIX) or str(body.get('username') or '').startswith(TOKEN_PREFIX):
        return None
    if not connected and str(body.get('reason', '')).lower() in TAKEOVER_REASONS:
        return None
    at_ms = _ms(body, 'connected_at' if connected else 'disconnected_at') or _ms(body, 'ts')
    if at_ms is None:
        return None
    # the start of the session this event is about, when the broker says it
    session_ms = at_ms if connected else _ms(body, 'connected_at') or at_ms
    return client_id, {'connected': connected, 'at_ms': at_ms, 'session_ms': session_ms}


def _find_device(db, client_id):
    """The record a client id names, as CONNECT finds it: device_id, else the Trust M UID."""
    device = db.devices.find_one({'device_id': client_id}, {'_id': 1})
    if device:
        return device
    spellings = list({client_id, client_id.lower(), client_id.upper()})
    named = list(db.devices.find({'trustm_uid': {'$in': spellings}}, {'_id': 1}))
    return named[0] if len(named) == 1 else None  # two records with one UID: neither


def record_session(client_id, event):
    """Write one session fact; False when it changes nothing."""
    db = get_db()
    device = _find_device(db, client_id)
    if not device:
        return False
    changes = {'broker_session_ms': event['session_ms']}
    if event['connected']:
        changes['connection_status'] = 'connected'
        older = '$lt'  # a late start of a session already ended stays ended
    else:
        changes['connection_status'] = 'disconnected'
        changes['last_disconnected'] = datetime.fromtimestamp(event['at_ms'] / 1000, tz=timezone.utc)
        older = '$lte'
    not_newer = {'$or': [{'broker_session_ms': {'$exists': False}},
                         {'broker_session_ms': {older: event['session_ms']}}]}
    return db.devices.update_one({'_id': device['_id'], **not_newer}, {'$set': changes}).modified_count > 0


def _within(value, window, now):
    """Whether a stored time is within ``window`` before now; a time far ahead proves nothing."""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace('Z', '+00:00'))
        except ValueError:
            return False
    if not isinstance(value, datetime):
        return False
    age = now - (value if value.tzinfo else value.replace(tzinfo=timezone.utc))
    return -CLOCK_AHEAD <= age < window


def shown_status(device, now=None):
    """The connection_status a device answers with: 'connected' or 'disconnected'.

    https_last_seen is written where a device's own credential is accepted over
    HTTPS. A device whose record says api_key has no other way in, so anything it
    was heard by counts.
    A 'connected' the broker never confirmed (by an event or by its client list),
    such as one recorded before this listener existed, counts only while the device
    is heard.
    """
    now = now or datetime.now(timezone.utc)
    only_https = str(device.get('auth_mode') or '').lower() == 'api_key'
    fields = ('https_last_seen', 'last_seen') if only_https else ('https_last_seen',)
    if any(_within(device.get(name), HTTPS_ONLINE, now) for name in fields):
        return 'connected'
    if only_https or device.get('connection_status') != 'connected':
        return 'disconnected'
    confirmed = device.get('broker_session_ms') or device.get('connection_confirmed')
    return 'connected' if confirmed or _within(device.get('last_seen'), HTTPS_ONLINE, now) else 'disconnected'


def reconcile():
    """Mark 'disconnected' every MQTT device recorded as connected that the broker
    holds no session for. Returns how many were changed."""
    key, secret = os.getenv('EMQX_API_KEY'), os.getenv('EMQX_API_SECRET')
    if not (key and secret):
        logger.info('Device presence: EMQX_API_KEY is not set; a device that left while the API was not '
                    'listening is corrected when it next connects')
        return 0
    import requests  # here, not at the top: this module is also loaded where it is not installed
    url = (os.getenv('EMQX_API_URL') or 'http://tesa-emqx:18083/api/v5').rstrip('/')
    started = datetime.now(timezone.utc)
    started_ms = int(started.timestamp() * 1000)
    db = get_db()
    changed = 0
    rows = db.devices.find({'connection_status': 'connected', 'auth_mode': {'$ne': 'api_key'}},
                           {'device_id': 1, 'trustm_uid': 1, 'last_seen': 1})
    for device in list(rows):
        uid = device.get('trustm_uid')
        client_ids = [device.get('device_id')] + ([uid, uid.upper(), uid.lower()] if uid else [])
        client_ids = list(dict.fromkeys(c for c in client_ids if c))
        if not client_ids:
            continue
        held = False
        for client_id in client_ids:
            try:
                response = requests.get(f"{url}/clients/{quote(client_id, safe='')}", auth=(key, secret), timeout=5)
                if response.status_code == 404:
                    continue
                if response.status_code != 200:
                    logger.warning(f'Device presence: the broker client list answered HTTP {response.status_code}')
                    return changed
                held = response.json().get('connected') is not False
            except (requests.RequestException, ValueError) as error:
                logger.warning(f'Device presence: the broker client list did not answer ({type(error).__name__})')
                return changed
            if held:
                break
        if held:
            db.devices.update_one({'_id': device['_id'], 'connection_status': 'connected'},
                                  {'$set': {'connection_confirmed': True}})
        elif not _within(device.get('last_seen'), RECENTLY_SEEN, started):
            # a session that began while we asked wins
            not_newer = {'$or': [{'broker_session_ms': {'$exists': False}},
                                 {'broker_session_ms': {'$lt': started_ms}}]}
            changed += db.devices.update_one(
                {'_id': device['_id'], 'connection_status': 'connected', **not_newer},
                {'$set': {'connection_status': 'disconnected'}}).modified_count
    logger.info(f'Device presence: {changed} device(s) set to disconnected from the broker client list')
    return changed


def _reconcile_once():
    if not _reconciling.acquire(blocking=False):
        return
    try:
        reconcile()
    except Exception as error:
        logger.error(f'Device presence: reconcile failed ({type(error).__name__})')
    finally:
        _reconciling.release()


def _on_connect(client, userdata, flags, rc, *_):
    if rc == 0:
        client.subscribe([(topic, 1) for topic in FILTERS])
    else:
        logger.warning(f'Device presence: the broker refused the connection ({rc}); trying again')


def _on_subscribe(client, userdata, mid, granted_qos, *_):
    if any(int(getattr(code, 'value', code)) >= 128 for code in granted_qos):
        logger.error('Device presence: the broker refused the $SYS subscription; status will not update')
        return
    logger.info('Device presence: listening for device sessions')
    threading.Thread(target=_reconcile_once, name='device-presence-reconcile', daemon=True).start()


def _on_message(client, userdata, message):
    try:
        event = read_event(message.topic, message.payload)
        if event:
            record_session(*event)
    except Exception as error:
        logger.error(f'Device presence: an event was not recorded ({type(error).__name__})')


def start_listener():
    """One listener per API process, on the broker connection the commands use.

    Never raises and never waits for the broker. DEVICE_PRESENCE_LISTEN=0 turns it off.
    """
    global _client
    if _client is not None or os.getenv('DEVICE_PRESENCE_LISTEN', '1') == '0' or 'pytest' in sys.modules:
        return _client
    password = os.getenv('MQTT_PASSWORD')
    if not password:
        logger.warning('Device presence: MQTT_PASSWORD is not set; device status will not update')
        return None
    try:
        import paho.mqtt.client as mqtt  # here for the same reason as requests in reconcile()
        client = mqtt.Client(client_id=CLIENT_ID_PREFIX + uuid.uuid4().hex[:8])
        client.username_pw_set(os.getenv('BRIDGE_MQTT_USERNAME', 'bridge-user'), password)
        client.on_connect = _on_connect
        client.on_subscribe = _on_subscribe
        client.on_message = _on_message
        client.reconnect_delay_set(min_delay=1, max_delay=30)
        client.connect_async(os.getenv('TESA_MQTT_BROKER_HOST', 'tesa-emqx'),
                             int(os.getenv('TESA_MQTT_BROKER_PORT', '1883')), 60)
        client.loop_start()
        _client = client
    except Exception as error:
        logger.error(f'Device presence: the listener did not start ({type(error).__name__})')
    return _client
