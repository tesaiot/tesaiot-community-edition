#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors
#
# pqc-check.sh HOST [CA_FILE] - which key exchanges do CE's TLS ports accept?
#
# Prints one line per port, for example
#   443 hybrid=yes x25519=yes p256=yes tls1.2=yes
# and exits 1 if any answer on any port is "no". "hybrid" is X25519MLKEM768.
# Each answer is one connection that offers only that choice.
#
# With CA_FILE (the installation's ca-chain.pem) the server certificate must
# also verify against it for HOST; without it the certificate is not checked.
#
# Uses the computer's openssl when it is 3.5 or newer. Otherwise it runs curl in
# a throwaway nginx:1.30.9-alpine container on the host network (needs docker).
set -euo pipefail

HOST="${1:-}"
CA="${2:-}"
[ -n "$HOST" ] || { echo "usage: $0 HOST [CA_FILE]" >&2; exit 2; }
[ -z "$CA" ] || [ -r "$CA" ] || { echo "$0: cannot read $CA" >&2; exit 2; }

PORTS="443 9444 8884 8084"
IMAGE=nginx:1.30.9-alpine

have_openssl() {
  local v
  v="$(openssl version 2>/dev/null | awk '$1 == "OpenSSL" {print $2}')" || return 1
  case "$v" in
    3.[5-9].*|3.[1-9][0-9].*|[4-9].*) return 0 ;;
    *) return 1 ;;
  esac
}

# offer PORT openssl-args... : does a connection with only this choice succeed?
via_openssl() {
  local port="$1" out verify=()
  shift
  if [ -n "$CA" ]; then
    verify=(-CAfile "$CA" -verify_return_error)
    case "$HOST" in
      *[!0-9.]*) verify+=(-verify_hostname "$HOST") ;;
      *) verify+=(-verify_ip "$HOST") ;;
    esac
  fi
  out="$(timeout 10 openssl s_client -connect "$HOST:$port" -brief \
    ${verify[@]+"${verify[@]}"} "$@" </dev/null 2>&1)" || true
  # -verify_return_error ends the handshake when the certificate does not verify.
  grep -q "CONNECTION ESTABLISHED" <<<"$out"
}

# The same question with curl. Most of its exit codes say nothing here: an MQTT
# port closes an HTTP request after a handshake that went fine.
via_curl() {
  local port="$1" out rc=0 trust=(-k) mount=()
  shift
  if [ -n "$CA" ]; then
    trust=(--cacert /ca.pem)
    mount=(-v "$(cd "$(dirname "$CA")" && pwd)/$(basename "$CA"):/ca.pem:ro")
  fi
  out="$(docker run --rm --network host ${mount[@]+"${mount[@]}"} "$IMAGE" \
    curl -sv --max-time 10 -o /dev/null "${trust[@]}" "$@" "https://$HOST:$port/" 2>&1)" || rc=$?
  # 35: handshake failed, 51 and 60: the certificate does not verify.
  case $rc in 35|51|60) return 1 ;; esac
  grep -q "SSL connection using" <<<"$out"
}

if have_openssl; then
  check() {
    local port="$1"
    case "$2" in
      hybrid) via_openssl "$port" -groups X25519MLKEM768 ;;
      x25519) via_openssl "$port" -groups X25519 ;;
      p256)   via_openssl "$port" -groups P-256 ;;
      tls1.2) via_openssl "$port" -tls1_2 ;;
    esac
  }
else
  docker image inspect "$IMAGE" >/dev/null 2>&1 || docker pull -q "$IMAGE" >/dev/null ||
    { echo "$0: needs OpenSSL 3.5 or docker with $IMAGE" >&2; exit 2; }
  check() {
    local port="$1"
    case "$2" in
      hybrid) via_curl "$port" --curves X25519MLKEM768 ;;
      x25519) via_curl "$port" --curves X25519 ;;
      p256)   via_curl "$port" --curves P-256 ;;
      tls1.2) via_curl "$port" --tlsv1.2 --tls-max 1.2 ;;
    esac
  }
fi

status=0
for port in $PORTS; do
  line="$port"
  for kind in hybrid x25519 p256 tls1.2; do
    if check "$port" "$kind"; then answer=yes; else answer=no; status=1; fi
    line="$line $kind=$answer"
  done
  echo "$line"
done
exit $status
