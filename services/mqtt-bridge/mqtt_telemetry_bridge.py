# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0

"""
TESAIoT Community Edition - MQTT Telemetry Bridge with Vault PKI Support
Subscribes to EMQX telemetry topics and forwards data to API

Data Flow: EMQX -> MQTT Bridge -> API -> MongoDB -> UI Telemetry Display
Enhanced with Vault-issued certificates for secure internal communication
"""

import paho.mqtt.client as mqtt
import base64
import json
import time
import requests
import logging
import threading
import queue
import collections
import hashlib
import hmac
import uuid
from datetime import datetime, timezone
from urllib.parse import quote
import os
import signal
import ssl
import stat
import errno
import tempfile
import ast

# Configure logging
logging.basicConfig(
    level=logging.DEBUG if os.environ.get('DEBUG', '').lower() == 'true' else logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler()  # Only console output in container
    ]
)
logger = logging.getLogger(__name__)

# Healthcheck heartbeat file: the compose healthcheck verifies its mtime is
# recent. /tmp is a tmpfs mount in the hardened (read_only) container.
HEALTH_FILE = os.environ.get('HEALTH_FILE', '/tmp/mqtt-bridge-healthy')

# Where the API token is kept between starts (a small file of the bridge's own volume).
# The API counts every login of an address, successful or not, and allows five in 15
# minutes: a bridge that logged in at each start was locked out at the sixth restart in a
# row. API_TOKEN_FILE (empty: off) names it. The file holds the token the API gave, never the password.
DEFAULT_API_TOKEN_FILE = '/var/lib/mqtt-bridge/api-token'
# A kept token file is a few hundred bytes; a larger one is not read.
MAX_TOKEN_FILE_BYTES = 16384

# Maximum accepted MQTT payload size (bytes) before parsing/logging.
MAX_PAYLOAD_BYTES = int(os.environ.get('MAX_PAYLOAD_BYTES', '1048576'))

# Readings sent to the API in one request: how many, and how many payload bytes
# (the request must stay under the API's 10 MiB).
MAX_BATCH = 100
MAX_BATCH_BYTES = 1024 * 1024
# QoS 0 messages are not held back by the broker; no more than this wait in memory.
MAX_WAITING = 10000
# Answers to devices waiting to be published; beyond this the oldest are dropped.
MAX_ANSWERS = 1000
MAX_ANSWER_TRIES = 10
ANSWER_TIMEOUT = 10
# Longer than the API's own request timeout (120 s), so a request is never sent
# again while the first one is still being served.
BATCH_TIMEOUT = 130
# A reading the API cannot take is given up after failing this many times while others went in.
MAX_FAILURES = 5
# An acknowledgement this old has reached the broker; the API is then told so (see
# services/api/api/services/relay_ingest.py, settle).
SETTLE_AFTER = 30
MAX_SETTLED = 1000


def touch_health_file():
    """Update the healthcheck heartbeat file's mtime (create if missing)."""
    try:
        with open(HEALTH_FILE, 'a'):
            os.utime(HEALTH_FILE, None)
    except OSError as e:
        logger.debug(f"Could not touch health file {HEALTH_FILE}: {e}")


def decode_jwt_exp(token):
    """Decode the `exp` claim from a JWT without verifying the signature.

    Signature verification is not needed here: the bridge only uses `exp`
    to schedule its own proactive re-authentication; the API still verifies
    the token on every request.
    Returns the exp epoch seconds, or None if it cannot be determined.
    """
    try:
        parts = token.split('.')
        if len(parts) != 3:
            return None
        payload_b64 = parts[1]
        # Restore base64url padding
        payload_b64 += '=' * (-len(payload_b64) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload_b64))
        exp = claims.get('exp')
        return int(exp) if exp is not None else None
    except (ValueError, TypeError, json.JSONDecodeError):
        return None

def fix_telemetry_payload(payload):
    """
    Fix telemetry payload by converting string representations of dictionaries
    to actual dictionary objects. This handles PSoC devices that send sensor
    data as strings instead of proper JSON objects.
    
    Args:
        payload: The telemetry data payload
        
    Returns:
        Fixed payload with proper JSON objects
    """
    if not isinstance(payload, dict):
        return payload
    
    fixed_payload = {}
    
    for key, value in payload.items():
        if isinstance(value, str) and value.strip().startswith("{") and value.strip().endswith("}"):
            # This looks like a string representation of a dictionary
            try:
                # Use ast.literal_eval for safe evaluation of Python literals
                parsed_value = ast.literal_eval(value)
                fixed_payload[key] = parsed_value
                logger.debug(f"✅ Converted string to dict for field '{key}'")
            except (ValueError, SyntaxError) as e:
                # If parsing fails, try to clean up and parse as JSON
                try:
                    # Replace single quotes with double quotes for JSON compatibility
                    json_str = value.replace("'", '"')
                    parsed_value = json.loads(json_str)
                    fixed_payload[key] = parsed_value
                    logger.debug(f"✅ Converted string to dict using JSON for field '{key}'")
                except Exception as json_error:
                    # If all parsing fails, keep the original string
                    logger.warning(f"⚠️  Could not parse string representation for field '{key}': {e}")
                    fixed_payload[key] = value
        else:
            # Keep other values as-is
            fixed_payload[key] = value
    
    return fixed_payload

def flatten_telemetry_data(data, parent_key='', sep='_'):
    """
    Flatten nested dictionary structures into flat key-value pairs.
    This is needed because the API expects flat telemetry data.
    
    Args:
        data: The nested dictionary to flatten
        parent_key: The base key for recursion
        sep: Separator to use between nested keys
        
    Returns:
        Flattened dictionary with concatenated keys
        
    Example:
        Input: {"accel": {"x": 0.1, "y": 0.2}, "temp": 25}
        Output: {"accel_x": 0.1, "accel_y": 0.2, "temp": 25}
    """
    items = []
    
    for key, value in data.items():
        new_key = f"{parent_key}{sep}{key}" if parent_key else key
        
        if isinstance(value, dict):
            # Recursively flatten nested dictionaries
            items.extend(flatten_telemetry_data(value, new_key, sep=sep).items())
        else:
            items.append((new_key, value))
    
    return dict(items)

