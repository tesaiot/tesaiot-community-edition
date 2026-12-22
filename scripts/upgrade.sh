#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors
#
# upgrade.sh - upgrade this installation to a newer release.
#
#   upgrade.sh check     show the installed release, the newest one and what changed (make update)
#   upgrade.sh           upgrade to it (make upgrade)
#       VERSION=v1.x.y   another release than the newest of the installed major version
#       YES=1            do not ask
#
# An upgrade that stops part way goes on when it is run again. One that ends
# unhealthy goes back to the release it started from. The script runs on its own
# (no lib.sh), so a release that does not have it yet can run it from .git/.
set -euo pipefail

RELEASE_TAG='^v[0-9]+\.[0-9]+\.[0-9]+$'
MIN_FREE_GB="${MIN_FREE_GB:-10}"
HEALTH_TIMEOUT="${HEALTH_TIMEOUT:-600}"

say()  { printf '%s\n' "$*"; }
die()  { printf 'upgrade: %s\n' "$*" >&2; exit 1; }

# --- releases ----------------------------------------------------------------
sort_versions() { sort -t. -k1,1n -k2,2n -k3,3n; }
releases() { git tag -l 'v*' | grep -E "${RELEASE_TAG}" | sed 's/^v//' | sort_versions; }
newer() {  # a b : a is a later release than b
  [ "$1" != "$2" ] && [ "$(printf '%s\n%s\n' "$1" "$2" | sort_versions | tail -n1)" = "$1" ]
}
env_value() { grep -E "^$1=" .env 2>/dev/null | tail -n1 | cut -d= -f2- | tr -d '"' || true; }

installed_version() {  # the running API image names it; else the checkout
  local tag
  tag="$(docker inspect -f '{{.Config.Image}}' tesa-api 2>/dev/null | sed -n 's/.*://p')" || tag=""
  if printf 'v%s\n' "${tag}" | grep -E "${RELEASE_TAG}" >/dev/null; then
    printf '%s\n' "${tag}"
  else
    tr -d '[:space:]' < VERSION.txt
  fi
}

# the CHANGELOG entries after one release up to another, one line per point
changes() {  # from  to
  local v
  for v in $(releases); do
    newer "${v}" "$1" || continue
    newer "${v}" "$2" && continue
    git show "v$2:CHANGELOG.md" | awk -v v="${v}" '
      function flush() {
        if (line != "") { if (length(line) > 96) line = substr(line, 1, 93) "..."; print "    " line }
        line = ""
      }
      index($0, "## [" v "]") == 1 { on = 1; print "  " v; next }
      on && /^## \[/ { flush(); on = 0 }
      !on { next }
      /^### / { flush(); print "   " substr($0, 5) ":"; next }
      /^- / { flush(); line = $0; next }
      /^$/ { flush(); next }
      { sub(/^ +/, ""); line = (line == "" ? $0 : line " " $0) }
      END { flush() }'
  done
}

irreversible() {  # from  to : releases in between whose data changes cannot be undone
  local v rest
  { git show "v$2:scripts/upgrade-irreversible.txt" 2>/dev/null || true; } | while read -r v rest; do
    case "${v}" in ''|\#*) continue ;; esac
    if newer "${v}" "$1" && ! newer "${v}" "$2"; then printf '%s: %s\n' "${v}" "${rest}"; fi
  done
}

# --- what 1.5.3 changes for an installation that comes from an older release ---
RULES_RELEASE=1.5.3
crosses_rules() {  # from  to
  newer "${RULES_RELEASE}" "$1" && ! newer "${RULES_RELEASE}" "$2"
}

# One line per affected device, "<group> <id>", and END when all were read. Only
# ids are read out; the database sign-in stays in the MongoDB container.
DEVICE_QUERY='
const list = (v) => (v || "").split("\n").filter(Boolean).map((s) => s.toLowerCase());
const prefixes = list(process.env.PREFIXES), names = list(process.env.NAMES);
const show = (group, d) => print(group + " " + String(d.device_id).replace(/[\x00-\x1f\x7f-\x9f]/g, "?"));
const only = {_id: 0, device_id: 1}, none = {$in: [null, ""]};
db.devices.find({auth_mode: /^server_tls$/i, password_hash: none, mqtt_password: none,
                 "authentication.mqtt_password": none}, only).forEach((d) => show("PASSWORD", d));
