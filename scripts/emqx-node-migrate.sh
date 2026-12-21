#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors
#
# emqx-node-migrate.sh - keep the broker's stored data when its node name changes.
#
# Until this release EMQX named itself after the container's address
# (emqx@172.19.0.9) and kept its data in a directory of that name, so a new
# address meant a new, empty directory: dashboard users, built-in authentication
# and ACL rows and bans were gone. docker-compose.yml now sets the name
# (EMQX_NODE__NAME=emqx@127.0.0.1). This script moves the data once.
#
#   dump    broker stopped (it is stopped here if it runs): read the data of the
#           newest old-named directory in the emqx-data volume into a file in
#           that volume. Does nothing when there is none, or the new name already
#           has a directory.
#   import  broker running under the new name: load that file, delete it.
#   import FILE   load a file from backups/ (after going back to an older release)
#
# Messages say how many rows moved, never what is in them.
set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

PIN="emqx@127.0.0.1"
C=tesa-emqx
OUT=/opt/emqx/data/node-migrate.bin
TABLES="[emqx_admin, emqx_authn_mnesia, emqx_authn_scram_mnesia, emqx_acl, emqx_banned, emqx_banned_rules]"

volume() {
  docker inspect "${C}" --format '{{ range .Mounts }}{{ if eq .Destination "/opt/emqx/data" }}{{ .Name }}{{ end }}{{ end }}' 2>/dev/null || true
}
image() { docker inspect "${C}" --format '{{.Config.Image}}' 2>/dev/null; }
running() { [ "$(docker inspect -f '{{.State.Running}}' "${C}" 2>/dev/null || echo false)" = true ]; }

# a throw-away container of the broker's own image with the data volume, as the broker's user
helper() {  # script
  docker run --rm -u emqx --entrypoint sh -v "${VOL}:/opt/emqx/data" "${IMG}" -c "$1"
}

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
  if running; then log "stopping ${C} (it comes back with the fixed node name)"; docker stop -t 60 "${C}" >/dev/null; fi
  log "reading the broker data of ${old}"
  # a bare Erlang VM with that node name only as a directory name: no broker, no address needed
  helper "
    ERL=\$(ls /opt/emqx/erts-*/bin/erl); M=\$(ls -d /opt/emqx/lib/mnesia-*/ebin); REL=\$(ls -d /opt/emqx/releases/*/ | head -n1)
    rm -f ${OUT}
    \$ERL -noshell -boot \${REL}start_clean -boot_var ERTS_LIB_DIR /opt/emqx/lib -pa \$M -name '${old}' -setcookie migrate \
      -mnesia dir '\"/opt/emqx/data/mnesia/${old}\"' -eval '
        ok = mnesia:start(),
        Have = [T || T <- ${TABLES}, lists:member(T, mnesia:system_info(tables))],
        ok = mnesia:wait_for_tables(Have, 60000),
        Data = [{T, ets:tab2list(T)} || T <- Have],
        ok = file:write_file(\"${OUT}\", term_to_binary(Data)),
        io:format(\"rows: ~p~n\", [[{T, length(Rs)} || {T, Rs} <- Data]]),
        mnesia:stop(), halt(0).' 2>&1 | tail -n 4
    test -s ${OUT}" || die "could not read the broker data of ${old}; nothing was changed (it is still in the emqx-data volume)"
  mkdir -p "${ROOT_DIR}/backups"; umask 077
  helper "cat ${OUT}" > "${ROOT_DIR}/backups/emqx-node-migrate-$(date +%Y%m%d-%H%M%S).bin"
  ok "broker data read; it is loaded when the broker is up under ${PIN}"
}

import_() {
  local file="${1:-}"
  for _ in $(seq 1 60); do docker exec "${C}" emqx ctl status >/dev/null 2>&1 && break; sleep 2; done
  if [ -n "${file}" ]; then
    [ -f "${file}" ] || die "no such file: ${file}"
    docker cp "${file}" "${C}:${OUT}" >/dev/null
    docker exec -u 0 "${C}" chown emqx "${OUT}" 2>/dev/null || true
  else
    docker exec "${C}" test -s "${OUT}" 2>/dev/null || return 0
  fi
  log "loading the broker data"
  docker exec "${C}" emqx eval '{ok, B} = file:read_file("'"${OUT}"'"),
    [[mria:dirty_write(T, R) || R <- Rs] || {T, Rs} <- binary_to_term(B)],
    file:delete("'"${OUT}"'"),
    [{X, mnesia:table_info(X, size)} || X <- [emqx_admin, emqx_authn_mnesia, emqx_acl, emqx_banned]].' | tail -n1 \
    || die "loading failed; the file stays in the emqx-data volume (${OUT}) and in backups/"
  ok "broker data loaded"
}

case "${1:-}" in
  dump) dump ;;
  import) shift; import_ "${1:-}" ;;
  *) die "usage: emqx-node-migrate.sh dump | import [FILE]" ;;
esac
