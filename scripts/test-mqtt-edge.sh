#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors
#
# test-mqtt-edge.sh [SOURCE_DIR] - does password MQTT through the TLS edge
# behave as it did on the broker's own listeners?
#
# Starts a throwaway Vault (dev mode), vault-agent, EMQX, the edge (nginx) and a
# stand-in for the login webhook from the files in SOURCE_DIR (default: this
# checkout). The broker's own 8884 and 8084, which devices used before the edge,
# are published next to it and give the answers to compare with. Needs docker,
# openssl and the images below; uses its own container and network names and
# publishes on 127.0.0.1 random ports, so a running install is not touched.
# Takes about 15 minutes: one case waits 11 minutes without traffic.
# Linux only (uses GNU sed -i and coreutils timeout).
set -euo pipefail

SRC="$(cd "${1:-$(dirname "${BASH_SOURCE[0]}")/..}" && pwd)"
VAULT_IMG=hashicorp/vault:1.18.3
EMQX_IMG=emqx/emqx:5.10.6
EDGE_IMG=nginx:1.30.9-alpine
PY_IMG=python:3.12-slim
SILENT_SECS="${SILENT_SECS:-660}"
P="ce-edge-test-$$"
W="$(mktemp -d)"
FAILED=0

cleanup() {
  docker rm -f -v "${P}-client" "${P}-edge" "${P}-emqx" "${P}-spare" "${P}-api" \
    "${P}-agent" "${P}-vault" >/dev/null 2>&1 || true
  docker network rm "${P}" >/dev/null 2>&1 || true
  docker run --rm -v "${W}:/w" --entrypoint /bin/sh "${VAULT_IMG}" -c 'rm -rf /w/* /w/.[!.]*' >/dev/null 2>&1 || true
  rm -rf "${W}"
}
trap cleanup EXIT

fail() { echo "FAIL: $*"; FAILED=1; }
pass() { echo "ok:   $*"; }
check() {  # name  command...
  local name="$1"; shift
  if "$@"; then pass "$name"; else fail "$name"; fi
}

R="${W}/repo"
mkdir -p "${R}/config/mongodb" "${R}/config/vault-agent/secrets-unified" "${W}/certs" "${W}/token" \
  "${W}/fakebin" "${W}/client"
cp -R "${SRC}/scripts" "${R}/"
cp "${SRC}/.env.example" "${R}/"
(cd "${SRC}" && tar -cf - config/emqx config/mqtt-edge config/vault-agent/scripts \
  config/vault-agent/templates config/vault-agent/vault-agent.hcl config/vault-policies \
  config/nginx config/apisix) | tar -xf - -C "${R}"
printf '#!/bin/sh\nexit 0\n' > "${W}/fakebin/docker"
chmod 755 "${W}/fakebin/docker"
gen() { PATH="${W}/fakebin:${PATH}" bash "${R}/scripts/generate-secrets.sh" "$@" >/dev/null 2>&1; }
get() { grep -E "^$1=" "${R}/.env" | tail -n1 | cut -d= -f2-; }
# Two names the edge answers to: the second is for the certificate renewal case.
gen --domain=edge.test
sed -i 's/^VAULT_ROOT_TOKEN=.*/VAULT_ROOT_TOKEN=root/' "${R}/.env"

docker network create "${P}" >/dev/null
docker run -d --name "${P}-vault" --network "${P}" --network-alias vault --network-alias tesa-vault \
  --cap-add IPC_LOCK -e VAULT_DEV_ROOT_TOKEN_ID=root "${VAULT_IMG}" server -dev >/dev/null
sleep 4
awk '/^step "7\/7/{exit} {print}' "${R}/scripts/init-vault-pki.sh" \
  | sed "s/^VAULT_C=tesa-vault /VAULT_C=${P}-vault /" > "${R}/scripts/pki-under-test.sh"
bash "${R}/scripts/pki-under-test.sh" >"${W}/pki.log" 2>&1 || { tail -20 "${W}/pki.log"; exit 1; }

