#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors
#
# Tests of scripts/emqx-node-migrate.sh on the REAL broker: EMQX 5.10.0 (as 1.5.0: default node name) and 5.10.6 (as 1.5.1: fixed
# name, retained messages on disc), driven through the real script. Needs docker, python3 with paho-mqtt and about 15 minutes; it is
# NOT run in CI. It makes a container named tesa-emqx and a volume of its own: it refuses to run where a container of that name
# exists that this test did not make, so never run it on a machine that has an installation.
#
#   T2     the data of the old name cannot be read: dump must stop with a message and leave no file that looks like success
#   T3     retained messages after the move: exact, + and # subscriptions get them (also after a restart of the broker)
#   T1m    1.5.0 -> 1.5.1 -> go back by hand (export, retire, import) -> change at 1.5.0 -> upgrade again: the last state of 1.5.0 wins
#   Tapp   a management API key made on 1.5.0 works after the move
#   Tguard the fixed-name directory is older than one an older release wrote after it: dump stops and changes nothing; after retire it moves the older data
#
# usage: scripts/test-emqx-node-migrate.sh [T2|T3|T1m|Tapp|Tguard|ALL]   (SCRIPT=<path> tests another copy of emqx-node-migrate.sh)
set -u
WHICH=${1:-ALL}
SCRIPT=$(readlink -f "${SCRIPT:-$(dirname "${BASH_SOURCE[0]}")/emqx-node-migrate.sh}")
OLD=emqx/emqx:5.10.0; NEW=emqx/emqx:5.10.6; VOL=c4h-data; NET=c4hnet; H=$HOME/h
NEWRETIRE=0; grep -q 'retire)' "$SCRIPT" && NEWRETIRE=1

# never touch an installation: tesa-emqx must not exist, or must be this test's own
if docker inspect tesa-emqx >/dev/null 2>&1 && [ "$(docker inspect -f '{{index .Config.Labels "c4-test"}}' tesa-emqx)" != 1 ]; then
  echo "tesa-emqx exists and is not this test's: refusing to run here"; exit 2
fi
say() { echo "$*"; }
res() { if [ "$1" = 1 ]; then echo "PASS  $2"; else echo "FAIL  $2"; FAILS=$((FAILS+1)); fi; }
FAILS=0
reset() {
  docker rm -f tesa-emqx >/dev/null 2>&1; docker volume rm -f $VOL >/dev/null 2>&1
  docker network inspect $NET >/dev/null 2>&1 || docker network create --subnet 172.30.0.0/24 $NET >/dev/null
  rm -rf "$H"; mkdir -p "$H/ce/scripts" "$H/ce/.git" "$H/ce/backups"; cp "$SCRIPT" "$H/ce/scripts/emqx-node-migrate.sh"
}
wait_up() { for _ in $(seq 1 60); do docker exec tesa-emqx emqx ctl status >/dev/null 2>&1 && { sleep 4; return 0; }; sleep 2; done; return 1; }
up150() {  # ip
  docker rm -f tesa-emqx >/dev/null 2>&1
  docker run -d --label c4-test=1 --name tesa-emqx --hostname tesa-emqx --network $NET --ip "$1" -v $VOL:/opt/emqx/data -p 127.0.0.1:11883:1883 $OLD >/dev/null; wait_up
}
up151() {
  docker rm -f tesa-emqx >/dev/null 2>&1
  docker run -d --label c4-test=1 --name tesa-emqx --hostname tesa-emqx --network $NET -v $VOL:/opt/emqx/data -p 127.0.0.1:11883:1883 \
    -e EMQX_NODE__NAME=emqx@127.0.0.1 -e EMQX_RETAINER__BACKEND__STORAGE_TYPE=disc $NEW >/dev/null; wait_up
}
mig() { bash "$H/ce/scripts/emqx-node-migrate.sh" "$@"; }
q() { docker exec tesa-emqx emqx eval "$1" 2>&1 | tail -1; }
users() { q 'lists:sort([element(2, R) || R <- ets:tab2list(emqx_admin)])'; }
login() { docker exec tesa-emqx sh -c "curl -s -o /dev/null -w '%{http_code}' -X POST http://127.0.0.1:18083/api/v5/login -H 'Content-Type: application/json' -d '{\"username\":\"$1\",\"password\":\"$2\"}'" 2>/dev/null; }
retained() { docker exec tesa-emqx emqx ctl retainer info 2>&1 | tail -1 | sed 's/.*: //'; }
mdirs() { docker run --rm -u emqx --entrypoint sh -v $VOL:/opt/emqx/data $NEW -c 'ls /opt/emqx/data/mnesia | tr "\n" " "'; }
pub() {  # n   -> n retained topics device/dN/status
  python3 - "$1" <<'P'
import paho.mqtt.client as m, sys, time
c = m.Client(client_id="seed"); c.connect("127.0.0.1", 11883, 20); c.loop_start(); time.sleep(1)
for i in range(1, int(sys.argv[1]) + 1): c.publish("device/d%d/status" % i, '{"n":%d}' % i, qos=1, retain=True).wait_for_publish(10)
c.loop_stop()
P
}
sub() {  # filter -> how many retained messages a new subscriber gets
  python3 - "$1" <<'P'
import paho.mqtt.client as m, sys, time
got = [0]; c = m.Client(client_id="sub-%d" % int(time.time() * 1000)); c.on_message = lambda c, u, x: got.__setitem__(0, got[0] + 1)
c.connect("127.0.0.1", 11883, 20); c.loop_start(); c.subscribe(sys.argv[1], 0); time.sleep(6); c.loop_stop(); print(got[0])
P
}
PWA="Aa1-$(head -c6 /dev/urandom | od -An -tx1 | tr -d ' \n')"; PWB="Bb2-$(head -c6 /dev/urandom | od -An -tx1 | tr -d ' \n')"; PWA2="Cc3-$(head -c6 /dev/urandom | od -An -tx1 | tr -d ' \n')"

