#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors
#
# nginx reads its certificate once. vault-agent rewrites the broker certificate
# on renewal and on `make set-domain`, so look every 10 s and reload when it
# changed. A reload keeps the connections that are open.
set -eu
certs=/opt/emqx/etc/certs
sum() { cat "$certs/cert-with-chain.pem" "$certs/key.pem" 2>/dev/null | sha256sum; }
loaded="$(sum)"
(
  while sleep 10; do
    now="$(sum)"
    [ "$now" = "$loaded" ] && continue
    # The certificate and the key are written one after the other: -t refuses a
    # pair that does not match yet, and the next round tries again.
    if nginx -t -q && nginx -s reload; then loaded="$now"; fi
  done
) &