class MQTTTelemetryBridge:
    """MQTT to API bridge for telemetry data with Vault PKI support"""
    
    def __init__(self, mqtt_host="localhost", mqtt_port=8884, api_base_url="http://localhost:5566", use_tls=True):
        self.mqtt_host = mqtt_host
        self.mqtt_port = mqtt_port  # Default to secure port 8884
        self.api_base_url = api_base_url
        self.use_tls = use_tls
        self.client = None
        self.running = False
        
        # MQTT Authentication - Use MQTT_BRIDGE_PASSWORD which matches API auth service
        self.mqtt_username = os.environ.get('MQTT_USERNAME', 'mqtt-bridge')
        self.mqtt_password = os.environ.get('MQTT_BRIDGE_PASSWORD', os.environ.get('MQTT_PASSWORD', ''))

        # API service-account credentials: REQUIRED, no insecure defaults.
        self.api_user = os.environ.get('BRIDGE_API_USER')
        self.api_password = os.environ.get('BRIDGE_API_PASSWORD')
        if not self.api_user or not self.api_password:
            raise SystemExit(
                "FATAL: BRIDGE_API_USER and BRIDGE_API_PASSWORD environment "
                "variables must be set (see .env.example). Refusing to start "
                "without API service credentials."
            )

        # API Authentication
        self.api_token = None
        self.api_token_expiry = None
        # Set from a 429's Retry-After: no login is attempted before this time.
        self.login_blocked_until = 0.0
        # Re-authenticate this many seconds before the token's exp claim.
        self.token_refresh_margin = int(os.environ.get('TOKEN_REFRESH_MARGIN_SECONDS', '300'))
        # Fallback assumed token lifetime when the JWT has no readable exp.
        self.token_fallback_ttl = int(os.environ.get('API_TOKEN_FALLBACK_TTL_SECONDS', str(23 * 60 * 60)))
        self.token_file = os.environ.get('API_TOKEN_FILE', DEFAULT_API_TOKEN_FILE)
        self.token_save_warned = False
        self.load_saved_token()
        
        # Certificate paths (when using Vault PKI)
        self.cert_dir = os.environ.get('MQTT_CERT_DIR', '/vault/certs')
        self.cert_file = os.environ.get('MQTT_CERT_FILE', f'{self.cert_dir}/server.crt')
        self.key_file = os.environ.get('MQTT_KEY_FILE', f'{self.cert_dir}/server.key')
        self.ca_file = os.environ.get('MQTT_CA_FILE', f'{self.cert_dir}/ca.crt')
        
        # A message is acknowledged to the broker only after the API has answered
        # for it. Until then it waits here, or in the broker's queue for this
        # client, also while the bridge restarts (persistent session).
        self.inbox = queue.Queue()
        self.unacked = set()  # packet ids received and not yet acknowledged
        self.session = 0      # counts broker sessions; packet ids belong to one
        self.ack_lock = threading.Lock()

        # Stats
        self.messages_received = 0
        self.messages_forwarded = 0
        self.errors = 0
        self.dropped = 0  # QoS 0 messages there was no room for
        self.ready, self.awaiting = False, set()
        self.acked_deliveries = collections.deque(maxlen=100000)  # (when, delivery)
        self.ack_queue = collections.deque()  # (topic, payload) still to publish
        
        # Setup signal handlers for certificate reload
        signal.signal(signal.SIGHUP, self.handle_cert_reload)
        
    def handle_cert_reload(self, signum, frame):
        """Handle certificate reload signal from Vault agent"""
        logger.info("🔄 Received certificate reload signal (SIGHUP)")
        if self.client and self.client.is_connected():
            logger.info("🔌 Disconnecting to reload certificates...")
            self.client.disconnect()
            # The on_disconnect callback will handle reconnection with new certs
        
    def verify_certificates(self):
        """Verify that certificate files exist and are valid"""
        if not self.use_tls:
            return True
            
        # Check if certificate files exist
        cert_files = {
            "Certificate": self.cert_file,
            "Private Key": self.key_file,
            "CA Certificate": self.ca_file
        }
        
        all_exist = True
        for name, path in cert_files.items():
            if os.path.exists(path):
                logger.info(f"✅ {name} found: {path}")
                # Check file permissions
                stat_info = os.stat(path)
                logger.debug(f"   Permissions: {oct(stat_info.st_mode)[-3:]}")
            else:
                logger.info(f"ℹ️  {name} not found: {path} - will use server-only TLS")
                all_exist = False
                
        if all_exist:
            # Verify certificate validity
            try:
                import subprocess
                # Check certificate expiration
                result = subprocess.run(
                    ['openssl', 'x509', '-enddate', '-noout', '-in', self.cert_file],
                    capture_output=True, text=True
                )
                if result.returncode == 0:
                    logger.info(f"📅 Certificate validity: {result.stdout.strip()}")
                    
                # Verify certificate chain
                result = subprocess.run(
                    ['openssl', 'verify', '-CAfile', self.ca_file, self.cert_file],
                    capture_output=True, text=True
                )
                if result.returncode == 0:
                    logger.info("✅ Certificate chain verification passed")
                else:
                    logger.warning(f"⚠️  Certificate chain verification: {result.stderr}")
                    
            except Exception as e:
                logger.warning(f"⚠️  Could not verify certificates: {e}")
                
        return all_exist
        
    def mqtt_token(self):
        """What the bridge listener takes: a token signed with the bridge password (JWT HS256)."""
        def part(value):
            return base64.urlsafe_b64encode(value).rstrip(b'=')
        signed = part(b'{"alg":"HS256","typ":"JWT"}') + b'.' + part(json.dumps({'sub': self.mqtt_username}).encode())
        signature = hmac.new(self.mqtt_password.encode(), signed, hashlib.sha256).digest()
        return (signed + b'.' + part(signature)).decode()

    def client_id(self):
        """The same after every restart and upgrade, so the broker's session is found again.

        A client that connects with the same ID takes the session over, with the
        readings waiting in it, so the ID is derived from the bridge's own
        password and is not guessable.
        """
        digest = hashlib.sha256(f"client-id:{self.mqtt_password}".encode()).hexdigest()
        return os.environ.get('MQTT_CLIENT_ID') or f"mqtt-bridge-{digest[:20]}"

    def token_owner(self):
        """Who a kept token belongs to: the API address and the account (neither is secret)."""
        return f"{self.api_base_url}|{self.api_user}"

    def password_keys(self, salt):
        """Two values from one slow salted one-way function of the password (scrypt), told apart by a
        label: a check value (kept, to see that the password is still the same) and a binding key (never
        kept). A plain hash of the password is not kept, so a leaked file cannot be tried offline cheaply,
        and the key that binds the token is not in the file, so a token put into it cannot be bound."""
        master = hashlib.scrypt(self.api_password.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=64)
        return (hashlib.sha256(b"check:" + master).digest(), hashlib.sha256(b"bind:" + master).digest())

    def token_binding(self, key, token):
        """The mark that ties a kept token to this password (only someone who knows the password can make it)."""
        return hmac.new(key, token.encode(), hashlib.sha256).digest()

    def remove_left_files(self):
        """Remove the temporary files (.api-token-*) that a start killed in the middle of a save left."""
        directory = os.path.dirname(self.token_file) or '.'
        try:
            names = os.listdir(directory)
        except OSError:
            return
        for name in names:
            if name.startswith('.api-token-'):
                path = os.path.join(directory, name)
                try:
                    if os.path.isfile(path) and not os.path.islink(path):
                        os.remove(path)
                except OSError:
                    pass

    def load_saved_token(self):
        """Use the token kept by an earlier start while it is valid: no login, so a bridge that is
        restarted several times in a row does not use up the API's login allowance.

        The API still checks the token on every request; one it refuses is dropped and the
        bridge logs in again (see api_request). Any doubt (no file, too big, damaged, not ours,
        too near its end) means a normal login, and nothing in the file can stop the bridge."""
        if not self.token_file:
            return
        self.remove_left_files()
        try:
            # never block on a pipe, never follow a link, only a regular file
            descriptor = os.open(self.token_file, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
            with os.fdopen(descriptor, 'rb') as handle:
                if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                    return
                raw = handle.read(MAX_TOKEN_FILE_BYTES + 1)
            if len(raw) > MAX_TOKEN_FILE_BYTES:
                return
            kept = json.loads(raw.decode('utf-8'))
            if not isinstance(kept, dict) or kept.get('owner') != self.token_owner():
                return
            if not {'salt', 'check', 'bind', 'token'} <= kept.keys():
                return  # a file of an older build: a normal login
            token = kept.get('token')
            if not isinstance(token, str):
                return
            salt = base64.b64decode(kept['salt'], validate=True)
            check = base64.b64decode(kept['check'], validate=True)
            bound = base64.b64decode(kept['bind'], validate=True)
            if len(salt) != 32:
                return
            wanted_check, bind_key = self.password_keys(salt)
            if not hmac.compare_digest(check, wanted_check):
                return
            if not hmac.compare_digest(bound, self.token_binding(bind_key, token)):
                return
            exp = decode_jwt_exp(token)
            if not exp or time.time() >= exp - self.token_refresh_margin:
                return
            expiry = exp - self.token_refresh_margin
        except (FileNotFoundError, NotADirectoryError):
            return
        except OSError as e:
            if e.errno != errno.ELOOP:  # ELOOP: a link where the file should be, said nowhere
                logger.warning(f"The kept API token is not used ({type(e).__name__})")
            return
        except Exception as e:  # damaged, hand-made or unreadable: log in as usual
            logger.warning(f"The kept API token is not used ({type(e).__name__})")
            return
        self.api_token = token
        self.api_token_expiry = expiry
        logger.info("🔑 Using the API token kept by the last start (no login)")

    def save_token(self):
        """Keep the token for the next start. Never fails the bridge: without a writable
        directory the next start simply logs in (said once in the log)."""
        if not self.token_file or not self.api_token:
            return
        temporary = None
        try:
            salt = os.urandom(32)
            check, bind_key = self.password_keys(salt)
            # a new file with a name nobody chose (mode 0600), in the same directory, then renamed
            descriptor, temporary = tempfile.mkstemp(dir=os.path.dirname(self.token_file) or '.', prefix='.api-token-')
            with os.fdopen(descriptor, 'w') as handle:
                json.dump({'owner': self.token_owner(), 'salt': base64.b64encode(salt).decode(),
                           'check': base64.b64encode(check).decode(),
                           'bind': base64.b64encode(self.token_binding(bind_key, self.api_token)).decode(),
                           'token': self.api_token}, handle)
            os.replace(temporary, self.token_file)
            temporary = None
        except Exception as e:
            if not self.token_save_warned:
                self.token_save_warned = True
                logger.warning(f"The API token cannot be kept for the next start ({type(e).__name__}): "
                               f"the bridge will log in at every start")
        finally:
            if temporary:
                try:
                    os.remove(temporary)
                except OSError:
                    pass

    def forget_token(self):
        """Drop the kept token (the API refused it)."""
        if not self.token_file:
            return
        try:
            os.remove(self.token_file)
        except OSError:
            pass

    def authenticate_api(self):
        """Authenticate with API and get JWT token with retry logic"""
        if time.time() < self.login_blocked_until:
            return False

        max_retries = 3
        retry_delay = 2
        
        for attempt in range(max_retries):
            try:
                auth_url = f"{self.api_base_url}/api/v1/auth/login"

                logger.info(f"🔑 Attempting API authentication (attempt {attempt + 1}/{max_retries})...")
                logger.debug(f"   Auth URL: {auth_url}")
                logger.debug(f"   Service User: {self.api_user}")

                response = requests.post(
                    auth_url,
                    json={
                        "email": self.api_user,
                        "password": self.api_password
                    },
                    timeout=10
                )

                if response.status_code == 200:
                    data = response.json()
                    self.api_token = data.get('token')
                    if not self.api_token:
                        logger.error("❌ Authentication response missing token")
                        continue

                    # Derive expiry from the JWT's own exp claim (refresh a
                    # safety margin earlier); fall back to a configurable TTL
                    # when the token carries no readable exp.
                    exp = decode_jwt_exp(self.api_token)
                    if exp:
                        self.api_token_expiry = exp - self.token_refresh_margin
                    else:
                        logger.warning("⚠️  Could not read exp claim from token; using fallback TTL")
                        self.api_token_expiry = time.time() + self.token_fallback_ttl
                    self.save_token()
                    logger.info("✅ Successfully authenticated with API")
                    logger.debug(f"   Token refresh scheduled at: {datetime.fromtimestamp(self.api_token_expiry).isoformat()}")
                    return True
                elif response.status_code == 429:
                    try:
                        retry_after = int(response.headers.get('Retry-After', 60))
                    except ValueError:
                        retry_after = 60
                    self.login_blocked_until = time.time() + retry_after
                    logger.error(f"❌ API login is rate limited for {retry_after} seconds")
                    return False
                else:
                    logger.error(f"❌ API authentication failed: {response.status_code} - {response.text}")
                    if response.status_code == 401:
                        logger.error("   Check BRIDGE_API_USER and BRIDGE_API_PASSWORD environment variables")
                    if attempt < max_retries - 1:
                        logger.info(f"   Retrying in {retry_delay} seconds...")
                        time.sleep(retry_delay)
                        retry_delay *= 2  # Exponential backoff
                    
            except requests.exceptions.Timeout:
                logger.error(f"⏰ Authentication request timed out (attempt {attempt + 1}/{max_retries})")
                if attempt < max_retries - 1:
                    time.sleep(retry_delay)
                    retry_delay *= 2
            except requests.exceptions.ConnectionError as e:
                logger.error(f"🔌 Connection error during authentication (attempt {attempt + 1}/{max_retries}): {e}")
                if attempt < max_retries - 1:
                    time.sleep(retry_delay)
                    retry_delay *= 2
            except Exception as e:
                logger.error(f"❌ Unexpected error during authentication (attempt {attempt + 1}/{max_retries}): {e}")
                if attempt < max_retries - 1:
                    time.sleep(retry_delay)
                    retry_delay *= 2
        
        logger.error(f"❌ Failed to authenticate after {max_retries} attempts")
        return False
    
    def ensure_authenticated(self):
        """Ensure we have a valid API token"""
        # Check if token exists and is not expired
        if not self.api_token or (self.api_token_expiry and time.time() >= self.api_token_expiry):
            logger.info("🔑 API token missing or expired, re-authenticating...")
            return self.authenticate_api()
        return True

    def api_request(self, method, url, json_payload, timeout=10):
        """Send an authenticated request to the API.

        On a 401 response the cached token is invalidated, authentication is
        re-run once, and the request is retried a single time.
        Returns the final requests.Response, or None when authentication failed.
        """
        if not self.ensure_authenticated():
            logger.error("❌ Failed to authenticate with API")
            return None

        for retry in range(2):
            headers = {
                'Content-Type': 'application/json',
                'Authorization': f'Bearer {self.api_token}'
            }
            response = requests.request(method, url, json=json_payload,
                                        headers=headers, timeout=timeout)
            if response.status_code == 401 and retry == 0:
                logger.warning("🔑 API returned 401 - invalidating token and re-authenticating once...")
                self.api_token = None
                self.api_token_expiry = None
                self.forget_token()
                if not self.authenticate_api():
                    logger.error("❌ Re-authentication after 401 failed")
                    return response
                continue
            return response
        return response

    def secure(self, client):
        """The bridge's user name, token and TLS settings on a client. False when TLS cannot be set."""

        # Set username and password if provided
        if self.mqtt_username and self.mqtt_password:
            logger.info(f"🔑 Using MQTT authentication with username: {self.mqtt_username}")
            client.username_pw_set(self.mqtt_username, self.mqtt_token())
        else:
            logger.warning("⚠️  MQTT_PASSWORD not set - connection may fail if broker requires authentication")

        # Configure TLS for secure connection
        if self.use_tls:
            logger.info("🔐 Configuring TLS...")

            # Check if we have client certificates
            have_client_certs = self.verify_certificates()

            # Explicit, opt-in escape hatch ONLY. Never silently disable
            # certificate verification.
            tls_insecure = os.environ.get('MQTT_TLS_INSECURE', '').lower() == 'true'

            # Hostname verification toggle. Default is OFF because the
            # vault-agent EMQX server certificate is issued with
            # EMQX_CERT_CN/EMQX_CERT_ALT_NAMES which default to
            # "localhost,mqtt.localhost" (see .env.example) — the internal
            # Docker DNS name "tesa-emqx" is NOT in the SANs, so strict
            # hostname verification would always fail in-cluster.
            # The certificate CHAIN is still fully verified against the CA
            # (cert_reqs=CERT_REQUIRED). To enable full verification, add
            # "tesa-emqx" to EMQX_CERT_ALT_NAMES and set
            # MQTT_TLS_VERIFY_HOSTNAME=true.
            verify_hostname = os.environ.get('MQTT_TLS_VERIFY_HOSTNAME', 'false').lower() == 'true'

            try:
                if tls_insecure:
                    # WARNING: no server certificate verification at all.
                    logger.warning("⚠️  MQTT_TLS_INSECURE=true - server certificate verification DISABLED. "
                                   "Do NOT use this outside isolated development environments.")
                    client.tls_set(
                        ca_certs=None,
                        certfile=self.cert_file if have_client_certs else None,
                        keyfile=self.key_file if have_client_certs else None,
                        cert_reqs=ssl.CERT_NONE,
                        tls_version=ssl.PROTOCOL_TLS_CLIENT,
                        ciphers=None
                    )
                    client.tls_insecure_set(True)
                elif os.path.exists(self.ca_file):
                    # Verify the broker certificate against the platform CA.
                    client.tls_set(
                        ca_certs=self.ca_file,
                        certfile=self.cert_file if have_client_certs else None,
                        keyfile=self.key_file if have_client_certs else None,
                        cert_reqs=ssl.CERT_REQUIRED,
                        tls_version=ssl.PROTOCOL_TLS_CLIENT,
                        ciphers=None
                    )
                    if verify_hostname:
                        client.tls_insecure_set(False)
                        logger.info("✅ TLS: CA chain + hostname verification enabled")
                    else:
                        # Chain is verified; hostname check skipped (SAN gap,
                        # see comment above). tls_insecure_set(True) with
                        # CERT_REQUIRED only disables the hostname match.
                        client.tls_insecure_set(True)
                        logger.warning("⚠️  TLS: CA chain verified, hostname verification SKIPPED "
                                       "(broker cert SANs default to localhost; add 'tesa-emqx' to "
                                       "EMQX_CERT_ALT_NAMES and set MQTT_TLS_VERIFY_HOSTNAME=true to enable)")
                    if have_client_certs:
                        logger.info("🔐 mTLS: presenting client certificate")
                        logger.info(f"   - Certificate: {self.cert_file}")
                        logger.info(f"   - Private Key: {self.key_file}")
                    logger.info(f"   - CA: {self.ca_file}")
                else:
                    # No platform CA file available: fall back to the system
                    # trust store with full verification. This will fail for
                    # a private/internal CA - fail loud instead of silently
                    # disabling verification.
                    logger.warning(f"⚠️  CA file {self.ca_file} not found - using system trust store "
                                   "with full verification. If the broker uses the internal Vault CA, "
                                   "set MQTT_CA_FILE to the CA bundle path.")
                    client.tls_set(
                        ca_certs=None,
                        certfile=None,
                        keyfile=None,
                        cert_reqs=ssl.CERT_REQUIRED,
                        tls_version=ssl.PROTOCOL_TLS_CLIENT,
                        ciphers=None
                    )
                    client.tls_insecure_set(False)

            except Exception as e:
                logger.error(f"❌ Failed to configure TLS: {e}")
                return False
        return True

    def connect_mqtt(self):
        """Connect to MQTT broker with TLS using Vault-issued certificates"""
        # Use certificate CN as client ID, or fall back to a unique identifier
        client_id = self.client_id()
        self.client = mqtt.Client(client_id=client_id, clean_session=False, manual_ack=True)
        if not self.secure(self.client):
            return False
        
        def on_connect(client, userdata, flags, rc):
            if rc == 0:
                if not flags.get('session present'):
                    self.new_session()
                protocol = "MQTTs (TLS)" if self.use_tls else "MQTT"
                logger.info(f"✅ Connected to MQTT broker at {self.mqtt_host}:{self.mqtt_port} via {protocol}")
                logger.info(f"🔐 Connection details: TLS={self.use_tls}, Port={self.mqtt_port}, Username={self.mqtt_username}")
                self.subscribe_all(client)
            else:
                logger.error(f"❌ Failed to connect to MQTT broker, return code {rc}")
                # Common return codes:
                # 1: Connection refused - incorrect protocol version
                # 2: Connection refused - invalid client identifier
                # 3: Connection refused - server unavailable
                # 4: Connection refused - bad username or password
                # 5: Connection refused - not authorized
                if rc == 4:
                    logger.error("❌ Authentication failed - check MQTT_USERNAME and MQTT_PASSWORD")
                elif rc == 5:
                    logger.error("❌ Not authorized - check user permissions")
        
        def on_disconnect(client, userdata, rc):
            self.ready = False
            # IMPORTANT: never block here - this runs on paho's network
            # thread. Reconnection is handled by paho's own loop using the
            # backoff configured via reconnect_delay_set() below.
            logger.warning(f"🔌 Disconnected from MQTT broker (rc: {rc})")
            if self.running and rc != 0:
                logger.info("🔄 paho network loop will reconnect automatically (1-2s backoff)")

        def on_message(client, userdata, msg):
            self.receive(msg)
            
        def on_subscribe(client, userdata, mid, granted_qos):
            logger.info(f"📬 Subscription confirmed with QoS {granted_qos}")
            self.subscription_answered(mid, granted_qos)
            
        self.client.on_connect = on_connect
        self.client.on_disconnect = on_disconnect
        self.client.on_message = on_message
        self.client.on_subscribe = on_subscribe

        # Automatic reconnect with exponential backoff, handled by paho's
        # network loop instead of sleeping inside the on_disconnect callback.
        # Nothing is received while the bridge is away, so the wait stays short.
        self.client.reconnect_delay_set(min_delay=1, max_delay=2)

        try:
            logger.info(f"🔌 Connecting to MQTT broker at {self.mqtt_host}:{self.mqtt_port}...")
            self.client.connect(self.mqtt_host, self.mqtt_port, 60)
            return True
        except ssl.SSLError as e:
            logger.error(f"❌ TLS/SSL connection failed: {e}")
            logger.error("   Check that the broker is configured for TLS on port 8884")
            return False
        except ConnectionRefusedError as e:
            logger.error(f"❌ Connection refused: {e}")
            logger.error(f"   Check that EMQX is running and listening on {self.mqtt_host}:{self.mqtt_port}")
            return False
        except Exception as e:
            logger.error(f"❌ MQTT connection failed: {e}")
            return False
    
    def subscribe_all(self, client):
        """Every device topic; the bridge counts as healthy once all are granted."""
        self.ready = False
        # "device" is what the PSoC devices use; "devices" is kept for older ones
        self.awaiting = {client.subscribe(f"{root}/+/{leaf}", qos=1)[1]
                         for root in ('device', 'devices')
                         for leaf in ('telemetry/+', 'telemetry', 'data/+', 'status', 'heartbeat')
                         if (root, leaf) != ('devices', 'telemetry/+')}
        logger.info("📡 Subscribing to the device telemetry, data, status and heartbeat topics")

    def subscription_answered(self, mid, granted_qos):
        if mid not in self.awaiting:
            return
        if 128 in [int(getattr(q, 'value', q)) for q in granted_qos]:
            logger.error("❌ The broker refused a subscription; the bridge is not receiving")
            return
        self.awaiting.discard(mid)
        if not self.awaiting:
            self.ready = True
            touch_health_file()

    def healthy_now(self):
        """Connected to the broker and subscribed: what the healthcheck reports."""
        return bool(self.ready and self.client and self.client.is_connected())

    def new_session(self):
        """The broker holds nothing from before: old packet ids mean nothing now."""
        with self.ack_lock:
            self.session += 1
            self.unacked.clear()

    def receive(self, msg):
        """Runs on the network thread: keep the message and return at once."""
        with self.ack_lock:
            if msg.dup and msg.mid in self.unacked:
                return  # sent again while still in hand; the first copy answers
            if msg.qos:
                self.unacked.add(msg.mid)
            session = self.session
        self.messages_received += 1
        if not msg.qos and self.inbox.qsize() >= MAX_WAITING:
            self.dropped += 1
            return
        # the key names this received message and no other
        self.inbox.put((session, msg, uuid.uuid4().hex))

    def ack(self, session, msg):
        with self.ack_lock:
            if session != self.session:
                return
            self.unacked.discard(msg.mid)
        self.client.ack(msg.mid, msg.qos)

    def take(self, batch, room=MAX_BATCH):
        """``batch`` and what is waiting behind it, as far as one request goes."""
        size = sum(len(msg.payload) for _, msg, _ in batch)
        while len(batch) < room and size < MAX_BATCH_BYTES:
            try:
                batch.append(self.inbox.get_nowait())
            except queue.Empty:
                break
            size += len(batch[-1][1].payload)
        return batch

    def send_loop(self):
        while self.running:
            try:
                batch = [self.inbox.get(timeout=1)]
            except queue.Empty:
                if self.acked_deliveries and time.monotonic() - self.acked_deliveries[0][0] >= SETTLE_AFTER:
                    self.post_readings([])
                continue
            try:
                self.forward(self.take(batch))
            except Exception as e:  # the thread must outlive one bad batch
                logger.error(f"❌ Error forwarding a batch: {e}", exc_info=True)

    def parse(self, msg):
        """(device_id, message_type, payload), or None for a message that can never be stored."""
        # Cap payload size BEFORE any parsing/logging to avoid memory
        # blow-ups and log flooding from misbehaving devices.
        if len(msg.payload) > MAX_PAYLOAD_BYTES:
            logger.warning(f"⚠️  Dropping oversize payload on {msg.topic}: "
                           f"{len(msg.payload)} bytes > MAX_PAYLOAD_BYTES={MAX_PAYLOAD_BYTES}")
            return None
        # device(s)/{device_id}/telemetry or device(s)/{device_id}/data/{sensor}
        parts = msg.topic.split('/')
        if len(parts) < 3 or parts[0] not in ['device', 'devices']:
            logger.warning(f"⚠️  Invalid topic format: {msg.topic}")
            return None
        try:
            payload = json.loads(msg.payload.decode())
        except (ValueError, RecursionError) as e:
            logger.error(f"❌ Invalid JSON in message from {parts[1]}: {e}")
            return None
        if not isinstance(payload, dict):
            logger.error(f"❌ Message from {parts[1]} is not a JSON object")
            return None
        return parts[1], parts[2], payload

    def forward(self, batch):
        """Send one batch. Returns when every message in it is acknowledged, or on stop."""
        self.send_readings(self.collect(batch))

    def collect(self, batch):
        """The readings of a batch, ready to send; every other message is dealt with here."""
        readings = []
        for session, msg, key in batch:
            parsed = self.parse(msg)
            if parsed and parsed[1] == 'telemetry':
                try:
                    body = self.telemetry_body(parsed[0], parsed[2])
                    # what cannot be sent on as JSON is a malformed reading
                    json.dumps(body, allow_nan=False)
                except Exception as e:
                    logger.error(f"❌ Cannot read the reading of {parsed[0]}: {e}")
                    receipt = parsed[2].get('receipt')
                    if isinstance(receipt, dict) and isinstance(receipt.get('log'), str) \
                            and type(receipt.get('seq')) is int:  # it never will be readable
                        self.answer([(session, msg, None)], [{'ack': {
                            'log': receipt['log'][:64], 'seq': receipt['seq'], 'why': 'bad_data'}}])
                else:
                    # "delivery" is the same when the broker delivers this message
                    # again after a restart of the bridge
                    delivery = hashlib.sha256(f"{msg.topic}|{msg.mid}|".encode() + msg.payload).hexdigest()
                    # a retained message is the broker handing over what a device sent
                    # earlier (every time this bridge subscribes): the API stores it only
                    # when it differs from the last reading of that topic
                    readings.append((session, msg, {
                        'key': key, 'delivery': delivery if msg.qos else None,
                        'redelivery': False, 'dup': bool(msg.dup and msg.qos), 'body': body,
                        'topic': msg.topic, 'retained': bool(getattr(msg, 'retain', False))}))
                    continue
            if parsed and parsed[1] == 'status':
                success = self.forward_status_to_api(parsed[0], parsed[2], retained=bool(getattr(msg, 'retain', False)))
            elif parsed and parsed[1] == 'heartbeat' and getattr(msg, 'retain', False):
                # an old heartbeat that the broker kept says nothing about now
                logger.debug(f"Retained heartbeat of {parsed[0]} not forwarded")
                self.ack(session, msg)
                continue
            elif parsed and parsed[1] == 'heartbeat':
                success = self.forward_heartbeat_to_api(parsed[0], parsed[2])
            else:
                success = False
                if parsed:
                    logger.warning(f"⚠️  Unknown message type: {parsed[1]}")
            if success:
                self.messages_forwarded += 1
            else:
                self.errors += 1
            self.ack(session, msg)
        return readings

    def post_readings(self, pending):
        """(HTTP status or None, one result per reading or None)."""
        url = f"{self.api_base_url}/api/v1/telemetry/bridge/batch"
        settled = []
        while (len(settled) < MAX_SETTLED and self.acked_deliveries
               and time.monotonic() - self.acked_deliveries[0][0] >= SETTLE_AFTER):
            settled.append(self.acked_deliveries.popleft())
        payload = {'messages': [item for _, _, item in pending]}
        if settled:
            payload['settled'] = [delivery for _, delivery in settled]
        status, results = None, None
        try:
            response = self.api_request('POST', url, payload, timeout=BATCH_TIMEOUT)
            if response is not None:
                status = response.status_code
                if status == 200:
                    results = response.json()['results']
                    if len(results) != len(pending):
                        results = None
                else:
                    logger.error(f"❌ API returned status {status} for a batch of {len(pending)}")
        except Exception as e:
            logger.error(f"❌ API not reachable: {e}")
        if results is None:
            self.acked_deliveries.extendleft(reversed(settled))  # tell it next time
        return status, results

    def one_by_one(self, pending):
        """The API cannot take the batch as a whole: find the reading it cannot take."""
        results, failed, answered = [], [], False
        for index, entry in enumerate(pending):
            status, result = self.post_readings([entry])
            if result is not None:
                answered = True
                results.append(result[0])
            elif status in (400, 413):
                results.append({'status': 'rejected', 'error': f'the API refuses this reading (status {status})'})
            else:
                if status == 500:
                    failed.append(index)
                results.append({'status': 'retry'})
        # a reading the API cannot take fails while others go in; in an outage all
        # of them fail, and none is given up
        for index in failed if answered else []:
            item = pending[index][2]
            item['failures'] = item.get('failures', 0) + 1
            if item['failures'] >= MAX_FAILURES:
                results[index] = {'status': 'rejected', 'error': 'the API cannot store this reading (status 500)'}
        return results

    def send_readings(self, pending):
        """Until the API has stored or refused every reading; an outage gives nothing up."""
        delay = 1
        while pending:
            status, results = self.post_readings(pending)
            if results is None and status in (400, 413, 500):
                for _, _, item in pending:
                    item['redelivery'] = True  # part of it may have been written
                results = self.one_by_one(pending)
            if results is not None:
                left = []
                self.answer(pending, results)  # before the broker is acknowledged
                for (session, msg, item), result in zip(pending, results):
                    if result.get('status') == 'retry':
                        left.append((session, msg, item))
                        continue
                    if result.get('status') == 'stored':
                        self.messages_forwarded += 1
                        if item['delivery']:
                            self.acked_deliveries.append((time.monotonic(), item['delivery']))
                    else:
                        self.errors += 1
                        logger.warning(f"⚠️  Not stored, {msg.topic}: {result.get('error')}")
                    self.ack(session, msg)
                if len(left) < len(pending):
                    logger.info(f"✅ Forwarded {len(pending) - len(left)} readings to API")
                    delay = 1
                pending = left
            if pending:
                if not self.running:
                    return
                for _, _, item in pending:
                    item['redelivery'] = True  # part of it may have been written
                time.sleep(delay)
                delay = min(delay * 2, 5)
                if status == 500 and len(pending) < MAX_BATCH:
                    # let newer readings in: they show whether the API or the reading is at fault
                    pending = pending + self.collect(self.take([], MAX_BATCH - len(pending)))

    def answer(self, pending, results):
        """Tell each device which of its receipts are stored, and which never will be.

        QoS 1, not retained. A reading with no answer is sent again by its device."""
        answers = {}
        for (_, msg, _), result in zip(pending, results):
            ack = result.get('ack')
            if not ack:
                continue
            topic = '/'.join(msg.topic.split('/')[:2]) + '/commands/telemetry_ack'
            why = ack.get('why')
            seqs = answers.setdefault((topic, ack.get('log'), why), [])
            if 'seq' in ack and ack['seq'] not in seqs:
                seqs.append(ack['seq'])
        for (topic, log, why), seqs in answers.items():
            body = {'log': log, 'refused' if why else 'stored': seqs}
            if why:
                body['why'] = why
            if len(self.ack_queue) >= MAX_ANSWERS:
                self.ack_queue.popleft()  # the device sends that reading again
            self.ack_queue.append((topic, json.dumps(body, separators=(',', ':'))))

    def answer_loop(self):
        """Publish the answers on a connection of their own.

        The broker asks the API whether a publish is allowed, and drops the client
        when the API cannot say. That must not be the connection readings come in
        on. After a drop the next try waits, twice as long each time."""
        client, delay, wait_until, failures = None, 0, 0, 0
        while self.running:
            if not self.ack_queue or time.monotonic() < wait_until:
                if client is not None and client.loop(0.2) != mqtt.MQTT_ERR_SUCCESS:
                    client = None  # the broker closed an idle connection
                elif client is None:
                    time.sleep(0.2)
                continue
            item = self.ack_queue[0]
            try:
                client = client or self.answer_client()
                sent = self.publish_answer(client, *item)
            except Exception as e:
                logger.warning(f"Answer not sent: {e}")
                sent = False
            if sent:
                delay = failures = 0
            else:
                client = None  # with it goes what it held: nothing is sent again behind our back
                delay = min(max(1, delay * 2), 30)
                wait_until = time.monotonic() + delay
                failures += 1
                logger.info(f"Answers wait {delay} s; {len(self.ack_queue)} held")
                if failures < MAX_ANSWER_TRIES:
                    continue
                failures = 0  # one the broker never takes must not hold the rest
            if self.ack_queue and self.ack_queue[0] is item:
                self.ack_queue.popleft()

    def answer_client(self):
        client = mqtt.Client(client_id=f"{self.client_id()}-ack", clean_session=True)
        if not self.secure(client):
            raise RuntimeError('TLS is not set up')
        client.connect(self.mqtt_host, self.mqtt_port, 60)
        deadline = time.monotonic() + ANSWER_TIMEOUT
        while not client.is_connected():
            if client.loop(0.1) != mqtt.MQTT_ERR_SUCCESS or time.monotonic() > deadline:
                raise ConnectionError('the broker did not accept the connection for answers')
        return client

    def publish_answer(self, client, topic, payload):
        """True once the broker has it."""
        info = client.publish(topic, payload, qos=1, retain=False)
        deadline = time.monotonic() + ANSWER_TIMEOUT
        while not info.is_published():
            if client.loop(0.1) != mqtt.MQTT_ERR_SUCCESS or time.monotonic() > deadline:
                return False
        return True

    def telemetry_body(self, device_id, payload):
        """The reading as POST /api/v1/telemetry takes it."""
        # "receipt" is not a sensor value: it goes beside the data, for the API to check
        has_receipt = 'receipt' in payload
        if has_receipt:
            receipt = payload['receipt']
            payload = {key: value for key, value in payload.items() if key != 'receipt'}
            try:
                json.dumps(receipt, allow_nan=False)
            except (ValueError, TypeError, RecursionError):
                receipt = None  # still there, still wrong
        # Fix the payload format for PSoC devices
        fixed_payload = fix_telemetry_payload(payload)

        # Log if any fixes were applied
        if fixed_payload != payload:
            logger.info(f"🔧 Applied format fixes for device {device_id}")
            logger.debug(f"   Original: {json.dumps(payload, indent=2)}")
            logger.debug(f"   Fixed: {json.dumps(fixed_payload, indent=2)}")

        # Flatten nested telemetry data for API compatibility
        flattened_data = flatten_telemetry_data(fixed_payload)

        # Log if flattening was needed
        if flattened_data != fixed_payload:
            logger.info(f"📊 Flattened nested telemetry data for device {device_id}")
            logger.debug(f"   Before flattening: {json.dumps(fixed_payload, indent=2)}")
            logger.debug(f"   After flattening: {json.dumps(flattened_data, indent=2)}")

        # Prepare telemetry data for general telemetry endpoint format
        api_payload = {
            "device_id": device_id,  # Required by /api/v1/telemetry endpoint
            "data": flattened_data,  # Main telemetry data
            "metadata": {
                "source": "mqtt_bridge_vault" if self.use_tls else "mqtt_bridge",
                "bridge_timestamp": datetime.now().isoformat(),
                "original_device_id": device_id,
                "pki_enabled": self.use_tls,
                "format_fixed": fixed_payload != payload,  # Track if fixes were applied
                "data_flattened": flattened_data != fixed_payload  # Track if flattening was applied
            }
        }

        # The API decides whether to trust the device's own time; without one
        # it uses the time of arrival.
        reported = payload.get('timestamp') if isinstance(payload, dict) else None
        if reported is not None:
            api_payload['device_timestamp'] = reported
        if has_receipt:
            api_payload['receipt'] = receipt
        return api_payload
    
    def forward_status_to_api(self, device_id, payload, retained=False):
        """Forward device status updates to API.

        A retained status is the last one the device sent, handed over again when
        the bridge subscribes: it must not make the device look as if it had just
        been seen, so it carries no ``last_seen``."""
        try:
            # Extract status information
            status = payload.get('status', 'unknown')
            
            # Update device status via API (device_id URL-encoded to prevent
            # path injection from attacker-controlled topic segments)
            url = f"{self.api_base_url}/api/v1/devices/{quote(device_id, safe='')}"

            api_payload = {
                "status": status,
                "metadata": payload.get('metadata', {})
            }
            if retained:
                if self.status_already_stored(url, api_payload):
                    return True  # nothing to write: the device keeps its updated_at
            else:
                # UTC with offset to ensure correct local rendering
                api_payload["last_seen"] = datetime.now(timezone.utc).isoformat()

            response = self.api_request('PUT', url, api_payload)
            if response is None:
                return False

            return response.status_code in [200, 201]
            
        except Exception as e:
            logger.error(f"❌ Error forwarding status for {device_id}: {e}")
            return False
    
    def status_already_stored(self, url, api_payload):
        """Whether the API already holds what this status update would write.

        The update writes the metadata sent (merged into the device's own) and
        ``updated_at``; the API stores neither ``status`` nor ``last_seen`` from it.
        So a retained status that the broker hands over again, and that adds
        nothing to the device's metadata, is not sent: it would only move
        ``updated_at``. The metadata is read with ``?fields=metadata``: the full
        device read counts every telemetry row of the device, and this read waits
        in front of the next reading. On any doubt (the device cannot be read,
        the answer is not what is expected) it is sent, as before."""
        try:
            response = self.api_request('GET', f"{url}?fields=metadata", None, timeout=5)
            if response is None or response.status_code != 200:
                return False
            device = response.json()
            sent = api_payload.get('metadata')
            held = device.get('metadata') if isinstance(device, dict) else None
            if not isinstance(sent, dict) or not isinstance(held, dict):
                return False
            return all(key in held and held[key] == value for key, value in sent.items())
        except Exception as e:
            logger.debug(f"Could not compare a retained status with the device: {e}")
            return False

    def forward_heartbeat_to_api(self, device_id, payload):
        """Forward device heartbeat to API"""
        try:
            # Simple heartbeat - just update last_seen (authenticated like the
            # other forwarders; device_id URL-encoded)
            url = f"{self.api_base_url}/api/v1/devices/{quote(device_id, safe='')}/heartbeat"

            api_payload = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "system": payload.get('system', {}),
                "metadata": payload.get('metadata', {})
            }

            response = self.api_request('POST', url, api_payload)
            if response is None:
                return False

            return response.status_code in [200, 201, 404]  # 404 is OK if device doesn't exist yet
            
        except Exception as e:
            logger.error(f"❌ Error forwarding heartbeat for {device_id}: {e}")
            return False
    
    def stats_worker(self):
        """Print periodic statistics"""
        while self.running:
            time.sleep(60)  # Print stats every minute
            logger.info(f"📊 Bridge Stats: Received={self.messages_received}, Forwarded={self.messages_forwarded}, Errors={self.errors}, Dropped={self.dropped}, Waiting={self.inbox.qsize()}")
            # Healthcheck heartbeat (also touched by the main loop while the
            # MQTT connection is up)
            if self.healthy_now():
                touch_health_file()
            
            # Check certificate expiration
            if self.use_tls and os.path.exists(self.cert_file):
                try:
                    import subprocess
                    result = subprocess.run(
                        ['openssl', 'x509', '-enddate', '-noout', '-in', self.cert_file],
                        capture_output=True, text=True
                    )
                    if result.returncode == 0:
                        logger.info(f"📅 Certificate status: {result.stdout.strip()}")
                except Exception:
                    pass
    
    def wait_for(self, what, attempt):
        """Call attempt() until it succeeds, pausing 1 s, doubling to 30 s.

        The bridge waits here instead of exiting. After a host reboot Docker
        starts containers without compose's depends_on order, and every new
        process logs in again, which uses up the API's per-IP login limit.
        """
        delay = 1
        while not attempt():
            pause = max(delay, self.login_blocked_until - time.time())
            logger.info(f"⏳ {what} not ready, retrying in {pause:.0f} seconds")
            time.sleep(pause)
            delay = min(delay * 2, 30)

    def start_bridge(self):
        """Start the MQTT to API bridge"""
        logger.info("🚀 Starting MQTT Telemetry Bridge with TLS Support")
        logger.info(f"📡 MQTT Broker: {self.mqtt_host}:{self.mqtt_port}")
        logger.info(f"🌐 API Base URL: {self.api_base_url}")
        logger.info(f"🔐 TLS Enabled: {self.use_tls}")
        logger.info(f"👤 MQTT Username: {self.mqtt_username}")
        
        if self.use_tls:
            logger.info(f"📁 Certificate Directory: {self.cert_dir}")
        
        # Authenticate with API first
        logger.info("🔐 Authenticating with API...")
        # ensure_authenticated: a token kept by the last start is used without a login
        self.wait_for("API login", self.ensure_authenticated)
        self.wait_for("MQTT broker", self.connect_mqtt)
            
        self.running = True
        
        # Start statistics thread
        stats_thread = threading.Thread(target=self.stats_worker, daemon=True)
        stats_thread.start()
        threading.Thread(target=self.send_loop, daemon=True).start()
        threading.Thread(target=self.answer_loop, daemon=True).start()
        
        try:
            # Start MQTT loop
            self.client.loop_start()
            
            logger.info("✅ MQTT Telemetry Bridge is running with TLS")
            logger.info("🔄 Data Flow: EMQX -> Bridge -> API -> MongoDB -> UI")
            logger.info("📱 Check telemetry in Admin Portal: https://localhost")
            logger.info(f"🔒 Using TLS on port {self.mqtt_port} with username authentication")
            logger.info("⏹️  Press Ctrl+C to stop")
            
            # Keep main thread alive; refresh the healthcheck heartbeat file
            # (~every 10s, well under the healthcheck's staleness window)
            # only while connected and subscribed.
            last_health_touch = 0.0
            while self.running:
                time.sleep(1)
                now = time.time()
                if now - last_health_touch >= 10 and self.healthy_now():
                    touch_health_file()
                    last_health_touch = now

        except KeyboardInterrupt:
            logger.info("⏹️  Received interrupt signal, stopping bridge...")
            self.stop_bridge()
            
        return True
    
    def stop_bridge(self):
        """Stop the bridge"""
        self.running = False
        if self.client:
            self.client.loop_stop()
            self.client.disconnect()
        logger.info("🛑 MQTT Telemetry Bridge stopped")