db.devices.find({device_id: {$type: "string"}}, only).forEach((d) => {
  const id = d.device_id.toLowerCase();
  if (names.includes(id) || prefixes.some((p) => id.startsWith(p))) show("RESERVED", d);
});
const parents = db.devices.distinct("parent_gateway_id").filter((p) => typeof p === "string" && p !== "");
db.devices.find({device_id: {$in: parents}, type: {$ne: "gateway"}}, only).forEach((d) => show("PARENT", d));
print("END");
'

device_query() {  # target-version
  local prefixes names
  # the reserved prefixes are read from the release being installed
  prefixes="$(git show "v$1:services/api/api/utils/reserved_names.py" 2>/dev/null |
    awk '/^INTERNAL_CLIENT_ID_PREFIXES = \(/ {on = 1; print; next} on && /^\)/ {on = 0}
         on || /^RESERVED_DEVICE_ID_PREFIXES = /' |
    sed 's/#.*//' | grep -o "'[^']*'" | tr -d "'")" || return 1
  names="$(printf '%s\n' bridge-user mqtt_user mqtt-bridge "$(env_value BRIDGE_MQTT_USERNAME)" \
    "$(env_value MQTT_USERNAME)" "$(env_value PROTECTED_UPDATE_MQTT_USERNAME)" | tr -d "'\r")"
  docker exec -e PREFIXES="${prefixes}" -e NAMES="${names}" -e DB="$(env_value MONGODB_DATABASE)" \
    -e JS="${DEVICE_QUERY}" tesa-mongodb sh -c 'exec mongosh --quiet -u "$MONGO_INITDB_ROOT_USERNAME" \
      -p "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin "${DB:-tesa_iot}" --eval "$JS"' 2>/dev/null
}

device_group() {  # query-output  group  title  fix
  local ids
  ids="$(sed -n "s/^$2 //p" <<< "$1")"
  if [ -z "${ids}" ]; then say "  $3: none"; return 0; fi
  say "  $3: $(wc -l <<< "${ids}" | tr -d ' ')"
  say "    Fix: $4"
  sed 's/^/      /' <<< "${ids}"
}

device_report() {  # target-version
  local out
  say "Devices that ${RULES_RELEASE} treats differently:"
  if ! out="$(device_query "$1")" || ! grep -qx END <<< "${out}"; then
    say "  They could not be checked (the running database did not answer); the upgrade does not depend on it."
    say "  See \"From 1.5.2 or earlier\" in docs/en/upgrade.md."
  else
    device_group "${out}" PASSWORD "server-TLS devices without a password" \
      "reset the password of each in the console and set it on the device; until then it is refused."
    device_group "${out}" RESERVED "device ids reserved in this release" \
      "create each device again under another id and move the hardware to it."
    device_group "${out}" PARENT "devices with child devices whose type is not gateway" \
      "set the type of each to gateway; until then it cannot register new children."
  fi
  say ""
}