agent() {  # (re)create vault-agent with the EMQX_CERT_* now in .env
  local a="${R}/config/vault-agent"
  docker rm -f -v "${P}-agent" >/dev/null 2>&1 || true
  docker run -d --name "${P}-agent" --network "${P}" --user 0:0 --entrypoint /bin/sh \
    -e VAULT_ADDR=http://tesa-vault:8200 -e SLEEP_SECS=43200 \
    -e EMQX_CERT_CN="$(get EMQX_CERT_CN)" -e EMQX_CERT_ALT_NAMES="$(get EMQX_CERT_ALT_NAMES)" \
    -e EMQX_CERT_IP_SANS="$(get EMQX_CERT_IP_SANS)" \
    -v "${a}/vault-agent.hcl:/vault/config.hcl:ro" -v "${a}/templates:/vault/templates:ro" \
    -v "${a}/scripts:/vault/scripts:ro" -v "${a}/secrets-unified:/vault/secrets:ro" \
    -v "${W}/token:/vault/token" -v "${W}/certs:/opt/emqx/etc/certs" \
    "${VAULT_IMG}" -c 'sh /vault/scripts/run-agent-with-autorotate.sh' >/dev/null
}
agent
for _ in $(seq 1 60); do [ -s "${W}/certs/cert-with-chain.pem" ] && [ -s "${W}/certs/vault-ca-bundle.pem" ] && break; sleep 2; done

# The login webhook: allows user dev-* with password "right" and the internal
# account, and logs what the broker told it (never the password).
BRIDGE_PW="$(get MQTT_BRIDGE_PASSWORD)"
cat > "${W}/client/webhook.py" <<'PY'
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Hook(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or "{}")
        result = "allow"
        if self.path.endswith("/emqx/auth"):
            user, password = body.get("username", ""), body.get("password")
            internal = user == "mqtt-bridge" and password == os.environ["BRIDGE_PW"]
            good = internal or (user.startswith("dev-") and password == "right")
            result = "allow" if good else "deny"
            print(json.dumps({k: body.get(k) for k in ("username", "peerhost")}), flush=True)
        else:
            internal = False
        reply = json.dumps({"result": result, "is_superuser": internal}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)

    def log_message(self, *args):
        pass


ThreadingHTTPServer(("0.0.0.0", 5566), Hook).serve_forever()
PY

# The MQTT client. The internal account (superuser) carries the messages, so the
# transport cases do not depend on topic permissions.
cat > "${W}/client/mq.py" <<'PY'
import sys
import time

import paho.mqtt.client as mqtt

CA = "/certs/vault-ca-bundle.pem"


def client(cid, user, password, transport="tcp", headers=None, keepalive=60):
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cid, transport=transport)
    c.username_pw_set(user, password)
    c.tls_set(ca_certs=CA)
    if transport == "websockets":
        c.ws_set_options(path="/mqtt", headers=headers)
    c.reconnect_delay_set(1, 5)
    c.keepalive_wanted = keepalive
    return c


def connect(c, host, port, timeout=30):
    got = []
    c.on_connect = lambda c_, u, f, rc, p=None: got.append(rc)
    c.connect(host, int(port), c.keepalive_wanted)
    c.loop_start()
    end = time.time() + timeout
    while not got and time.time() < end:
        time.sleep(0.05)
    return str(got[0]) if got else "no answer"


