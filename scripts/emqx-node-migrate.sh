#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors
#
# emqx-node-migrate.sh - keep the broker's stored data when its node name changes.
#
# Until 1.5.1 EMQX named itself after the container's address (emqx@172.19.0.9)
# and kept its data in a directory of that name, so a new address meant a new,
# empty directory: dashboard users, built-in authentication and ACL rows and
# bans were gone. docker-compose.yml now sets the name (EMQX_NODE__NAME=
# emqx@127.0.0.1). This script moves the data once and never deletes the old
# directory.
#
#   dump          before the broker starts under the new name (it is stopped here
#                 if it runs): save retained messages held in memory, read the
#                 data of the newest old-named directory of the emqx-data volume,
#                 put both in a file in that volume and in backups/. Does nothing
#                 when there is no old directory or the new name has one already.
#   import        broker running under the new name: load that file, delete it.
#   import FILE   load a saved file (after going back to an older release).
#   export FILE   write the data of the running broker to FILE (before going back).
#
# Messages say how many rows moved, never what is in them.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"   # also right for the copy in .git/
log()  { printf '[*] %s\n' "$*"; }
ok()   { printf '[ok] %s\n' "$*"; }
warn() { printf '[!] %s\n' "$*" >&2; }
die()  { printf '[x] %s\n' "$*" >&2; exit 1; }

PIN="emqx@127.0.0.1"
C=tesa-emqx
OUT=/opt/emqx/data/node-migrate.bin
TABLES="[emqx_admin, emqx_authn_mnesia, emqx_authn_scram_mnesia, emqx_acl, emqx_banned, emqx_banned_rules, emqx_retainer_message]"

volume() {
  docker inspect "${C}" --format '{{ range .Mounts }}{{ if eq .Destination "/opt/emqx/data" }}{{ .Name }}{{ end }}{{ end }}' 2>/dev/null || true
}
image() { docker inspect "${C}" --format '{{.Config.Image}}' 2>/dev/null; }
running() { [ "$(docker inspect -f '{{.State.Running}}' "${C}" 2>/dev/null || echo false)" = true ]; }

# a throw-away container of the broker's own image with the data volume, as the broker's user
helper() {  # script
  docker run --rm -u emqx --entrypoint sh -v "${VOL}:/opt/emqx/data" "${IMG}" -c "$1"
}

wait_up() { for _ in $(seq 1 60); do docker exec "${C}" emqx ctl status >/dev/null 2>&1 && return 0; sleep 2; done; return 1; }

