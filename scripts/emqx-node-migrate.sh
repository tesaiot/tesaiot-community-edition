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
#                 when there is no old directory or the new name has one already. It stops
#                 with a message, and changes nothing, when the directory of the
#                 fixed name is older than one with an address in its name.
#   import        broker running under the new name: load that file, delete it.
#   import FILE   load a saved file (after going back to an older release).
#   export FILE   write the data of the running broker to FILE (before going back).
#   retire        before going back to an older release: stop the broker if it
#                 runs and rename the directory of the fixed name to
#                 emqx@127.0.0.1.retired-<time> (and the file of dump, if it is still
#                 there, the same way). Nothing is deleted. Without this, a later
#                 upgrade would find the old data of the fixed name and use it,
#                 not what the older release held last.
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
PART=/opt/emqx/data/node-migrate.bin.part
RET=/opt/emqx/data/node-migrate-retained.bin
# what the broker keeps for the people who run it (dashboard users, built-in authentication and ACL rows, bans,
# management API keys) and the retained messages. emqx_app is the table of the API keys of 5.10.
TABLES="[emqx_admin, emqx_app, emqx_authn_mnesia, emqx_authn_scram_mnesia, emqx_acl, emqx_banned, emqx_banned_rules, emqx_retainer_message]"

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

# the directories of the volume that belong to a node name: "<mtime> <name>", newest last; the fixed name and retired ones are not "old"
node_dirs() {
  helper 'cd /opt/emqx/data/mnesia 2>/dev/null || exit 0
    for d in emqx@*; do [ -d "$d" ] || continue
      case "$d" in *.retired-*) continue;; esac
      echo "$(find "$d" -type f -printf "%T@\n" | sort -n | tail -n1) $d"; done | sort -n'
}

