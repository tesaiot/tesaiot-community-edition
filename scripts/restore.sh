#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors
#
# restore.sh <backup.tar.gz> - restore config/secrets (works even with the
# stack DOWN - this is what a fresh-host restore runs FIRST), restore the
# Vault/EMQX volume snapshots, then load the MongoDB and TimescaleDB dumps
# into the running databases.
#
# Fresh-host order (see docs/en/backup-restore.md) - do not run "make up" or
# "make install" before the second restore:
#     git clone ... && cd tesaiot-community-edition
#     ./scripts/restore.sh <archive>     # lays down .env/keyfile/configs
#     make build
#     docker compose up -d vault mongodb timescaledb
#     docker compose create emqx
#     make init-db
#     ./scripts/restore.sh <archive>     # volumes and database dumps
#     make install
#
# Exit status: 0 everything came back; 2 config restored but some data is not
# loaded yet because its container is not there (the normal first pass on a
# fresh host); 1 something failed.
set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

ARCHIVE="${1:-}"
[ -n "${ARCHIVE}" ] || die "usage: restore.sh <backup.tar.gz>"
[ -f "${ARCHIVE}" ] || die "no such file: ${ARCHIVE}"

WORK="$(mktemp -d)"
TS_SWAPPING=0   # 1 while a side database for TimescaleDB exists
cleanup() {
  if [ "${TS_SWAPPING}" -eq 1 ]; then ts_cleanup; fi
  rm -rf "${WORK}"
}
trap cleanup EXIT

PENDING=""   # not loaded yet: the container is not there
FAILED=""    # tried and did not come back, or missing from the archive
pending() { PENDING="${PENDING}${PENDING:+, }$1"; }
failed()  { FAILED="${FAILED}${FAILED:+, }$1"; }

container_running() {  # name
  [ "$(docker inspect -f '{{.State.Running}}' "$1" 2>/dev/null)" = "true" ]
}

# Resolve the project-prefixed name of a named volume from the container that
# mounts it (works on stopped containers too; empty if the container is gone).
volume_of() {  # container  mount-destination
  docker inspect "$1" --format \
    '{{ range .Mounts }}{{ if eq .Destination "'"$2"'" }}{{ .Name }}{{ end }}{{ end }}' 2>/dev/null || true
}

# Copy a file over an existing one even when an earlier install left it
# read-only (the mongo keyfile is mode 0400).
put() {  # src  dst
  if [ -d "$2" ]; then warn "$2 is a directory, not a file"; return 1; fi
  if [ -f "$2" ]; then chmod u+w "$2" 2>/dev/null || true; fi
  cp -a "$1" "$2"
}

# Contents only, so an existing file keeps the mode and ACL the install gave it
# (APISIX reads its two config files through an ACL).
put_content() {  # src  dst
  if [ ! -f "$2" ]; then put "$1" "$2"; return; fi
  cat "$1" > "$2"
}

# File by file: the target directory itself may belong to another user.
put_dir() {  # src-dir  dst-dir  [copy-function]
  local f rc=0
  [ -d "$1" ] || return 0
  mkdir -p "$2" || return 1
  for f in "$1"/* "$1"/.[!.]*; do
    [ -f "$f" ] || continue
    "${3:-put}" "$f" "$2/${f##*/}" || rc=1
  done
  return "${rc}"
}

# --- MongoDB --------------------------------------------------------------
mongo_load() {  # namespace-filter
  docker exec -i tesa-mongodb sh -c \
    "mongorestore --stopOnError -u '${MROOT_USER}' -p '${MROOT_PASS}' --authenticationDatabase admin --archive --gzip --drop $1" \
    < "${WORK}/mongodb.archive.gz" >> "${WORK}/mongorestore.log" 2>&1
}