t_T2() {
  say "== T2: the bare Erlang VM cannot read the old data (schema.DAT unreadable): dump must stop with a message, leave no file that looks like success, leave the old directory"
  reset; up150 172.30.0.10; docker exec tesa-emqx emqx ctl admins add u2 "$PWA" >/dev/null 2>&1; pub 5; sleep 2
  old=$(mdirs | tr ' ' '\n' | grep '^emqx@' | head -1)
  docker run --rm -u 0 --entrypoint sh -v $VOL:/opt/emqx/data $NEW -c "chmod 000 /opt/emqx/data/mnesia/$old/schema.DAT"
  out=$(mig dump 2>&1); rc=$?
  echo "$out" | sed 's/^/    | /' | tail -6
  res "$([ $rc -ne 0 ] && echo 1 || echo 0)" "dump stopped with a non-zero status (rc=$rc)"
  res "$(echo "$out" | grep -q "broker data read" && echo 0 || echo 1)" "no success message"
  has=$(docker run --rm -u emqx --entrypoint sh -v $VOL:/opt/emqx/data $NEW -c 'test -e /opt/emqx/data/node-migrate.bin && echo yes || echo no')
  res "$([ "$has" = no ] && echo 1 || echo 0)" "no node-migrate.bin left behind that looks like a success (found: $has)"
  res "$([ -z "$(ls "$H/ce/backups" 2>/dev/null)" ] && echo 1 || echo 0)" "no copy in backups/ ($(ls "$H/ce/backups" | wc -l) files)"
  docker run --rm -u 0 --entrypoint sh -v $VOL:/opt/emqx/data $NEW -c "chmod 600 /opt/emqx/data/mnesia/$old/schema.DAT"
  res "$(mdirs | grep -q "$old" && echo 1 || echo 0)" "the old directory is still in the volume ($(mdirs))"
}

t_T3() {
  say "== T3: retained messages moved by the script: exact, + and # subscriptions on 5.10.6"
  reset; up150 172.30.0.10; pub 10; sleep 2; say "    before: retained=$(retained)  exact=$(sub device/d1/status)  plus=$(sub 'device/+/status')  hash=$(sub 'device/#')"
  mig dump 2>&1 | tail -2 | sed 's/^/    | /'; up151; mig import 2>&1 | tail -2 | sed 's/^/    | /'
  sleep 3; e=$(sub device/d1/status); p=$(sub 'device/+/status'); hh=$(sub 'device/#')
  say "    after:  retained=$(retained)  exact=$e  plus=$p  hash=$hh   node=$(q 'node().')"
  res "$([ "$e" = 1 ] && echo 1 || echo 0)" "exact subscription gets 1 (got $e)"
  res "$([ "$p" = 10 ] && echo 1 || echo 0)" "device/+/status gets 10 (got $p)"
  res "$([ "$hh" = 10 ] && echo 1 || echo 0)" "device/# gets 10 (got $hh)"
  docker restart -t 60 tesa-emqx >/dev/null; wait_up; sleep 3; p=$(sub 'device/+/status'); hh=$(sub 'device/#')
  say "    after a restart of 1.5.1: retained=$(retained) plus=$p hash=$hh"
  res "$([ "$p" = 10 ] && [ "$hh" = 10 ] && echo 1 || echo 0)" "after a restart of the broker + and # still get 10 (got $p and $hh)"
}