dump() {
  docker inspect "${C}" >/dev/null 2>&1 || { log "no ${C} container yet: nothing to move"; return 0; }
  VOL="$(volume)"; IMG="$(image)"
  [ -n "${VOL}" ] || { log "no emqx-data volume: nothing to move"; return 0; }
  local dirs fixed old oldt fixt
  dirs="$(node_dirs || true)"
  fixed="$(awk -v n="${PIN}" '$2 == n' <<< "${dirs}" | tail -n1 || true)"
  old="$(awk -v n="${PIN}" '$2 != n' <<< "${dirs}" | grep . | tail -n1 || true)"
  if [ -n "${fixed}" ]; then
    # The fixed name has data already. If an older release ran after it (a go-back that did not retire it first),
    # the directory with an address in its name is newer and holds what that release had last: using the fixed one
    # would bring back accounts and passwords that were changed or deleted since. Nothing is guessed here.
    if [ -n "${old}" ]; then
      fixt="${fixed%% *}"; oldt="${old%% *}"
      if awk -v a="${oldt}" -v b="${fixt}" 'BEGIN { exit !(a + 0 > b + 0) }'; then
        die "the broker data under ${PIN} is older than ${old#* }, which an older release wrote after it.
    Nothing was changed. If the older release's data is the one to keep (the usual case after going back):
      bash ${BASH_SOURCE[0]} retire     (renames ${PIN}; nothing is deleted)
    and run this again. If the data under ${PIN} is the one to keep, move the directory ${old#* } out of mnesia/ in the emqx-data volume first (do not delete it)."
      fi
    fi
    log "the broker data already has its fixed name (${PIN})"; return 0
  fi
  old="${old#* }"
  if [ -z "${old}" ]; then log "no old broker data directory: nothing to move"; return 0; fi
  if running; then
    # retained messages were kept in memory until 1.5.1: they are only in the running broker
    helper "rm -f ${RET}"
    if docker exec "${C}" emqx eval 'case ets:info(emqx_retainer_message, size) of undefined -> ok;
        _ -> ok = file:write_file("'"${RET}"'", term_to_binary([{emqx_retainer_message, ets:tab2list(emqx_retainer_message)}])) end.' >/dev/null 2>&1; then
      log "retained messages saved from the running broker"
    elif docker exec "${C}" emqx ctl status >/dev/null 2>&1; then
      die "the broker runs but its retained messages could not be saved; nothing was changed."
    else
      warn "the broker does not answer, so its retained messages in memory cannot be saved"
    fi
    log "stopping ${C} (it comes back with the fixed node name)"; docker stop -t 60 "${C}" >/dev/null
  fi
  log "reading the broker data of ${old}"
  # a bare Erlang VM with that node name only as a directory name: no broker, no address needed.
  # It writes a part file; only a run that ended well, read the tables and wrote the file becomes the file that is loaded.
  helper "
    cd /tmp
    ERL=\$(ls /opt/emqx/erts-*/bin/erl); M=\$(ls -d /opt/emqx/lib/mnesia-*/ebin); REL=\$(ls -d /opt/emqx/releases/*/ | sed -n 1p)
    rm -f ${PART} ${OUT}
    \$ERL -noshell -boot \${REL}start_clean -boot_var ERTS_LIB_DIR /opt/emqx/lib -pa \$M -name '${old}' -setcookie migrate \
      -mnesia dir '\"/opt/emqx/data/mnesia/${old}\"' -eval '
        ok = mnesia:start(),
        Have = [T || T <- ${TABLES}, lists:member(T, mnesia:system_info(tables))],
        case lists:member(emqx_admin, Have) of true -> ok; false -> io:format(\"no emqx_admin table in the data\n\"), halt(3) end,
        ok = mnesia:wait_for_tables(Have, 60000),
        Data = [{T, ets:tab2list(T)} || T <- Have],
        Saved = case file:read_file(\"${RET}\") of {ok, B} -> binary_to_term(B); _ -> [] end,
        ok = file:write_file(\"${PART}\", term_to_binary(Saved ++ Data)),
        io:format(\"rows: ~p~n\", [[{T, length(Rs)} || {T, Rs} <- Saved ++ Data]]),
        mnesia:stop(), halt(0).' > /tmp/erl.out 2>&1
    rc=\$?
    tail -n 5 /tmp/erl.out | cut -c1-200
    tr -d '\\n' < /tmp/erl.out > /tmp/erl.one
    [ \$rc -eq 0 ] && grep -q 'rows: .*{emqx_admin,' /tmp/erl.one && [ -s ${PART} ] && mv ${PART} ${OUT} && rm -f ${RET}" \
    || { helper "rm -f ${PART} ${OUT}" >/dev/null 2>&1 || true
         die "could not read the broker data of ${old}. Nothing was loaded and nothing was deleted: it is still in the emqx-data volume.
    The broker was stopped if it ran; start it again with: docker start ${C}"; }
  local copy; copy="${ROOT_DIR}/backups/emqx-node-migrate-$(date +%Y%m%d-%H%M%S).bin"
  mkdir -p "${ROOT_DIR}/backups"; (umask 077; helper "cat ${OUT}" > "${copy}")
  [ -s "${copy}" ] || die "the copy in backups/ could not be written (${copy})"
  # what going back to an older release needs
  if [ -d "${ROOT_DIR}/.git" ]; then cp "${BASH_SOURCE[0]}" "${ROOT_DIR}/.git/emqx-node-migrate.sh"; printf '%s\n' "${copy}" > "${ROOT_DIR}/.git/emqx-node-migrate.last"; fi
  ok "broker data read (copy: ${copy}); it is loaded when the broker is up under ${PIN}"
}

# Rows written straight into the tables have no index of the retainer: a subscription with + or # would not find the
# messages (proved on 5.10.6). The retainer builds its indices again from the stored messages.
reindex() {
  local out
  out="$(docker exec "${C}" emqx ctl retainer reindex start true 2>&1)" || { warn "retainer reindex failed: ${out}"; return 1; }
  grep -q 'finished' <<< "${out}" || { warn "retainer reindex did not report that it finished: ${out}"; return 1; }
  log "retained messages indexed again"
}

load() {  # shell-quoted container path of the file
  local out
  out="$(docker exec "${C}" emqx eval '{ok, B} = file:read_file("'"$1"'"), Data = binary_to_term(B),
    [[mria:dirty_write(T, R) || R <- Rs] || {T, Rs} <- Data],
    {[{T, mnesia:table_info(T, size)} || {T, _} <- Data], [T || {T, Rs} <- Data, mnesia:table_info(T, size) < length(Rs)]}.' 2>&1)" || { printf '%s\n' "${out}" | tail -n 3; return 1; }
  printf '%s\n' "${out}" | tail -n 1
  # [] after the table sizes: every table has at least the rows of the file
  grep -qE '\],[[:space:]]*\[\]\}[[:space:]]*$' <<< "$(printf '%s' "${out}" | tr -d '\n')" || { warn "some table has fewer rows than the file"; return 1; }
  reindex
}

import_() {
  local file="${1:-}"
  if [ -n "${file}" ]; then
    [ -f "${file}" ] || die "no such file: ${file}"
    wait_up || die "${C} does not answer"
    docker cp "${file}" "${C}:/tmp/node-import.bin" >/dev/null
    log "loading ${file}"
    load /tmp/node-import.bin || die "loading failed"
    docker exec -u 0 "${C}" rm -f /tmp/node-import.bin
  else
    # nothing to do (and no waiting) when there is no container or no file from dump
    running || return 0
    docker exec "${C}" test -s "${OUT}" 2>/dev/null || return 0
    wait_up || die "${C} does not answer; the file stays in the emqx-data volume (${OUT}) and in backups/"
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
    ok = file:write_file("/tmp/node-export.bin", term_to_binary([{X, ets:tab2list(X)} || X <- T])),
    [{X, mnesia:table_info(X, size)} || X <- T].' | tail -n1
  (umask 077; docker cp "${C}:/tmp/node-export.bin" "${file}" >/dev/null); chmod 600 "${file}"
  [ -s "${file}" ] || die "nothing was written to ${file}"
  docker exec -u 0 "${C}" rm -f /tmp/node-export.bin
  ok "broker data written to ${file} (it holds password hashes)"
}

# going back to an older release: put the data of the fixed name aside, so that a later upgrade does not use it again
retire() {
  docker inspect "${C}" >/dev/null 2>&1 || { log "no ${C} container: nothing to retire"; return 0; }
  VOL="$(volume)"; IMG="$(image)"
  [ -n "${VOL}" ] || { log "no emqx-data volume: nothing to retire"; return 0; }
  if ! helper "test -d /opt/emqx/data/mnesia/${PIN} || test -e ${OUT}" 2>/dev/null; then
    log "nothing under the fixed name ${PIN}: nothing to retire"; return 0
  fi
  if running; then log "stopping ${C}"; docker stop -t 60 "${C}" >/dev/null; fi
  local t; t="$(date +%Y%m%d-%H%M%S)"
  helper "cd /opt/emqx/data
    if [ -d mnesia/${PIN} ]; then mv mnesia/${PIN} mnesia/${PIN}.retired-${t}; fi
    if [ -e ${OUT} ]; then mv ${OUT} ${OUT}.retired-${t}; fi
    rm -f ${PART} ${RET}" || die "could not retire the data of ${PIN}"
  ok "the broker data of ${PIN} is kept as ${PIN}.retired-${t} in the emqx-data volume; go back now"
}

case "${1:-}" in
  dump) dump ;;
  import) shift; import_ "${1:-}" ;;
  export) shift; export_ "${1:-}" ;;
  retire) retire ;;
  *) die "usage: emqx-node-migrate.sh dump | import [FILE] | export FILE | retire" ;;
esac