# --- TimescaleDB ----------------------------------------------------------
# The dump is restored into a new database beside the live one, which replaces
# the live one only when the restore succeeded. A failed restore therefore
# leaves the current data as it was.
ts_exec() {  # command args...   (the password stays inside the container)
  docker exec -i tesa-timescaledb sh -c \
    'PGPASSWORD="$POSTGRES_PASSWORD" PGOPTIONS="-c client_min_messages=warning" exec "$0" "$@"' "$@"
}
ts_sql() {  # database  psql-args...
  local db="$1"; shift
  ts_exec psql -U "${PG_USER}" -d "${db}" -v ON_ERROR_STOP=1 -qAt "$@" </dev/null
}
ts_db_exists() {
  [ "$(ts_sql postgres -c "SELECT 1 FROM pg_database WHERE datname = '$1'")" = "1" ]
}
ts_disconnect() {  # database
  ts_sql postgres -c "ALTER DATABASE \"$1\" ALLOW_CONNECTIONS false" \
    -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$1' AND pid <> pg_backend_pid()" >/dev/null
}
ts_cleanup() {  # put the live database back in service, drop the side one
  if ! ts_db_exists "${PG_DB}" && ts_db_exists "${PG_DB}_before_restore"; then
    ts_sql postgres -c "ALTER DATABASE \"${PG_DB}_before_restore\" RENAME TO \"${PG_DB}\"" || true
  fi
  ts_sql postgres -c "ALTER DATABASE \"${PG_DB}\" ALLOW_CONNECTIONS true" || true
  ts_sql postgres -c "DROP DATABASE IF EXISTS \"${PG_DB}_restore\" WITH (FORCE)" || true
  TS_SWAPPING=0
}
ts_restore() {  # dump-file
  local new="${PG_DB}_restore" old="${PG_DB}_before_restore" rc=0
  if ts_db_exists "${old}"; then
    warn "database ${old} is left over from an interrupted restore - check it and drop it first"
    return 1
  fi
  TS_SWAPPING=1
  ts_sql postgres -c "DROP DATABASE IF EXISTS \"${new}\" WITH (FORCE)" || return 1
  ts_sql postgres -c "CREATE DATABASE \"${new}\"" || return 1
  ts_sql "${new}" -c "CREATE EXTENSION IF NOT EXISTS timescaledb" || return 1
  ts_sql "${new}" -c "SELECT timescaledb_pre_restore()" >/dev/null || return 1
  ts_exec pg_restore -U "${PG_USER}" -d "${new}" --no-owner < "$1" || rc=1
  # Always leave restoring mode, also when pg_restore failed.
  ts_sql "${new}" -c "SELECT timescaledb_post_restore()" >/dev/null || rc=1
  [ "${rc}" -eq 0 ] || return 1

  if ts_db_exists "${PG_DB}"; then
    ts_disconnect "${PG_DB}" || return 1
    ts_disconnect "${new}" || return 1
    ts_sql postgres -c "ALTER DATABASE \"${PG_DB}\" RENAME TO \"${old}\"" || return 1
  else
    ts_disconnect "${new}" || return 1
  fi
  ts_sql postgres -c "ALTER DATABASE \"${new}\" RENAME TO \"${PG_DB}\"" || return 1
  ts_sql postgres -c "ALTER DATABASE \"${PG_DB}\" ALLOW_CONNECTIONS true" || return 1
  # The swap ended the job scheduler's session: start it again.
  ts_sql "${PG_DB}" -c "SELECT _timescaledb_functions.start_background_workers()" >/dev/null ||
    warn "TimescaleDB background jobs did not start - run: make restart s=timescaledb"
  ts_sql postgres -c "DROP DATABASE IF EXISTS \"${old}\" WITH (FORCE)" || warn "could not drop ${old}"
  TS_SWAPPING=0
}

step "1/5  Extract archive"
tar -xzf "${ARCHIVE}" -C "${WORK}"
ok "extracted to temp dir"

step "2/5  Restore config + secrets"
if [ -f "${WORK}/.env" ]; then
  if [ -f "${ENV_FILE}" ]; then
    BAK="${ENV_FILE}.bak.$(date +%s)"
    cp -a "${ENV_FILE}" "${BAK}"; chmod 600 "${BAK}"
    warn "existing .env backed up before overwrite"
  fi
  put "${WORK}/.env" "${ENV_FILE}" || die "could not restore .env"
  chmod 600 "${ENV_FILE}"
  # Everyone signs in again after a restore: the list of ended sessions is not in the archive.
  SIGNIN_SECRET="$(gen_secret 48)"
  [ "${#SIGNIN_SECRET}" -ge 32 ] || die "could not make a new JWT_SECRET"
  ( umask 077
    { grep -v '^JWT_SECRET=' "${ENV_FILE}" || true; printf 'JWT_SECRET=%s\n' "${SIGNIN_SECRET}"; } > "${ENV_FILE}.tmp" )
  mv "${ENV_FILE}.tmp" "${ENV_FILE}" || die "could not write .env"
  unset SIGNIN_SECRET
  ENV_RESTORED=1