def main():
    mode, host, port, user, password = sys.argv[1:6]
    rest = sys.argv[6:]
    if mode in ("rc", "wsrc"):
        headers = {"X-Forwarded-For": rest[0]} if rest else None
        c = client("rc-%f" % time.time(), user, password,
                   "websockets" if mode == "wsrc" else "tcp", headers)
        print(connect(c, host, port))
        c.disconnect()
    elif mode in ("roundtrip", "wsroundtrip"):
        transport = "websockets" if mode == "wsroundtrip" else "tcp"
        n, got = int(rest[0]), set()
        sub = client("sub-%f" % time.time(), user, password, transport)
        sub.on_message = lambda c, u, m: got.add(m.payload)
        print("sub", connect(sub, host, port), file=sys.stderr)
        done = []
        sub.on_subscribe = lambda *a: done.append(1)
        sub.subscribe("edge/test", qos=1)
        while not done:
            time.sleep(0.05)
        pub = client("pub-%f" % time.time(), user, password, transport)
        print("pub", connect(pub, host, port), file=sys.stderr)
        for i in range(n):
            pub.publish("edge/test", str(i), qos=1).wait_for_publish(10)
        end = time.time() + 30
        while len(got) < n and time.time() < end:
            time.sleep(0.1)
        print(len(got))
        pub.disconnect()
        sub.disconnect()
    elif mode == "hold":  # host port user password name keepalive: log events until killed
        name, keepalive = rest[0], int(rest[1])
        c = client("hold-" + name, user, password, keepalive=keepalive)

        def say(*what):
            with open("/client/%s.log" % name, "a") as f:
                print(*what, file=f, flush=True)

        def on_connect(c_, u, f, rc, p=None):
            say("connect", rc)
            c_.subscribe("edge/hold/" + name, qos=1)

        c.on_connect = on_connect
        c.on_subscribe = lambda *a: say("subscribed")
        c.on_disconnect = lambda *a: say("disconnect")
        c.on_message = lambda c_, u, m: say("message", m.payload.decode())
        c.connect(host, int(port), keepalive)
        c.loop_forever(retry_first_connection=True)
    elif mode == "pub":  # host port user password name payload
        c = client("pub-%f" % time.time(), user, password)
        connect(c, host, port)
        c.publish("edge/hold/" + rest[0], rest[1], qos=1).wait_for_publish(10)
        c.disconnect()


main()
PY

docker run -d --name "${P}-api" --network "${P}" --network-alias tesa-api \
  -e BRIDGE_PW="${BRIDGE_PW}" -v "${W}/client:/client:ro" "${PY_IMG}" python -u /client/webhook.py >/dev/null

emqx() {
  docker run -d --name "${P}-emqx" --network "${P}" --network-alias tesa-emqx \
    -p 127.0.0.1::8884 -p 127.0.0.1::8084 \
    -v "${W}/certs:/opt/emqx/etc/certs:ro" \
    -v "${R}/config/emqx/emqx.conf:/opt/emqx/etc/emqx.conf:ro" \
    -v "${R}/config/emqx/acl.conf:/opt/emqx/etc/acl.conf:ro" \
    -v "${R}/config/emqx/auth-built-in-db-bootstrap.csv:/opt/emqx/etc/auth-built-in-db-bootstrap.csv:ro" \
    -e ERL_ZFLAGS="-ssl ssl_pem_cache_clean 10000" \
    "${EMQX_IMG}" >/dev/null
}
emqx
emqx_ready() {
  for _ in $(seq 1 90); do
    # not piped into grep -q: with pipefail its early exit fails the pipeline
    grep -q '^ssl:servertls' <<<"$(docker exec "${P}-emqx" emqx ctl listeners 2>/dev/null)" && return 0
    sleep 2
  done
  docker logs --tail 30 "${P}-emqx"; echo "FAIL: the broker did not come up"; exit 1
}
emqx_ready

# The edge, as the compose service runs it.
docker run -d --name "${P}-edge" --network "${P}" --network-alias edge.test --network-alias edge2.test \
  -p 127.0.0.1::8884 -p 127.0.0.1::8084 --stop-signal SIGTERM --ulimit nofile=65536:65536 \
  -v "${R}/config/mqtt-edge/nginx.conf:/etc/nginx/nginx.conf:ro" \
  -v "${R}/config/mqtt-edge/ffdhe2048.pem:/etc/nginx/ffdhe2048.pem:ro" \
  -v "${R}/config/mqtt-edge/40-watch-cert.sh:/docker-entrypoint.d/40-watch-cert.sh:ro" \
  -v "${W}/certs:/opt/emqx/etc/certs:ro" \
  "${EDGE_IMG}" >/dev/null
sleep 3
[ "$(docker inspect -f '{{.State.Running}}' "${P}-edge")" = true ] ||
  { docker logs "${P}-edge"; echo "FAIL: the edge did not start"; exit 1; }

docker run -d --name "${P}-client" --network "${P}" -v "${W}/client:/client" \
  -v "${W}/certs:/certs:ro" "${PY_IMG}" sleep 3600 >/dev/null
docker exec "${P}-client" pip install -q --disable-pip-version-check --root-user-action=ignore \
  paho-mqtt==2.1.0 >/dev/null
