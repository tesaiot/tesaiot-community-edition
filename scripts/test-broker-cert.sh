#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors
#
# test-broker-cert.sh [SOURCE_DIR] - does the broker certificate follow DOMAIN?
#
# Starts a throwaway Vault (dev mode), vault-agent, EMQX and the MQTT edge
# (which serves 8884 and 8084) from the files in
# SOURCE_DIR (default: this checkout), changes DOMAIN the way `make set-domain`
# does, and reads what 8883, 8884 and 8084 present before and after. Needs
# docker, openssl and the four images; uses its own container and network names
# and publishes on 127.0.0.1 random ports, so a running install is not touched.
# Linux only (uses GNU sed -i and coreutils timeout).
set -euo pipefail

SRC="$(cd "${1:-$(dirname "${BASH_SOURCE[0]}")/..}" && pwd)"
IP=192.0.2.5
VAULT_IMG=hashicorp/vault:1.18.3
EMQX_IMG=emqx/emqx:5.10.6
EDGE_IMG=nginx:1.30.9-alpine
P="ce-cert-test-$$"
W="$(mktemp -d)"
FAILED=0

cleanup() {
  docker rm -f -v "${P}-edge" "${P}-emqx" "${P}-agent" "${P}-vault" >/dev/null 2>&1 || true
  docker network rm "${P}" >/dev/null 2>&1 || true
  docker run --rm -v "${W}:/w" --entrypoint /bin/sh "${VAULT_IMG}" -c 'rm -rf /w/* /w/.[!.]*' >/dev/null 2>&1 || true
  rm -rf "${W}"
}
trap cleanup EXIT

fail() { echo "FAIL: $*"; FAILED=1; }
pass() { echo "ok:   $*"; }

R="${W}/repo"
mkdir -p "${R}/config/mongodb" "${R}/config/vault-agent/secrets-unified" "${W}/certs" "${W}/token" "${W}/fakebin"
cp -R "${SRC}/scripts" "${R}/"
cp "${SRC}/.env.example" "${R}/"
(cd "${SRC}" && tar -cf - config/emqx config/mqtt-edge config/vault-agent/scripts config/vault-agent/templates \
  config/vault-agent/vault-agent.hcl config/vault-policies config/nginx config/apisix) | tar -xf - -C "${R}"
# generate-secrets.sh reloads a running nginx by name: give it a docker that does nothing.
printf '#!/bin/sh\nexit 0\n' > "${W}/fakebin/docker"
chmod 755 "${W}/fakebin/docker"
gen() { PATH="${W}/fakebin:${PATH}" bash "${R}/scripts/generate-secrets.sh" "$@" >/dev/null 2>&1; }
get() { grep -E "^$1=" "${R}/.env" | tail -n1 | cut -d= -f2-; }
gen
sed -i 's/^VAULT_ROOT_TOKEN=.*/VAULT_ROOT_TOKEN=root/' "${R}/.env"

docker network create "${P}" >/dev/null
docker run -d --name "${P}-vault" --network "${P}" --network-alias vault --network-alias tesa-vault \
  --cap-add IPC_LOCK -e VAULT_DEV_ROOT_TOKEN_ID=root "${VAULT_IMG}" server -dev >/dev/null
sleep 4
# The repo's own PKI setup, without its last step (that one talks to nginx).
awk '/^step "7\/7/{exit} {print}' "${R}/scripts/init-vault-pki.sh" \
  | sed "s/^VAULT_C=tesa-vault /VAULT_C=${P}-vault /" > "${R}/scripts/pki-under-test.sh"
bash "${R}/scripts/pki-under-test.sh" >"${W}/pki.log" 2>&1 || { tail -20 "${W}/pki.log"; exit 1; }