fi
if [ -f "${WORK}/config/mongodb-keyfile" ]; then
  put "${WORK}/config/mongodb-keyfile" "${ROOT_DIR}/config/mongodb/mongodb-keyfile" || failed "mongodb keyfile"
fi
put_dir "${WORK}/config/tls" "${ROOT_DIR}/config/tls" || failed "config/tls"
put_dir "${WORK}/config/secrets-unified" "${ROOT_DIR}/config/vault-agent/secrets-unified" || failed "vault-agent AppRole"
# vault-agent writes this token itself after it logs in, so a miss is not fatal.
put_dir "${WORK}/config/token-api" "${ROOT_DIR}/config/vault-agent/token-api" ||
  warn "API token not copied - vault-agent renders a new one"
# Rendered config files (generate-secrets.sh renders these from *.tpl; the
# backup carries them so the restored .env and rendered secrets stay in sync).
if [ -d "${WORK}/config/rendered" ]; then
  put_dir "${WORK}/config/rendered/emqx"         "${ROOT_DIR}/config/emqx"         put_content || failed "EMQX config"
  put_dir "${WORK}/config/rendered/apisix"       "${ROOT_DIR}/config/apisix"       put_content || failed "APISIX config"
  put_dir "${WORK}/config/rendered/nginx-conf.d" "${ROOT_DIR}/config/nginx/conf.d" put_content || failed "nginx config"
else
  warn "no rendered configs in this backup (older archive) - run generate-secrets.sh after restoring .env"
fi
ok "config + secrets step done"

require_env_file
MROOT_USER="$(env_get MONGO_INITDB_ROOT_USERNAME)"
MROOT_PASS="$(env_get MONGO_INITDB_ROOT_PASSWORD)"
PG_USER="$(env_get POSTGRES_USER)"; PG_USER="${PG_USER:-postgres}"
PG_DB="$(env_get POSTGRES_DB)"; PG_DB="${PG_DB:-tesa_telemetry}"

step "3/5  Restore volume snapshots (vault-data, emqx-data)"
# The owning container must NOT be running while its volume is overwritten.
for spec in "tesa-vault:/vault/data:vault-data" "tesa-emqx:/opt/emqx/data:emqx-data"; do
  C="${spec%%:*}"; rest="${spec#*:}"; DEST="${rest%:*}"; LABEL="${rest##*:}"
  SNAP="${WORK}/${LABEL}.tar.gz"
  if [ ! -f "${SNAP}" ]; then
    warn "no ${LABEL}.tar.gz in backup"
    failed "${LABEL} (not in the archive)"
    continue
  fi
  VOL="$(volume_of "${C}" "${DEST}")"
  if [ -z "${VOL}" ]; then
    warn "cannot resolve the ${LABEL} volume: container ${C} does not exist yet."
    warn "${LABEL} is loaded by a later restore run."
    pending "${LABEL}"
    continue
  fi
  # Check the snapshot reads before the volume is emptied.
  if ! tar -tzf "${SNAP}" >/dev/null 2>&1; then
    failed "${LABEL} (snapshot is damaged; volume left as it was)"
    continue
  fi
  WAS_RUNNING=0
  if container_running "${C}"; then
    WAS_RUNNING=1
    log "stopping ${C} to restore its data volume..."
    docker stop "${C}" >/dev/null
  fi
  if docker run --rm -v "${VOL}:/data" -v "${WORK}:/in:ro" alpine \
    sh -c "rm -rf /data/* /data/..?* /data/.[!.]* 2>/dev/null; tar -xzf /in/${LABEL}.tar.gz -C /data"; then
    ok "${LABEL} volume restored"
    # a snapshot from before the broker had a fixed node name keeps its data under the old name
    if [ "${LABEL}" = "emqx-data" ]; then
      "${ROOT_DIR}/scripts/emqx-node-migrate.sh" dump || failed "EMQX data (node name)"
      # the broker was not running: what dump read waits in the volume until the broker is up (make up, make install or import do it)
      if [ "${WAS_RUNNING}" -eq 0 ] && docker run --rm -v "${VOL}:/data" alpine test -s /data/node-migrate.bin 2>/dev/null; then
        EMQX_IMPORT_PENDING=1
      fi
    fi
  else
    failed "${LABEL}"
  fi
  if [ "${WAS_RUNNING}" -eq 1 ]; then
    docker start "${C}" >/dev/null
    log "${C} started again"
    if [ "${C}" = "tesa-vault" ]; then log "Vault may need unsealing: make unseal"; fi
    if [ "${C}" = "tesa-emqx" ]; then "${ROOT_DIR}/scripts/emqx-node-migrate.sh" import || failed "EMQX data (node name)"; fi
  fi