mq() {  # mode host port [args...]  with the internal account
  local mode="$1" host="$2" port="$3"; shift 3
  docker exec "${P}-client" timeout 120 python /client/mq.py "$mode" "$host" "$port" mqtt-bridge "${BRIDGE_PW}" "$@"
}
dev() {  # mode host port password [args...]  as a device, through the webhook
  local mode="$1" host="$2" port="$3" pw="$4"; shift 4
  docker exec "${P}-client" timeout 60 python /client/mq.py "$mode" "$host" "$port" dev-1 "$pw" "$@"
}
ip_of() { docker inspect -f "{{(index .NetworkSettings.Networks \"${P}\").IPAddress}}" "$1"; }
port_of() { docker port "$1" "$2/tcp" | sed -n 1p | sed 's/.*://'; }
last_login() { docker logs "${P}-api" 2>/dev/null | tail -n1; }

# --- hybrid_pub_sub
n="$(mq roundtrip edge.test 8884 100 2>/dev/null || echo error)"
check "hybrid_pub_sub: ${n} of 100 delivered" [ "$n" = 100 ]
sleep 1
check "hybrid_pub_sub: the edge log shows X25519MLKEM768" \
  grep -q ' 8884 TLSv1.3 X25519MLKEM768' <<<"$(docker logs "${P}-edge" 2>&1)"

# --- each_old_suite
connects() {  # host-port  suite
  grep -q 'Cipher is [^(]' <<<"$(echo | timeout 10 openssl s_client -connect "127.0.0.1:$1" \
    -tls1_2 -cipher "$2:@SECLEVEL=0" 2>&1)"
}
for port in 8884 8084; do
  before=0; missing=""
  for suite in $(openssl ciphers 'ALL:@SECLEVEL=0' | tr ':' ' '); do
    case "$suite" in TLS_*) continue ;; esac
    connects "$(port_of "${P}-emqx" $port)" "$suite" || continue
    before=$((before + 1))
    connects "$(port_of "${P}-edge" $port)" "$suite" || missing="${missing} ${suite}"
  done
  check "each_old_suite ${port}: ${before} suites on the broker, missing at the edge:${missing:- none}" \
    [ "$before" -gt 0 -a -z "$missing" ]
done

# --- wrong_password: the same answer as on the broker's own listener
old="$(dev rc tesa-emqx 8884 wrong 2>/dev/null || echo error)"
new="$(dev rc edge.test 8884 wrong 2>/dev/null || echo error)"
check "wrong_password: broker says '${old}', edge says '${new}'" [ "$old" = "$new" -a "$new" != Success ]

# --- peer_address: the webhook gets the client's address, not the edge's
me="$(ip_of "${P}-client")"
got="$(dev rc edge.test 8884 right 2>/dev/null || echo error)"
check "peer_address: 8884 login is ${got}" [ "$got" = Success ]
check "peer_address: 8884 webhook $(last_login)" \
  grep -q "\"peerhost\": \"${me}\"" <<<"$(last_login)"
got="$(dev wsrc edge.test 8084 right 2>/dev/null || echo error)"
check "peer_address: 8084 login is ${got}" [ "$got" = Success ]
check "peer_address: 8084 webhook $(last_login)" grep -q "\"peerhost\": \"${me}\"" <<<"$(last_login)"
# Over WebSocket too it is the connection's address, whatever the request says.
dev wsrc edge.test 8084 right 203.0.113.9 >/dev/null 2>&1 || true
check "peer_address: 8084 with X-Forwarded-For $(last_login)" grep -q "\"peerhost\": \"${me}\"" <<<"$(last_login)"

# The broker's own WSS listener gives the same answer.
dev wsrc tesa-emqx 8084 right 203.0.113.9 >/dev/null 2>&1 || true
check "peer_address: broker 8084 with X-Forwarded-For $(last_login)" grep -q "\"peerhost\": \"${me}\"" <<<"$(last_login)"

# --- wss
n="$(mq wsroundtrip edge.test 8084 10 2>/dev/null || echo error)"
check "wss: ${n} of 10 delivered over WebSocket on 8084" [ "$n" = 10 ]

# --- silent_two_hours (the wait runs while cert_renewed does its part)
check "silent_two_hours: proxy_timeout is 24h" \
  grep -q 'proxy_timeout 24h;' <<<"$(docker exec "${P}-edge" nginx -T 2>/dev/null)"