# ADMIN_BYPASS_RATE_LIMIT=true was the old default. The last line of a key wins.
BYPASS_KEY='^[[:space:]]*(export[[:space:]]+)?ADMIN_BYPASS_RATE_LIMIT[[:space:]]*='
BYPASS_MARK=.git/upgrade-bypass-was-on   # this upgrade turned it off; going back turns it on
admin_bypass_is_on() {
  local value
  value="$({ grep -E "${BYPASS_KEY}" .env || true; } | tail -n1 | sed 's/^[^=]*=//; s/[[:space:]]#.*//' |
    tr -d "\"' \t\r")"
  grep -qix true <<<"${value}"
}
set_admin_bypass() {  # true|false
  local file new
  file="$(readlink -f .env)"; new="${file}.upgrade"
  cp -p "${file}" "${new}" && sed -E "s/(${BYPASS_KEY}).*/\1$1/" "${file}" > "${new}" &&
    chmod 600 "${new}" && mv "${new}" "${file}"
}
turn_off_admin_bypass() {  # from  to
  local copy
  crosses_rules "$1" "$2" && admin_bypass_is_on || return 0
  copy="backups/env-before-$2-$(date +%Y%m%d-%H%M%S)"
  mkdir -p backups && (umask 077 && cp .env "${copy}") && chmod 600 "${copy}" &&
    : > "${BYPASS_MARK}" && set_admin_bypass false || return 1
  say "  .env: ADMIN_BYPASS_RATE_LIMIT was true, now false; to turn it back on set it to true and run: make up (old file: ${copy})"
}

# --- what must be true before anything changes -------------------------------
check_files() {  # target-version
  local changed
  changed="$(git status --porcelain --untracked-files=no | cut -c4-)"
  [ -z "${changed}" ] || die "these files were edited here; the upgrade does not overwrite them:
${changed}
Keep a copy, put them back (git checkout -- <file>) and run again, then apply your edits to the new files."
  if [ -z "$(git branch -r --contains HEAD 2>/dev/null)$(git tag --contains HEAD)" ]; then
    die "this checkout has commits of its own; the upgrade would leave them behind. Files they change:
$(git diff --name-only "$(git merge-base HEAD "v$1")" HEAD)"
  fi
  changed="$(git ls-files --others --exclude-standard | grep -Fxf <(git ls-tree -r --name-only "v$1") || true)"
  [ -z "${changed}" ] || die "the new release has files of these names; move yours first:
${changed}"
}

check_host() {
  local free tag
  free="$(df -Pk . | awk 'NR==2 {print int($4 / 1048576)}')"
  [ "${free}" -ge "${MIN_FREE_GB}" ] || die "only ${free} GB free here; ${MIN_FREE_GB} GB are needed."
  tag="$(env_value BUILD_TAG)"
  if [ -n "${tag}" ] && [ "${tag}" != latest ]; then
    die ".env sets BUILD_TAG=${tag}, so the images would not change. Remove that line and run again."
  fi
}

# --- the steps ---------------------------------------------------------------
save_state() {  # phase
  printf 'FROM=%s\nFROM_REF=%s\nTO=%s\nPHASE=%s\nBACKUP=%s\n' \
    "${FROM}" "${FROM_REF}" "${TO}" "$1" "${BACKUP}" > "${STATE}.new"
  mv "${STATE}.new" "${STATE}"
}
state_value() { sed -n "s/^$1=//p" "${STATE}"; }

run() {  # label  command...
  printf '  %-34s ' "$1"; shift
  printf '\n== %s\n' "$*" >> "${LOG}"
  if "$@" >> "${LOG}" 2>&1; then say ok; else say FAILED; return 1; fi
}
retry() { "$@" || { sleep 15; "$@"; } || { sleep 30; "$@"; }; }

back_up() {
  local out file
  out="$(make backup 2>&1)" || { printf '%s\n' "${out}"; return 1; }
  printf '%s\n' "${out}"
  file="$(printf '%s\n' "${out}" | grep -o 'backups/tesaiot-community-edition-[0-9-]*\.tar\.gz' | tail -n1)"
  [ -n "${file}" ] && [ -f "${file}" ] || return 1
  BACKUP="${PWD}/${file}"
}

# keys this release adds to .env.example go into .env; nothing there is changed
add_env_keys() {  # from-ref
  local line key added="" old
  old="$(git show "$1:.env.example" 2>/dev/null)" || old=""
  while IFS= read -r line; do
    key="${line%%=*}"
    grep -qE "^${key}=" <<< "${old}" && continue
    grep -qE "^[# ]*${key}=" .env && continue
    case "${line#*=}" in CHANGEME*) line="${key}=$(openssl rand -hex 24)" ;; esac
    [ -z "$(tail -c1 .env)" ] || printf '\n' >> .env
    printf '%s\n' "${line}" >> .env
    added="${added} ${key}"
  done < <(grep -E '^[A-Z][A-Z0-9_]*=' .env.example)
  [ -z "${added}" ] || say "  added to .env, check the values:${added}"
}