done

step "4/5  Restore MongoDB"
if [ ! -f "${WORK}/mongodb.archive.gz" ]; then
  warn "no mongodb.archive.gz in backup"
  failed "MongoDB (not in the archive)"
elif ! container_running tesa-mongodb; then
  warn "tesa-mongodb is not running - MongoDB not loaded."
  pending "MongoDB"
# The accounts go last: replacing the account mongorestore is signed in with
# ends its session, and on a new database whatever follows is refused.
elif mongo_load "--nsExclude='admin.*'" && mongo_load "--nsInclude='admin.*'"; then
  ok "MongoDB restored"
else
  grep -iE 'failed|error' "${WORK}/mongorestore.log" | tail -n 5 >&2 || true
  err "mongorestore failed - MongoDB may be partly loaded; fix the cause and run the restore again"
  failed "MongoDB"
fi

step "5/5  Restore TimescaleDB"
if [ ! -f "${WORK}/timescaledb.dump" ]; then
  warn "no timescaledb.dump in backup"
  failed "TimescaleDB (not in the archive)"
elif ! container_running tesa-timescaledb; then
  warn "tesa-timescaledb is not running - TimescaleDB not loaded."
  pending "TimescaleDB"
elif ts_restore "${WORK}/timescaledb.dump"; then
  ok "TimescaleDB restored"
else
  err "TimescaleDB restore failed - the current database was left as it was"
  failed "TimescaleDB"
  if [ "${TS_SWAPPING}" -eq 1 ]; then ts_cleanup; fi
fi

# An API container made before this restore still holds the old values, and `compose restart` does not read .env
# again: recreate it now. On a new machine there is none yet, and `make install` makes it from the restored .env.
if [ "${ENV_RESTORED:-0}" -eq 1 ] && docker inspect tesa-api >/dev/null 2>&1; then
  log "recreating the API with the restored settings..."
  compose up -d --no-deps api >/dev/null || warn "the API was not recreated: run 'make up' before anyone uses it"
fi

step "Done"
if [ -n "${FAILED}" ]; then
  [ -z "${PENDING}" ] || warn "not loaded yet: ${PENDING}"
  die "restore FAILED for: ${FAILED}"
fi
if [ -n "${PENDING}" ]; then
  warn "NOT restored yet: ${PENDING}"
  warn "Next steps, then run this restore again: docs/en/backup-restore.md section 3."
  warn "On a new machine do not run 'make up' or 'make install' before that."
  if [ "${EMQX_IMPORT_PENDING:-0}" -eq 1 ]; then
    warn "EMQX: the broker was stopped, so its data from the archive (users, bans, retained messages) is not loaded yet. It is loaded by 'make up' and 'make install'; or run: bash scripts/emqx-node-migrate.sh import"
  fi
  exit 2
fi
ok "Restore complete."
if [ "${EMQX_IMPORT_PENDING:-0}" -eq 1 ]; then
  warn "EMQX: the broker was stopped, so its data from the archive (users, bans, retained messages) is not loaded yet. When the broker is up run: bash scripts/emqx-node-migrate.sh import   ('make up' and 'make install' do it too)"
fi
log "Same machine:  make restart && make unseal && make health"
log "New machine:   make install && make health"