agent() {  # recreate vault-agent with the EMQX_CERT_* now in .env, as `compose up -d` does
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
docker run -d --name "${P}-emqx" --network "${P}" --network-alias tesa-emqx \
  -p 127.0.0.1::8883 \
  -v "${W}/certs:/opt/emqx/etc/certs:ro" \
  -v "${R}/config/emqx/emqx.conf:/opt/emqx/etc/emqx.conf:ro" \
  -v "${R}/config/emqx/acl.conf:/opt/emqx/etc/acl.conf:ro" \
  -v "${R}/config/emqx/auth-built-in-db-bootstrap.csv:/opt/emqx/etc/auth-built-in-db-bootstrap.csv:ro" \
  -e ERL_ZFLAGS="-ssl ssl_pem_cache_clean 10000" \
  "${EMQX_IMG}" >/dev/null

docker run -d --name "${P}-edge" --network "${P}" -p 127.0.0.1::8884 -p 127.0.0.1::8084 \
  --stop-signal SIGTERM \
  -v "${R}/config/mqtt-edge/nginx.conf:/etc/nginx/nginx.conf:ro" \
  -v "${R}/config/mqtt-edge/ffdhe2048.pem:/etc/nginx/ffdhe2048.pem:ro" \
  -v "${R}/config/mqtt-edge/40-watch-cert.sh:/docker-entrypoint.d/40-watch-cert.sh:ro" \
  -v "${W}/certs:/opt/emqx/etc/certs:ro" \
  "${EDGE_IMG}" >/dev/null

# A device certificate for the mTLS listener.
docker exec -e VAULT_ADDR=http://127.0.0.1:8200 -e VAULT_TOKEN=root "${P}-vault" \
  vault write -format=json pki-int/issue/iot-device-ecc common_name=test-device ttl=1h > "${W}/device.json"
sed -n 's/.*"certificate": "\([^"]*\)".*/\1/p' "${W}/device.json" | sed 's/\\n/\n/g' > "${W}/device.pem"
sed -n 's/.*"private_key": "\([^"]*\)".*/\1/p' "${W}/device.json" | sed 's/\\n/\n/g' > "${W}/device.key"

port() {  # 8883 is EMQX's own listener; 8884 and 8084 are served by the edge
  local c=edge; [ "$1" = 8883 ] && c=emqx
  docker port "${P}-$c" "$1/tcp" | sed -n 1p | sed 's/.*://'
}
handshake() {  # container-port  [s_client args...]
  local p="$1"; shift
  [ "$p" = 8883 ] && set -- "$@" -cert "${W}/device.pem" -key "${W}/device.key"
  echo | timeout 10 openssl s_client -connect "127.0.0.1:$(port "$p")" -showcerts "$@" 2>&1 || true
}
serial() { handshake "$1" | openssl x509 -noout -serial 2>/dev/null | cut -d= -f2 || true; }
ca_fp() { handshake "$1" | awk '/BEGIN CERT/{n++} n==2' | openssl x509 -noout -fingerprint -sha256 2>/dev/null || true; }
verifies() {  # container-port  -verify_ip|-verify_hostname  value
  grep -q 'Verify return code: 0 (ok)' <<<"$(handshake "$1" -CAfile "${W}/certs/vault-ca-bundle.pem" "$2" "$3")"
}
wait_listeners() {
  for _ in $(seq 1 60); do
    [ -n "$(serial 8883)" ] && [ -n "$(serial 8884)" ] && [ -n "$(serial 8084)" ] && return 0
    sleep 2
  done
  docker logs --tail 20 "${P}-emqx"; echo "FAIL: listeners did not come up"; exit 1
}
wait_new() {  # container-port  old-serial  (EMQX rereads changed files within a few minutes)
  local s
  while [ "$SECONDS" -lt "$DEADLINE" ]; do
    s="$(serial "$1")"
    [ -n "$s" ] && [ "$s" != "$2" ] && return 0
    sleep 5
  done
  s="$(serial "$1")"
  [ -n "$s" ] && [ "$s" != "$2" ]
}

wait_listeners
for p in 8883 8884 8084; do
  eval "s0_$p=\$(serial $p)"; eval "fp0_$p=\$(ca_fp $p)"
  verifies "$p" -verify_hostname localhost && pass "$p before: verifies for localhost" || fail "$p before: does not verify for localhost"
done

change() {  # domain  -verify_ip|-verify_hostname  value
  echo "--- set-domain $1"
  gen "--domain=$1"
  agent
  local start=$SECONDS
  DEADLINE=$((SECONDS + 300))  # one budget for all three ports
  for p in 8883 8884 8084; do
    local old new
    eval "old=\$s0_$p"
    if wait_new "$p" "$old"; then
      new="$(serial "$p")"; pass "$p serial ${old:0:12}.. -> ${new:0:12}.. after $((SECONDS - start))s"
    else
      fail "$p still presents serial ${old:0:12}.."
    fi
    verifies "$p" "$2" "$3" && pass "$p verifies for $3" || fail "$p does not verify for $3"
    eval "[ \"\$(ca_fp $p)\" = \"\$fp0_$p\" ]" && pass "$p issuing CA fingerprint unchanged" || fail "$p issuing CA fingerprint changed"
    eval "s0_$p=\$(serial $p)"
  done
}

change "${IP}" -verify_ip "${IP}"
change iot.example.com -verify_hostname iot.example.com

echo "--- restart with the same names"
agent
sleep 20
eval "[ \"\$(serial 8884)\" = \"\$s0_8884\" ]" && pass "8884 keeps its certificate" || fail "8884 issued again for no reason"

[ "${FAILED}" -eq 0 ] && echo "PASS" || { echo "RESULT: FAIL"; exit 1; }