# every download happens before a container is restarted
get_images() {
  local image missing=""
  for image in $(docker compose config --images | sort -u); do
    docker image inspect "${image}" > /dev/null 2>&1 || missing=1
  done
  # going back: the images that were running are still here, so nothing is fetched
  [ -n "${missing}" ] || [ -z "${KEEP_LOCAL:-}" ] || return 0
  docker compose pull api admin-ui mqtt-bridge || docker compose build api admin-ui mqtt-bridge || return 1
  for image in $(docker compose config --images | sort -u); do
    docker image inspect "${image}" > /dev/null 2>&1 || docker pull "${image}" || return 1
  done
}

# `up -d` does not restart a service whose mounted config files changed
restart_changed() {  # ref  ref
  local dir services
  services="$(docker compose config --services)" || return 1
  for dir in $(git diff --name-only "$1" "$2" -- config | cut -d/ -f2 | sort -u); do
    grep -qx "${dir}" <<< "${services}" || continue
    run "restart ${dir} (config changed)" docker compose restart "${dir}" || return 1
  done
}

# what "After make set-domain" in docs/en/mqtt-emqx.md asks for
domain_steps() {
  local d
  d="$(env_value DOMAIN)"
  case "${d}" in ''|localhost) return 0 ;; esac
  run "broker certificate for ${d}" docker compose up -d --force-recreate vault-agent || return 1
  if printf '%s' "${d}" | grep -E '^[0-9]+(\.[0-9]+){3}$' >/dev/null; then
    run "certificates for the address" make set-domain "DOMAIN=${d}" || return 1
  fi
  run "client CA chain" retry make init-pki || return 1
}

wait_healthy() {
  local end=$(( $(date +%s) + HEALTH_TIMEOUT ))
  until make health; do
    [ "$(date +%s)" -lt "${end}" ] || return 1
    sleep 10
  done
}

start_containers() {
  # A run cut off while compose was replacing a container leaves the new one
  # behind, never started, and the next "up" leaves it that way. Remove it first.
  docker compose ps -a -q --status created | xargs -r docker rm > /dev/null || true
  docker compose up -d --remove-orphans
}
# EMQX keeps its data under a directory named after its node; the name is fixed from 1.5.1
broker_data() {
  [ -f scripts/emqx-node-migrate.sh ] || return 0   # an older release going back
  # a new run forgets the copy of an earlier upgrade (it is not this one's); a run that goes on after an
  # interruption keeps the copy its first part made, until dump makes a new one
  [ "${RESUME:-0}" = 1 ] || rm -f .git/emqx-node-migrate.last
  bash scripts/emqx-node-migrate.sh dump
}
# going back to a release that does not pin the node name: put the data of the fixed name aside (kept, not deleted),
# or a later upgrade would find it and bring back what was changed since
broker_retire() {
  [ -f scripts/emqx-node-migrate.sh ] && return 0   # this release pins the name too
  local s=.git/emqx-node-migrate.sh
  [ -f "${s}" ] || git show "v${TO}:scripts/emqx-node-migrate.sh" > "${s}" 2>/dev/null || return 0
  run "broker data (put aside)" bash "${s}" retire || true
}
# going back: the older broker names its data after its address, so it starts without
# what the upgrade moved; load the copy the upgrade made (what it held before the upgrade)
broker_data_back() {
  local f; f="$(cat .git/emqx-node-migrate.last 2>/dev/null)" || return 0
  [ -f "${f}" ] && [ -f .git/emqx-node-migrate.sh ] || return 0
  run "broker data (back)" bash .git/emqx-node-migrate.sh import "${f}" || true
}
bring_up() {  # ref-being-started  ref-it-replaces
  run "secrets and config" make secrets || return 1
  run "download images" get_images || return 1
  run "broker data (node name)" broker_data || return 1
  run "start containers" start_containers || return 1
  restart_changed "$2" "$1" || return 1
  run "Vault PKI" retry make init-pki || return 1
  run "databases" retry make init-db || return 1
  run "message broker" retry make init-emqx || return 1
  run "API gateway" retry make init-apisix || return 1
  domain_steps || return 1
  run "health check" wait_healthy || return 1
}

