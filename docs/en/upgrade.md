<!--
SPDX-License-Identifier: Apache-2.0
Copyright TESAIoT Platform contributors
-->

# Upgrade Guide

TESAIoT Community Edition follows [Semantic Versioning](https://semver.org) and
records every change in [`CHANGELOG.md`](../../CHANGELOG.md) (Keep a Changelog
format). The current version is in [`VERSION.txt`](../../VERSION.txt).

- **PATCH** (`1.0.x`) — backward-compatible fixes; upgrade freely.
- **MINOR** (`1.x.0`) — backward-compatible features; review the changelog.
- **MAJOR** (`x.0.0`) — may contain breaking changes; **read the migration
  notes in the changelog before upgrading.**

---

## 1. Before you upgrade

1. **Read the changelog** for every version between yours and the target,
   especially the **Changed**, **Removed**, **Deprecated** and **Security**
   sections.
2. **Back up.** Always:
   ```bash
   make backup
   ```
   **From 1.3.9:** its backup does not work. Check out the new version first and
   back up with the new script, as in §3.
   Keep the archive off-host. For major upgrades, also snapshot the data volumes
   (see [backup-restore.md](backup-restore.md) §4).
3. **Note your customisations** — any edits to files under `config/`,
   `docker-compose.yml`, or `.env` so you can re-apply or merge them.

---

## 2. Upgrade with one command

```bash
cd tesaiot-community-edition
make update     # is there a newer release? shows what changed, changes nothing
make upgrade    # asks once, then does the whole upgrade
```

`make upgrade` checks the free disk space and your files, gets the release, backs
up with the new release's script, adds any new `.env` keys, downloads the images,
restarts what changed, runs the init steps and ends with a health check.

- **Another release:** `make upgrade VERSION=v1.x.y`. A new major version is
  only taken when you name it.
- **No question:** `make upgrade YES=1`.
- **Files you edited** are never overwritten: it stops and names them.
- **Values you set in `.env`** are not changed, with one exception on the way to
  1.5.3 (see "From 1.5.2 or earlier" below). The system issues its own internal
  keys again (`API_SECRET_ID`), as the upgrade by hand does.
- **If it ends unhealthy**, it goes back to the release you had and prints where
  the backup is. A release that changes stored data says so before it starts, and
  is not undone by itself.
- **If it is cut off** (the SSH session drops, for example), run
  `bash .git/upgrade.sh` and it goes on from there.
- **While it runs**, readings can be lost, so choose a quiet time.

**The first time, if you run 1.4.4 or earlier**, the command is not on your
machine yet: take it from the new release with this line. From then on, use
`make upgrade`. (Tried from 1.4.3 and 1.4.4.)

```bash
git fetch --tags && git show v<new-version>:scripts/upgrade.sh > .git/upgrade.sh && bash .git/upgrade.sh
```

Before you start, read the "From ..." notes below for the version you run: some
ask something of you that the command does not do.

---

## 3. Upgrade by hand

The same steps, one at a time.

```bash
cd tesaiot-community-edition

# 1. Get the new version
git fetch
git checkout v<new-version>        # or: git pull on your release branch

# 2. Back up with the new script, before anything is rebuilt
make backup                        # stop if it does not end with "Backup written"

# 3. Reconcile config changes
#    Compare the new template against your live .env and merge any NEW keys.
diff .env.example .env || true
#    Review changes to config/ and docker-compose.yml from the diff/changelog.

# 4. Rebuild images and apply
make secrets                       # keeps your secrets; renders the config again
make build
make up                            # recreates only changed containers

# 5. Run any init steps (all idempotent)
make init-pki                      # picks up new PKI roles if added
make init-db                       # applies new schema if added
make init-emqx
make init-apisix

# 6. Verify
make health
```

> `docker compose up -d` recreates only containers whose image or config
> changed; untouched services keep running. Named volumes (databases, Vault) are
> **preserved** across `make build` / `make up` / `make down`.

---

**If `make set-domain` was ever run on this host**, also follow "After
`make set-domain`" in [mqtt-emqx.md](mqtt-emqx.md) once the upgrade is done:

```bash
docker compose up -d --force-recreate vault-agent   # issues the broker certificate again
# only if the domain is an IP address:
make set-domain DOMAIN=<the same address>
make init-pki
```

### From 1.5.2 or earlier

Two things happen on the way to 1.5.3.

**`ADMIN_BYPASS_RATE_LIMIT=true` becomes `false`.** `true` was an earlier default.
With `false` the bootstrap admin has the same login rate limit as other accounts.
After you answer `y`, `make upgrade` keeps a copy of the old `.env` in
`backups/env-before-<version>-<time>` (mode 600), changes that one line and says
so. To turn it back on, set `ADMIN_BYPASS_RATE_LIMIT=true` in `.env` and run
`make up`; a later upgrade keeps it. If the upgrade goes back to the old release
by itself, the line is `true` again. **By hand**, change the line yourself before
`make up`.

**Some devices are treated differently.** Before `make upgrade` asks, it lists
them by device id, read from the running database (nothing is changed by the
list; if the database cannot be read it says so):

| Listed as | What 1.5.3 does | What to do |
| --- | --- | --- |
| server-TLS devices without a password | The broker refuses them. | Reset the password of each in the console and set it on the device. |
| device ids reserved in this release: they start with `tesa_mqtt_` or the name of one of the platform's own broker clients (`mqtt-bridge`, `ota-service`, ...), or equal a platform service user name (`bridge-user`, `mqtt_user`, `mqtt-bridge`, and those set in `.env`) | The id is kept for the platform. | Create the device again under another id and move the hardware to it. |
| devices with child devices whose type is not gateway | They cannot register new child devices. | Set their type to `gateway`. |

The `make update` of 1.5.2 or earlier does not print this list. To see it without
upgrading:

```bash
git fetch --tags && git show v1.5.3:scripts/upgrade.sh > .git/upgrade.sh && bash .git/upgrade.sh check
```

### From 1.5.0 or earlier

There are no data migrations, and nothing for you to do with `make upgrade`.
What is different:

- **Newer patch releases** of EMQX (5.10.6), Redis (7.4.12) and MongoDB (8.0.40).
  MongoDB is now pinned to the patch: until now an existing install never pulled
  the floating `8.0` tag again.
- **EMQX has a fixed node name** (`emqx@127.0.0.1`, set in `docker-compose.yml`).
  Before, it was named after the container's address (`emqx@172.19.0.9`) and kept
  its data in a directory of that name, so a new address (an upgrade, a restore
  on a new machine) started an empty broker. `make upgrade`, `make restore` and
  `make up` (which is what a by-hand upgrade runs, step 4 of section 3) copy what
  the broker had once: dashboard users added by hand, built-in authentication and
  ACL rows, bans, management API keys. `make up` does nothing when there is
  nothing to move. The old directory stays in the `emqx-data`
  volume. A copy of the data is also written to
  `backups/emqx-node-migrate-<time>.bin` (mode 600; it holds password hashes).
  Going back with `make upgrade`'s own roll-back loads that copy again.
- **Retained messages are kept on disc** (`EMQX_RETAINER__BACKEND__STORAGE_TYPE`).
  Until 1.5.0 they were kept in memory and every restart of EMQX dropped them.
  `make upgrade` and `make up` save the ones held in memory while the broker
  still runs and load them again. A broker that was stopped before loses what it
  held in memory, as it always did on a restart. The `emqx-data` snapshot of
  `make backup` holds the retained messages kept on disc.

  Retained messages use disc space and memory for as long as they are kept. EMQX
  has no limit set (`max_retained_messages = 0`); a device that retains many
  topics grows the `emqx-data` volume.
- **The restore** (`make restore`) makes a new `JWT_SECRET`: everyone signs in
  again.

To go back by hand after a successful upgrade, keep the broker's data first:
copy `scripts/emqx-node-migrate.sh` out of the checkout (an older release does not
have it) and, while the new release runs, run
`bash <copy> export backups/emqx-now.bin` and then `bash <copy> retire`. `retire`
stops the broker and sets the data of the fixed name aside in the `emqx-data`
volume (`emqx@127.0.0.1.retired-<time>`; nothing is deleted). Go back as in
section 6, and when the broker is up run `bash <copy> import backups/emqx-now.bin`.
Only what that script moves comes back (dashboard users, built-in authentication
and ACL rows, bans, management API keys, retained messages); sessions and anything
else EMQX held do not.

Why `retire`: without it the next upgrade finds the data of the fixed name again
and would bring back accounts and passwords that you changed or deleted on the
older release. The script now stops with a message instead of choosing (it does
not change anything), and tells you to run `retire`. `make upgrade`'s own
roll-back does this by itself.

If you skip the export and the import, the broker comes back with only the `admin` user:
the dashboard users you added, the bans, the built-in authentication and ACL rows and
the retained messages are gone.

### From 1.4.4 or earlier

**By hand, run `make secrets` before `make up`** (step 4): EMQX has new
listeners. `make secrets` keeps your passwords and writes
`config/emqx/emqx.conf` again from `emqx.conf.tpl`, replacing edits made to
`emqx.conf` itself (`make backup` saves a copy). Without it `make up` stops
before changing anything and tells you so. `make upgrade` does this for you.

**Every MQTT device disconnects during the update**, port 8883 included, while
EMQX restarts, and readings sent in that time can be lost. Devices that
reconnect by themselves come back once `make health` is green.

**Ports 8884 and 8084 move to a new container, `tesa-mqtt-edge`.** The ports and
the certificate stay the same, so devices and firewall rules need no change. If
you changed `listeners.ssl.servertls` or `listeners.wss.default` in
`config/emqx/emqx.conf.tpl` (cipher suites or limits), make the same change in
`config/mqtt-edge/nginx.conf`: devices now reach that file's settings.

The web page and HTTPS API offer the new key exchange once `make init-pki`
(step 5) has reloaded nginx. Check the result with
`bash scripts/pqc-check.sh localhost config/tls/ca-bundle.pem`.

### From 1.4.3 or earlier

The MQTT bridge now has its own listener, and it keeps readings until they are
stored: what it has not stored yet waits in EMQX. The limits are in
[mqtt-emqx.md](mqtt-emqx.md#4-the-internal-mqtt-bridge).

### From 1.4.1

- **Image tag.** An `.env` made up to 1.4.0 holds `BUILD_TAG=latest`.
  `make secrets` turns that line off, so the images carry the version you checked
  out. To run another tag, set `BUILD_TAG` again afterwards.
- **Older API keys** are now listed on the **API Keys** page for administrators.
  Revoke the ones you do not use (see [verification.md](verification.md) §5).
- **Removed endpoints.** `GET`, `POST` and `DELETE /api/v1/api-keys` never
  worked and are gone. Use organization API keys.
- **Device times** are stored as UTC. **Last Seen** saved earlier is corrected the
  next time the device connects or sends; times recorded once, such as the first
  connection, keep their old value.

### From 1.4.0

**Readings sent while `make up` runs can be lost.** The API and the MQTT bridge
are recreated. The broker stays up, so MQTT devices stay connected and their
publishes are acknowledged, but readings from those seconds are not stored
(about 40 seconds on a test host limited to one CPU core). HTTPS requests in
that time are refused and a device can send them again.

**Records without an organization.** Accounts now reach only the records of
their own organization, so a device or user with no `organization_id` is reached
by `super_admin` alone, and a standard API key with no organization can no longer
send readings. Count all three, then give them the organization they belong
to. The commands use the installation's own, `DEFAULT_ORG_ID` in `.env`
(`default-org` unless you set another):

```bash
mongo() {
  docker exec -e JS="$1" tesa-mongodb sh -c 'mongosh --quiet -u "$MONGO_INITDB_ROOT_USERNAME" \
    -p "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin "$MONGO_INITDB_DATABASE" --eval "$JS"'
}

# the installation's organization
ORG=$(sed -n 's/^DEFAULT_ORG_ID=//p' .env); ORG=${ORG:-default-org}

# how many there are
mongo 'for (const c of ["devices","users","api_keys"]) print(c, db[c].countDocuments({organization_id: {$in: [null, ""]}}))'

# give them the installation's organization
mongo 'for (const c of ["devices","users","api_keys"]) print(c, db[c].updateMany({organization_id: {$in: [null, ""]}}, {$set: {organization_id: "'"$ORG"'"}}).modifiedCount)'
```

**Certificate settings.** Settings saved before the upgrade refuse nothing until
an administrator chooses *Save and enforce* on the settings page (see
[certificate-lifecycle.md](certificate-lifecycle.md) §4.3).

**Removed endpoints.** These could not run and are gone. For a device API key use
`POST /api/v1/devices/<id>/regenerate-api-key`.

- `/api/v1/devices/<id>/api-key`
- `/api/v1/devices/api-keys/stats`
- `/api/v1/devices/<id>/auth/regenerate`
- `/api/v1/certificates/bulk/regenerate`
- `/api/v1/certificates/bulk/jobs`

---

## 4. Merging configuration changes

A new release may add `.env` keys or change config files:

- **New `.env` keys** — compare `.env.example` (new) with your `.env` and add any
  missing keys with sensible values. Existing secrets are untouched.
- **Secret-bearing config files are rendered from `*.tpl` templates.** The files
  `config/emqx/emqx.conf`, `config/apisix/config.yaml`,
  `config/apisix/apisix.yaml`, `config/emqx/auth-built-in-db-bootstrap.csv` and
  `config/nginx/conf.d/30-iot-mtls.conf` are **generated** (and git-ignored):
  `generate-secrets.sh` re-renders each one from its versioned `<name>.tpl`
  template on every run, injecting secrets from `.env`. **Do not edit the
  rendered files — your changes are overwritten on the next render.** To
  customise one, edit its `.tpl` template instead, then re-run
  `./scripts/generate-secrets.sh` (it is idempotent). After pulling a new
  release, review upstream changes to the `*.tpl` templates and re-render.
- **Other `config/` files** (mounted read-only, not templated) — if you
  customised one, merge the upstream changes into your copy.

---

## 5. Database & schema migrations

- **TimescaleDB** — `init-timescale.sql` uses `IF NOT EXISTS` / `if_not_exists`,
  so re-running `make init-db` safely adds new tables/indexes/aggregates without
  touching existing data.
- **MongoDB** — collections and indexes are created idempotently by
  `init-mongo.js` on first DB init. New collections/indexes added in a release
  may need a one-off command if your DB already exists; the changelog will call
  this out.

Always take a backup before any schema change so you can roll back.

---

## 6. Rolling back

Going back from 1.5.1 to an older release by hand: first keep the broker's data with
`export` and `retire` (see "From 1.5.0 or earlier" above), and load it with `import`
after the older release is up. `make upgrade`'s own roll-back does this by itself.

Going back from 1.5.8 to 1.5.7: a device that asks for receipts
([device-management.md](device-management.md), "Readings a device keeps while offline")
gets no answer from 1.5.7, sends its readings again, and they are stored as duplicate
rows. Either restore the pre-upgrade backup (step 3 below), or stop the request first:
change the device so that it sends its readings without the `receipt` field. The
platform has no switch for this.

If an upgrade misbehaves:

```bash
# 0. Only when going back to 1.4.4 or older: remove the MQTT edge, or it keeps
#    ports 8884 and 8084
docker rm -f tesa-mqtt-edge

# 1. Return to the previous version
git checkout v<previous-version>

# 2. Render the config files again, rebuild and bring up
make secrets                   # keeps your secrets
make build && make up
docker compose restart nginx   # reads its config files again

# 3. If data needs reverting, restore the pre-upgrade backup
make restore FILE=backups/tesaiot-community-edition-<pre-upgrade-timestamp>.tar.gz
make restart
make unseal
make health
```

The restore script in 1.3.9 does not work. After going back to 1.3.9, take the
script from the newer release before restoring:
`git checkout v1.4.0 -- scripts/restore.sh`.

Downgrades are only safe back to a version compatible with your current
on-disk data; when in doubt, restore the matching backup taken before the
upgrade.

---

## 7. Upgrading the underlying images

The pinned image versions live in `docker-compose.yml` (Vault, MongoDB,
TimescaleDB, Redis, EMQX, nginx, APISIX). To move to a newer base image:

1. Back up.
2. Bump the `image:` tag in `docker-compose.yml`.
3. Review that vendor's release notes for breaking changes (especially major
   MongoDB / PostgreSQL / EMQX jumps, which can require their own migration).
4. `make build && make up && make health`.

Pin to specific patch versions (as shipped) rather than `latest` for
reproducible, auditable deployments.