hold() {  # name keepalive host
  docker exec -d "${P}-client" python /client/mq.py hold "$3" 8884 mqtt-bridge "${BRIDGE_PW}" "$1" "$2"
  for _ in $(seq 1 60); do
    grep -q subscribed "${W}/client/$1.log" 2>/dev/null && return 0
    sleep 0.5
  done
  fail "$1: the holding client did not subscribe"
}
hold silent 10800 edge.test
silent_from=$SECONDS

# --- cert_renewed
serial() {  # container port
  local out
  out="$(echo | timeout 10 openssl s_client -connect "127.0.0.1:$(port_of "$1" "$2")" 2>/dev/null)" || true
  openssl x509 -noout -serial 2>/dev/null <<<"$out" | cut -d= -f2 || true
}
hold renew 60 edge.test
s1="$(serial "${P}-edge" 8884)"; s2="$(serial "${P}-edge" 8084)"
sum="$(sha256sum < "${W}/certs/cert-with-chain.pem")"
gen --domain=edge2.test
# keep edge.test in the certificate too: clients connected by it reconnect by it
sed -i '/^EMQX_CERT_ALT_NAMES=/ s/$/,edge.test/' "${R}/.env"
agent
for _ in $(seq 1 90); do [ "$(sha256sum < "${W}/certs/cert-with-chain.pem")" != "$sum" ] && break; sleep 1; done
wrote=$SECONDS
new1=""; new2=""
while [ $((SECONDS - wrote)) -le 30 ]; do
  new1="$(serial "${P}-edge" 8884)"; new2="$(serial "${P}-edge" 8084)"
  [ -n "$new1" ] && [ "$new1" != "$s1" ] && [ -n "$new2" ] && [ "$new2" != "$s2" ] && break
  sleep 1
done
check "cert_renewed: new serial on 8884 and 8084 after $((SECONDS - wrote))s" \
  [ -n "$new1" -a "$new1" != "$s1" -a -n "$new2" -a "$new2" != "$s2" ]
mq pub edge2.test 8884 renew after-renewal >/dev/null 2>&1 || true
sleep 3
check "cert_renewed: the connected client got the next message" grep -q 'message after-renewal' "${W}/client/renew.log"
check "cert_renewed: the connected client stayed connected" \
  [ "$(grep -c '^disconnect' "${W}/client/renew.log" || true)" = 0 ]

# --- silent_two_hours, the other half
rest=$((SILENT_SECS - (SECONDS - silent_from)))
[ "$rest" -gt 0 ] && sleep "$rest"
mq pub edge2.test 8884 silent after-silence >/dev/null 2>&1 || true
sleep 3
check "silent_two_hours: a message arrived after $((SECONDS - silent_from))s without traffic" \
  grep -q 'message after-silence' "${W}/client/silent.log"
check "silent_two_hours: the silent client stayed connected" \
  [ "$(grep -c '^disconnect' "${W}/client/silent.log" || true)" = 0 ]

# --- broker_restart: a new broker at a new address, the edge untouched
old_ip="$(ip_of "${P}-emqx")"
started="$(docker inspect -f '{{.State.StartedAt}}' "${P}-edge")"
docker rm -f -v "${P}-emqx" >/dev/null
docker run -d --name "${P}-spare" --network "${P}" "${PY_IMG}" sleep 600 >/dev/null  # takes the freed address
emqx
emqx_ready
new_ip="$(ip_of "${P}-emqx")"
for _ in $(seq 1 60); do [ "$(grep -c '^subscribed' "${W}/client/renew.log")" -ge 2 ] && break; sleep 1; done
mq pub edge2.test 8884 renew after-restart >/dev/null 2>&1 || true
sleep 3
check "broker_restart: broker moved ${old_ip} -> ${new_ip}" [ "$old_ip" != "$new_ip" ]
check "broker_restart: the client reconnected through the edge and got a message" \
  grep -q 'message after-restart' "${W}/client/renew.log"
check "broker_restart: the edge was not restarted" \
  [ "$(docker inspect -f '{{.State.StartedAt}}' "${P}-edge")" = "$started" ]

[ "${FAILED}" -eq 0 ] && echo "PASS" || { echo "RESULT: FAIL"; exit 1; }
