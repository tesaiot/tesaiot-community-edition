#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors
#
# test-restore-signin.sh [SOURCE_DIR] - does restore.sh make everyone sign in again?
#
# Runs restore.sh from SOURCE_DIR (default: this checkout) on a throwaway copy with a made-up archive and a stand-in
# docker, so it needs no image, no container and no running install. Checks that the restored .env carries a new
# JWT_SECRET (every other line as in the archive, mode 600) and that an existing API container is recreated.
set -euo pipefail

SRC="$(cd "${1:-$(dirname "${BASH_SOURCE[0]}")/..}" && pwd)"
W="$(mktemp -d)"
trap 'rm -rf "${W}"' EXIT
FAILED=0
ok()   { echo "ok   $*"; }
bad()  { echo "FAIL $*"; FAILED=1; }

# the stand-in docker: nothing is running; "inspect tesa-api" answers only when HAVE_API=1; every call is written down
mkdir -p "${W}/bin"
cat > "${W}/bin/docker" <<'EOF'
#!/bin/sh
echo "$*" >> "${DOCKER_LOG}"
case "$*" in
  "inspect tesa-api") [ "${HAVE_API:-0}" = 1 ] ;;
  inspect*) exit 1 ;;
  *) exit 0 ;;
esac
EOF
chmod +x "${W}/bin/docker"

# the archive: an .env with a known JWT_SECRET and the data files restore.sh expects
mkdir -p "${W}/a/config"
printf 'DOMAIN=localhost\nJWT_SECRET=old-secret-from-the-archive-0000000000000\nSECRET_KEY=kept-as-it-is\nMONGO_INITDB_ROOT_USERNAME=u\nMONGO_INITDB_ROOT_PASSWORD=p\nPOSTGRES_USER=u\nPOSTGRES_DB=t\n' > "${W}/a/.env"
: > "${W}/a/mongodb.archive.gz"; : > "${W}/a/timescaledb.dump"; : > "${W}/a/vault-data.tar.gz"; : > "${W}/a/emqx-data.tar.gz"
tar -czf "${W}/backup.tar.gz" -C "${W}/a" .

restore() {  # have-api  checkout-name
  local tree="${W}/$2"
  mkdir -p "${tree}/scripts" "${tree}/config/mongodb"
  cp "${SRC}/scripts/restore.sh" "${SRC}/scripts/lib.sh" "${tree}/scripts/"
  cp "${SRC}/docker-compose.yml" "${tree}/"
  : > "${W}/docker.log"
  RC=0
  PATH="${W}/bin:${PATH}" DOCKER_LOG="${W}/docker.log" HAVE_API="$1" \
    bash "${tree}/scripts/restore.sh" "${W}/backup.tar.gz" > "${W}/out.log" 2>&1 || RC=$?
  ENV_OUT="${tree}/.env"
}
secret() { grep '^JWT_SECRET=' "$1" | cut -d= -f2-; }

restore 1 one
[ "${RC}" = 2 ] || bad "restore ended ${RC}, expected 2 (data not loaded: nothing is running): $(tail -n 3 "${W}/out.log")"
first="$(secret "${ENV_OUT}")"
if [ "$(grep -c '^JWT_SECRET=' "${ENV_OUT}")" = 1 ] && [ "${#first}" -ge 32 ] && [ "${first}" != "$(secret "${W}/a/.env")" ]; then
  ok "the restored .env has a new JWT_SECRET"
else
  bad "the restored .env still has the archive's JWT_SECRET, or none"
fi
if diff <(grep -v '^JWT_SECRET=' "${W}/a/.env") <(grep -v '^JWT_SECRET=' "${ENV_OUT}") >/dev/null; then
  ok "every other line is as in the archive"
else
  bad "other lines of .env changed"
fi
[ "$(stat -c %a "${ENV_OUT}")" = 600 ] && ok ".env is mode 600" || bad ".env is mode $(stat -c %a "${ENV_OUT}")"
grep -q -- 'up -d --no-deps api' "${W}/docker.log" && ok "an existing API container is recreated" \
  || bad "an existing API container was not recreated"

restore 0 two
if grep -q -- 'up -d --no-deps api' "${W}/docker.log"; then bad "a new machine has no API container, yet one was started"
else ok "a new machine starts no container"; fi
[ "$(secret "${ENV_OUT}")" != "${first}" ] && ok "each restore makes its own secret" || bad "two restores made the same secret"

[ "${FAILED}" = 0 ] && echo "test-restore-signin: all passed" || echo "test-restore-signin: FAILED"
exit "${FAILED}"
