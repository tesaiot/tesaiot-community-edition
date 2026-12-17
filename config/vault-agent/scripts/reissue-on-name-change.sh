#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# TESAIoT Community Edition — issue the broker certificate again when the names
# it must carry have changed.
#
# vault-agent's pkiCert keeps the certificate already at its destination for as
# long as it has not expired, whatever EMQX_CERT_CN / ALT_NAMES / IP_SANS now
# say. Without this, `make set-domain` recreates the agent and the broker goes on
# presenting the old names on 8883/8884/8084. Removing the two bundles makes the
# agent issue fresh ones; the certificate EMQX is serving stays in place until
# the new one is written over it. The issuing CA does not change.
#
# Runs in the hashicorp/vault image: busybox sh only.
set -eu

CERT_DIR="${CERT_DIR:-/opt/emqx/etc/certs}"
STAMP="${CERT_DIR}/issued-for"
NAMES="${EMQX_CERT_CN:-}|${EMQX_CERT_ALT_NAMES:-}|${EMQX_CERT_IP_SANS:-}"

[ -d "${CERT_DIR}" ] || exit 0
# No stamp: either a first install (nothing to remove) or an upgrade, where the
# certificate on disk may already be stale, so issue once more.
if [ "$(cat "${STAMP}" 2>/dev/null || true)" != "${NAMES}" ]; then
  if [ -f "${CERT_DIR}/emqx-bundle.pem" ] || [ -f "${CERT_DIR}/emqx-ecdsa-bundle.pem" ]; then
    echo "[reissue] certificate names changed - issuing the broker certificate again"
  fi
  rm -f "${CERT_DIR}/emqx-bundle.pem" "${CERT_DIR}/emqx-ecdsa-bundle.pem"
  printf '%s\n' "${NAMES}" > "${STAMP}"
fi