go_back() {
  local why
  why="$(irreversible "${FROM}" "${TO}")"
  if [ -n "${why}" ]; then
    rm -f "${STATE}"
    die "the upgrade to ${TO} failed and is not undone by itself, because it changes stored data:
${why}
To go back, follow \"Rolling back\" in docs/en/upgrade.md with ${BACKUP}. Log: ${LOG}"
  fi
  say ""
  say "The upgrade did not finish. Going back to ${FROM}."
  save_state rollback
  KEEP_LOCAL=1
  git checkout -q "${FROM_REF}" || die "could not check out ${FROM}. Run again: bash .git/upgrade.sh"
  broker_retire
  if [ -f "${BYPASS_MARK}" ]; then
    set_admin_bypass true || say "  .env was not changed back: ADMIN_BYPASS_RATE_LIMIT stays false."
  fi
  if bring_up "${FROM_REF}" "v${TO}"; then
    broker_data_back
    rm -f "${STATE}" "${BYPASS_MARK}"
    die "this installation is back on ${FROM}. Backup taken before the upgrade: ${BACKUP}
Why it failed: ${LOG}"
  fi
  die "going back to ${FROM} did not end healthy. Run again: bash .git/upgrade.sh
If it still fails, restore ${BACKUP} (\"Rolling back\" in docs/en/upgrade.md). Log: ${LOG}"
}

upgrade() {
  if [ "${PHASE}" = rollback ]; then go_back; fi
  say "Upgrading ${FROM} -> ${TO}. If it is interrupted, run: bash .git/upgrade.sh"
  save_state apply
  if ! run "check out v${TO}" git checkout -q "v${TO}"; then
    rm -f "${STATE}"; die "nothing was changed. Log: ${LOG}"
  fi
  if [ -z "${BACKUP}" ] || [ ! -f "${BACKUP}" ]; then
    if ! run "back up" back_up; then
      git checkout -q "${FROM_REF}"; rm -f "${STATE}"
      die "the backup failed, so nothing was changed. Log: ${LOG}"
    fi
    save_state apply
  fi
  add_env_keys "${FROM_REF}"
  turn_off_admin_bypass "${FROM}" "${TO}" ||
    say "  .env was not changed: set ADMIN_BYPASS_RATE_LIMIT=false in it yourself."
  bring_up "v${TO}" "${FROM_REF}" || go_back
  rm -f "${STATE}" "${BYPASS_MARK}"
  say ""
  say "Upgraded to ${TO}. Backup of ${FROM}: ${BACKUP}"
  say "What to know after this upgrade: docs/en/upgrade.md"
}

main() {
  local mode="${1:-upgrade}" want="${VERSION:-}" root current="" target newest="" all="" answer resume=0
  root="$(git rev-parse --show-toplevel 2>/dev/null)" || die "run this inside the tesaiot-community-edition directory."
  cd "${root}"
  unset MAKEFLAGS MFLAGS MAKELEVEL VERSION  # the make calls below are their own
  [ -f .env ] || die "there is no .env here: this is not an installation (make install)."
  STATE=.git/upgrade-state
  LOG=.git/upgrade.log
  want="${want#v}"

  git fetch --quiet --tags origin || die "git fetch --tags failed (see above); nothing was changed."

  if [ -f "${STATE}" ]; then
    resume=1
    FROM="$(state_value FROM)"; FROM_REF="$(state_value FROM_REF)"; TO="$(state_value TO)"
    PHASE="$(state_value PHASE)"; BACKUP="$(state_value BACKUP)"
    if [ "${mode}" = check ]; then
      say "An upgrade from ${FROM} to ${TO} has not finished. Run: bash .git/upgrade.sh"; return 0
    fi
    [ -z "${want}" ] || [ "${want}" = "${TO}" ] || die "finish the upgrade to ${TO} first: bash .git/upgrade.sh"
    target="${TO}"
  else
    current="$(installed_version)"
    all="$(releases)"
    newest="$(tail -n1 <<< "${all}")"
    target="${want:-$(grep -E "^${current%%.*}\." <<< "${all}" | tail -n1 || true)}"
    [ -n "${target}" ] || die "no release found."
    grep -qx "${target}" <<< "${all}" || die "there is no release v${target}."
  fi

  # run the steps of the release being installed, from a copy that a checkout does not touch
  if [ "${mode}" != check ] && [ -z "${UPGRADE_COPY:-}" ]; then
    git show "v${target}:scripts/upgrade.sh" > .git/upgrade.sh.new 2>/dev/null || cp "$0" .git/upgrade.sh.new
    mv .git/upgrade.sh.new .git/upgrade.sh
    UPGRADE_COPY=1 VERSION="${want}" exec bash .git/upgrade.sh upgrade
  fi

  if [ "${resume}" -eq 0 ]; then
    say "Installed: ${current}"
    say "Newest:    ${newest}"
    if [ "${newest%%.*}" != "${current%%.*}" ] && [ -z "${want}" ]; then
      say "A new major version is not taken by itself: read its CHANGELOG, then make upgrade VERSION=v${newest}"
    fi
    if [ "${target}" = "${current}" ]; then say "This installation is up to date."; return 0; fi
    newer "${target}" "${current}" || die "${target} is older than ${current}. To go back, see \"Rolling back\" in docs/en/upgrade.md."
    say ""
    say "What changes up to ${target}:"
    changes "${current}" "${target}"
    say ""
    if [ "${mode}" = check ]; then
      ! crosses_rules "${current}" "${target}" || device_report "${target}"
      say "To upgrade: make upgrade"; return 0
    fi
    FROM="${current}"; TO="${target}"; PHASE=apply; BACKUP=""
    FROM_REF="$(git rev-parse HEAD)"
    [ "$(tr -d '[:space:]' < VERSION.txt)" = "${current}" ] || FROM_REF="$(git rev-parse "v${current}^{commit}")"
  fi

  if [ "${resume}" -eq 0 ]; then
    check_files "${TO}"
    check_host
    make health > /dev/null 2>&1 ||
      say "Note: make health does not pass now. Going back after a failed upgrade returns to this state."
    if [ -n "$(irreversible "${FROM}" "${TO}")" ]; then
      say "This upgrade changes stored data and is NOT undone by itself if it fails:"
      irreversible "${FROM}" "${TO}"
    fi
    ! crosses_rules "${FROM}" "${TO}" || device_report "${TO}"
    if [ "${YES:-}" != 1 ]; then
      [ -t 0 ] || die "no terminal to ask on; use: make upgrade YES=1"
      printf 'Upgrade %s -> %s now? Readings sent while it runs can be lost. [y/N] ' "${FROM}" "${TO}"
      read -r answer
      case "${answer}" in y|Y|yes) ;; *) die "nothing was changed." ;; esac
    fi
  else
    say "Going on with the upgrade from ${FROM} to ${TO}."
  fi

  mkdir .git/upgrade.lock 2>/dev/null || {
    if kill -0 "$(cat .git/upgrade.lock/pid 2>/dev/null)" 2>/dev/null; then die "an upgrade is already running."; fi
  }
  RESUME="${resume}"
  [ "${resume}" = 1 ] || rm -f "${BYPASS_MARK}"
  echo $$ > .git/upgrade.lock/pid
  trap 'rm -rf .git/upgrade.lock' EXIT
  trap 'printf "\nupgrade: interrupted. Run again to go on: bash .git/upgrade.sh\n" >&2; exit 130' INT TERM HUP
  : >> "${LOG}"; chmod 600 "${LOG}"
  upgrade
}

main "$@"
exit
