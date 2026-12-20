#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors
#
# Run by "make up" before any container is touched: EMQX's configuration must have
# been written by this release's "make secrets". Without it EMQX has no listener
# for the MQTT bridge (no reading would be stored) or for the MQTT edge (no device
# could connect on 8884). Changes nothing.
set -euo pipefail
CONF="$(cd "$(dirname "$0")/.." && pwd)/config/emqx/emqx.conf"

if [ -f "${CONF}" ] && grep -q '^listeners\.ssl\.bridge' "${CONF}" &&
  grep -q '^listeners\.tcp\.edge' "${CONF}" &&
  ! grep -v '^[[:space:]]*#' "${CONF}" | grep -c CHANGEME > /dev/null; then
  exit 0
fi
cat >&2 <<'MESSAGE'
make up stopped before changing anything: config/emqx/emqx.conf is missing, or
is not the one this release writes. Run:

  make secrets
  make up

"make secrets" keeps your passwords and writes emqx.conf again from
emqx.conf.tpl, replacing edits made to emqx.conf itself ("make backup" saves a copy).
MESSAGE
exit 1