dump() {
  docker inspect "${C}" >/dev/null 2>&1 || { log "no ${C} container yet: nothing to move"; return 0; }
  VOL="$(volume)"; IMG="$(image)"
  [ -n "${VOL}" ] || { log "no emqx-data volume: nothing to move"; return 0; }
  if helper "test -d /opt/emqx/data/mnesia/${PIN}" 2>/dev/null; then
    log "the broker data already has its fixed name (${PIN})"; return 0
  fi
  local old
  old="$(helper 'cd /opt/emqx/data/mnesia 2>/dev/null || exit 0
    for d in emqx@*; do [ -d "$d" ] || continue
      echo "$(find "$d" -type f -printf "%T@\n" | sort -n | tail -n1) $d"; done | sort -n | tail -n1 | cut -d" " -f2' || true)"
  if [ -z "${old}" ]; then log "no old broker data directory: nothing to move"; return 0; fi
  if running; then
    # retained messages were kept in memory until 1.5.1: they are only in the running broker
    helper "rm -f ${OUT}"
    if docker exec "${C}" emqx eval 'file:write_file("'"${OUT}"'", term_to_binary([{emqx_retainer_message, ets:tab2list(emqx_retainer_message)}])).' >/dev/null 2>&1; then
      log "retained messages saved from the running broker"
    else
      warn "the retained messages of the running broker could not be saved"
    fi
    log "stopping ${C} (it comes back with the fixed node name)"; docker stop -t 60 "${C}" >/dev/null
  fi
  log "reading the broker data of ${old}"
  # a bare Erlang VM with that node name only as a directory name: no broker, no address needed
  helper "
    ERL=\$(ls /opt/emqx/erts-*/bin/erl); M=\$(ls -d /opt/emqx/lib/mnesia-*/ebin); REL=\$(ls -d /opt/emqx/releases/*/ | sed -n 1p)
    \$ERL -noshell -boot \${REL}start_clean -boot_var ERTS_LIB_DIR /opt/emqx/lib -pa \$M -name '${old}' -setcookie migrate \
      -mnesia dir '\"/opt/emqx/data/mnesia/${old}\"' -eval '
        ok = mnesia:start(),
        Have = [T || T <- ${TABLES}, lists:member(T, mnesia:system_info(tables))],
        ok = mnesia:wait_for_tables(Have, 60000),
        Data = [{T, ets:tab2list(T)} || T <- Have],
        Saved = case file:read_file(\"${OUT}\") of {ok, B} -> binary_to_term(B); _ -> [] end,
        ok = file:write_file(\"${OUT}\", term_to_binary(Saved ++ Data)),
        io:format(\"rows: ~p~n\", [[{T, length(Rs)} || {T, Rs} <- Saved ++ Data]]),
        mnesia:stop(), halt(0).' 2>&1 | tail -n 5
    test -s ${OUT}" || die "could not read the broker data of ${old}; nothing was changed (it is still in the emqx-data volume)"
  local copy; copy="${ROOT_DIR}/backups/emqx-node-migrate-$(date +%Y%m%d-%H%M%S).bin"
  mkdir -p "${ROOT_DIR}/backups"; (umask 077; helper "cat ${OUT}" > "${copy}")
  # what going back to an older release needs
  if [ -d "${ROOT_DIR}/.git" ]; then cp "${BASH_SOURCE[0]}" "${ROOT_DIR}/.git/emqx-node-migrate.sh"; printf '%s\n' "${copy}" > "${ROOT_DIR}/.git/emqx-node-migrate.last"; fi
  ok "broker data read (copy: ${copy}); it is loaded when the broker is up under ${PIN}"
}

load() {  # shell-quoted container path of the file
  docker exec "${C}" emqx eval '{ok, B} = file:read_file("'"$1"'"),
    [[mria:dirty_write(T, R) || R <- Rs] || {T, Rs} <- binary_to_term(B)],
    [{X, mnesia:table_info(X, size)} || X <- [emqx_admin, emqx_authn_mnesia, emqx_acl, emqx_banned, emqx_retainer_message]].' | tail -n1
}

import_() {
  local file="${1:-}"
  wait_up || die "${C} does not answer"
  if [ -n "${file}" ]; then
    [ -f "${file}" ] || die "no such file: ${file}"
    docker cp "${file}" "${C}:/tmp/node-import.bin" >/dev/null
    log "loading ${file}"
    load /tmp/node-import.bin || die "loading failed"
    docker exec -u 0 "${C}" rm -f /tmp/node-import.bin
  else
    docker exec "${C}" test -s "${OUT}" 2>/dev/null || return 0
    log "loading the broker data"
    load "${OUT}" || die "loading failed; the file stays in the emqx-data volume (${OUT}) and in backups/"
    docker exec "${C}" rm -f "${OUT}"
  fi
  ok "broker data loaded"
}

export_() {
  local file="${1:-}"
  [ -n "${file}" ] || die "usage: emqx-node-migrate.sh export FILE"
  wait_up || die "${C} does not answer"
  docker exec "${C}" emqx eval 'T = [X || X <- '"${TABLES}"', lists:member(X, mnesia:system_info(tables))],
    file:write_file("/tmp/node-export.bin", term_to_binary([{X, ets:tab2list(X)} || X <- T])),
    [{X, mnesia:table_info(X, size)} || X <- T].' | tail -n1
  (umask 077; docker cp "${C}:/tmp/node-export.bin" "${file}" >/dev/null); chmod 600 "${file}"
  docker exec -u 0 "${C}" rm -f /tmp/node-export.bin
  ok "broker data written to ${file} (it holds password hashes)"
}

case "${1:-}" in
  dump) dump ;;
  import) shift; import_ "${1:-}" ;;
  export) shift; export_ "${1:-}" ;;
  *) die "usage: emqx-node-migrate.sh dump | import [FILE] | export FILE" ;;
esac
