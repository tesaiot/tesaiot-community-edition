#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors
#
# check-env-mode.sh - keeps .env readable by its owner only (0600) and says so
# when it changes the mode. Silent when the mode is already right or there is no
# .env yet. Run by `make up` and `make doctor`.
set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

[ -f "${ENV_FILE}" ] || exit 0
# find -perm is the same on GNU and BSD; stat's format flag is not.
if [ -z "$(find "${ENV_FILE}" -maxdepth 0 -perm 600)" ]; then
  if chmod 600 "${ENV_FILE}"; then
    warn ".env could be read by other users on this host; its mode is now 0600 (owner only)."
  else
    warn ".env can be read by other users on this host and its mode could not be changed. Run: chmod 600 ${ENV_FILE}"
  fi
fi