t_T1m() {
  say "== T1 by hand: 1.5.0 -> 1.5.1 -> go back by hand -> change at 1.5.0 -> upgrade again: the second upgrade must carry the LAST state of 1.5.0"
  reset; up150 172.30.0.10
  docker exec tesa-emqx emqx ctl admins add ua "$PWA" >/dev/null 2>&1; docker exec tesa-emqx emqx ctl admins add ub "$PWB" >/dev/null 2>&1; pub 3; sleep 2
  say "    1.5.0 start:  users=$(users) login ua=$(login ua "$PWA")"
  mig dump 2>&1 | tail -1 | sed 's/^/    | /'; up151; mig import 2>&1 | tail -1 | sed 's/^/    | /'
  say "    1.5.1 up:     users=$(users) node=$(q 'node().') dirs: $(mdirs)"
  mig export "$H/now.bin" 2>&1 | tail -1 | sed 's/^/    | /'
  if [ $NEWRETIRE = 1 ]; then mig retire 2>&1 | tail -2 | sed 's/^/    | /'; fi
  up150 172.30.0.11; mig import "$H/now.bin" 2>&1 | tail -1 | sed 's/^/    | /'
  say "    back on 1.5.0: users=$(users) node=$(q 'node().') dirs: $(mdirs)"
  docker exec tesa-emqx emqx ctl admins passwd ua "$PWA2" >/dev/null 2>&1; docker exec tesa-emqx emqx ctl admins del ub >/dev/null 2>&1
  say "    1.5.0 changed (ua new password, ub deleted): users=$(users) login ua old=$(login ua "$PWA") new=$(login ua "$PWA2")"
  out=$(mig dump 2>&1); rc=$?; echo "$out" | tail -3 | sed 's/^/    | /'; say "    second dump rc=$rc"
  up151; mig import 2>&1 | tail -1 | sed 's/^/    | /'
  say "    second 1.5.1: users=$(users) login ua old=$(login ua "$PWA") new=$(login ua "$PWA2") node=$(q 'node().') dirs: $(mdirs)"
  res "$(users | grep -q '<<"ub">>' && echo 0 || echo 1)" "ub, deleted at 1.5.0, is not back"
  res "$([ "$(login ua "$PWA2")" = 200 ] && [ "$(login ua "$PWA")" = 401 ] && echo 1 || echo 0)" "ua has the password set at 1.5.0 (new 200, old 401)"
}

t_Tapp() {
  say "== Tapp: a management API key made on 1.5.0 (table emqx_app) works after the move"
  reset; up150 172.30.0.10
  ks=$(docker exec tesa-emqx emqx eval '{ok, M} = emqx_mgmt_auth:create(<<"c4key">>, true, infinity, <<"test">>, <<"administrator">>), io:format("~s:~s~n", [maps:get(api_key, M), maps:get(api_secret, M)]).' 2>&1 | grep -m1 ':')
  ak=${ks%%:*}; as=${ks#*:}
  call() { docker exec tesa-emqx sh -c "curl -s -o /dev/null -w '%{http_code}' -u '$ak:$as' http://127.0.0.1:18083/api/v5/stats"; }
  say "    1.5.0: the key answers $(call)"
  mig dump 2>&1 | tail -1 | sed 's/^/    | /'; up151; mig import 2>&1 | tail -1 | sed 's/^/    | /'
  c=$(call); say "    1.5.1: the key answers $c"
  res "$([ "$c" = 200 ] && echo 1 || echo 0)" "the API key made on 1.5.0 still works on 1.5.1 (got $c)"
}

t_Tguard() {
  say "== Tguard: the fixed-name directory is older than one an older release wrote after it (a go-back that did not retire): dump must stop and change nothing; after retire it moves the older release's data"
  reset; up150 172.30.0.10; docker exec tesa-emqx emqx ctl admins add ua "$PWA" >/dev/null 2>&1
  mig dump 2>&1 | tail -1 | sed 's/^/    | /'; up151; mig import 2>&1 | tail -1 | sed 's/^/    | /'; sleep 2
  up150 172.30.0.11; docker exec tesa-emqx emqx ctl admins add ub "$PWB" >/dev/null 2>&1; sleep 2
  before=$(mdirs)
  out=$(mig dump 2>&1); rc=$?; echo "$out" | tail -4 | sed 's/^/    | /'
  has=$(docker run --rm -u emqx --entrypoint sh -v $VOL:/opt/emqx/data $NEW -c 'test -e /opt/emqx/data/node-migrate.bin && echo yes || echo no')
  res "$([ $rc -ne 0 ] && echo 1 || echo 0)" "dump stopped (rc=$rc)"
  res "$([ "$(mdirs)" = "$before" ] && [ "$has" = no ] && [ -n "$(docker ps -q --filter name=tesa-emqx)" ] && echo 1 || echo 0)" "nothing was changed: same directories, no file, the 1.5.0 broker still runs"
  if [ $NEWRETIRE = 1 ]; then
    mig retire 2>&1 | tail -1 | sed 's/^/    | /'; mig dump 2>&1 | tail -1 | sed 's/^/    | /'; up151; mig import 2>&1 | tail -1 | sed 's/^/    | /'
    say "    after retire + dump + import: users=$(users) dirs: $(mdirs)"
    res "$(users | grep -q '<<"ub">>' && echo 1 || echo 0)" "the data of the older release (ub) is what 1.5.1 has now"
  fi
}

# leave nothing behind: the container name is the one of a real installation
cleanup() { docker rm -f tesa-emqx >/dev/null 2>&1; docker volume rm -f "$VOL" >/dev/null 2>&1; docker network rm "$NET" >/dev/null 2>&1; rm -rf "$H"; }
trap cleanup EXIT

case "$WHICH" in Tapp) t_Tapp;; Tguard) t_Tguard;; T2) t_T2;; T3) t_T3;; T1m) t_T1m;; ALL) t_T2; t_T3; t_T1m; t_Tapp; t_Tguard;; esac
echo "== $FAILS check(s) failed"; [ "$FAILS" = 0 ]