def main():
    import argparse
    
    parser = argparse.ArgumentParser(description="TESA IoT MQTT Telemetry Bridge with Vault PKI")
    parser.add_argument("--mqtt-host", default=os.environ.get('MQTT_HOST', 'localhost'), 
                       help="MQTT broker host")
    parser.add_argument("--mqtt-port", type=int, default=int(os.environ.get('MQTT_PORT', '8884')), 
                       help="MQTT broker port (secure)")
    parser.add_argument("--api-url", default=os.environ.get('API_URL', 'http://localhost:5566'), 
                       help="API base URL")
    parser.add_argument("--no-tls", action="store_true", 
                       help="Disable TLS (use plain MQTT)")
    
    args = parser.parse_args()
    
    # Override with environment variable if set
    use_tls = not args.no_tls
    if os.environ.get('MQTT_USE_TLS', '').lower() == 'false':
        use_tls = False
    
    # Override port if no-tls is specified
    mqtt_port = args.mqtt_port
    if not use_tls and mqtt_port == 8884:  # If still default secure port
        mqtt_port = 1883    # Switch to non-secure port
    
    # Create and start bridge
    bridge = MQTTTelemetryBridge(
        mqtt_host=args.mqtt_host,
        mqtt_port=mqtt_port,
        api_base_url=args.api_url,
        use_tls=use_tls
    )
    
    bridge.start_bridge()

if __name__ == "__main__":
    main()
