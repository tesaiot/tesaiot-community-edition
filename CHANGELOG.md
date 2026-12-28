# Changelog

All notable changes to TESAIoT Community Edition are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.5.8] - 2026-12-29

Upgrade with `make upgrade` ([docs/en/upgrade.md](docs/en/upgrade.md)).

### Added

- A device that stores readings while offline can ask for a receipt over MQTT:
  each `(device, log, seq)` is stored once, and the answer arrives on
  `device/<id>/commands/telemetry_ack`. See
  [docs/en/device-management.md](docs/en/device-management.md).

### Changed

- Readings without a `receipt` are handled as before.

### Fixed

- **Download CA Certificate Chain** gives the intermediate and the root
  certificate. It gave the intermediate only, and clients such as mosquitto and
  Node.js refused to connect with that file: download it again.
- `make set-domain` also renews the certificate on the MQTT ports (8883, 8884,
  8084). They kept the old name until the services were recreated by hand.
- A slow machine gets five minutes, not two, before the message broker is
  reported unhealthy.
- The manual installation steps (docs/en and docs/th, `installation.md`) now
  initialise the databases before the API starts. In the old order, also the
  one published with 1.5.7, the stack did not come up complete.

### Before going back to 1.5.7

- Without a restored backup, a device that asks for receipts gets no answer
  from 1.5.7, sends its readings again, and they are stored as duplicate rows.
  Restore the pre-upgrade backup, or first stop the device asking: send its
  readings without the `receipt` field. See
  [docs/en/upgrade.md](docs/en/upgrade.md#6-rolling-back).

## [1.5.7] - 2026-12-23

A hardening release. Upgrade with `make upgrade` ([docs/en/upgrade.md](docs/en/upgrade.md)).

### Security

- Hardening of device data uploads.

### Changed

- Readings sent for an id that is not a registered device are not stored.

### Fixed

- `/api/v1/devices/telemetry` no longer answers 500 to a request with a client
  certificate.

## [1.5.6] - 2026-12-23

A hardening release. Upgrade with `make upgrade` ([docs/en/upgrade.md](docs/en/upgrade.md)).

### Security

- Hardening of device data uploads.

### Changed

- Readings and other requests made on a device's behalf follow the status of that device.

## [1.5.5] - 2026-12-23

Online and Offline now follow each device's connection. Upgrade with
`make upgrade` ([docs/en/upgrade.md](docs/en/upgrade.md)).

### Security

- Hardening of the web listener on port 443.
- Hardening of device sign-in over HTTPS.

### Changed

- A device that sends over HTTPS should be Active. One set to Inactive,
  Maintenance or Decommissioned is refused: `403 DEVICE_INACTIVE` with a client
  certificate, `401` or `403` with an API key.
- The device list answers with `connection_status`: `connected` or
  `disconnected`.
- A device that sends over HTTPS holds no connection: it is Online for five
  minutes after it was last heard.
- The status a device reports to `/api/v1/devices/status` is kept as
  `reported_status` and no longer replaces the connection.
- The Offline card counts every device that is not Online, including one that
  has never connected.
- Just after an upgrade, a device that was already connected and sends nothing
  shows Offline until it next connects.
- `make upgrade` restarts the web listener. If you update the files another
  way, run `docker compose restart nginx`.

### Fixed

- A device that disconnected was still recorded as connected.
- The Online and Offline cards, the status in the device table and details, and
  the status filter were worked out from the time a device was last seen. They
  now follow its connection. See "Online and Offline" in the README for an
  optional broker key that also corrects the status of devices that left while
  the API was stopped.

## [1.5.4] - 2026-12-23

A hardening release. Upgrade with `make upgrade` ([docs/en/upgrade.md](docs/en/upgrade.md)).

### Security

- Hardening of Server-TLS bundle downloads.

### Changed

- A Server-TLS or MQTT-QUIC bundle includes a new password or API key only when the
  certificate policy allows it. It is off unless an administrator
  turns it on in Certificate Management, Settings. Otherwise the item is left out and the
  bundle's README says so. If your own scripts ask a bundle for a password or an API key,
  turn the setting on first.

### Fixed

- After Add Device, the "Include Password" and "Include API Key" switches show what the
  certificate policy allows.
- A bundle download that cannot get the CA chain no longer replaces the device's password
  or API key.
- The quick start gives the repository address.

## [1.5.3] - 2026-12-23

A security fix and hardening release: upgrading is recommended for every installation.
Run `make upgrade` ([docs/en/upgrade.md](docs/en/upgrade.md)). Before it starts, it lists
the devices that need your attention. (`make update` of 1.5.2 or earlier does not list them: use
`make upgrade`.) It changes stored data, so a failed upgrade is not
undone by itself (`scripts/upgrade-irreversible.txt`). After upgrading, set new device
passwords, API keys and device certificates, and change the administrator password.

### Security

- Security fixes and hardening in sign-in, account permissions, broker permissions,
  credential storage and the default configuration.

### Changed

- After upgrading, `make upgrade` lists devices that need a new password.
- Reading or updating a device answers its public fields. A password or key is shown once,
  when it is created or reset.
- Credential actions, bundle downloads and key downloads follow the account's role and the
  holder of the device.
- Changing a device's status, organization API keys and certificate auto-renewal settings
  follow role permissions, and the console offers actions to the roles that may use them.
- Switching a device to server TLS shows its password once when a new one is made.
- Names of child devices registered by a gateway are plain text.
- Names reserved for platform services cannot be used as device ids.
- Sign-in limits count wrong passwords only: 5 for one account from one address, and 100
  from one address over all accounts, in 15 minutes (`LOGIN_MAX_FAILURES_PER_ACCOUNT`,
  `LOGIN_MAX_FAILURES_PER_IP`, `LOGIN_FAILURE_WINDOW`). A successful sign-in clears the
  count of that account. The refusal says how long to wait.
- Child devices are registered by a device of type `gateway`, up to 500 for each
  (`GATEWAY_MAX_CHILD_DEVICES`).
- `ADMIN_BYPASS_RATE_LIMIT` is `false` by default, and `make upgrade` sets it so, keeping a
  copy of `.env`.
- `make up` keeps `.env` readable by its owner only.
- The React dashboard example signs in with a pasted token and listens on 127.0.0.1.

### Fixed

- Adding a device in the console no longer fails with a server error on a new install.
- The HTTPS + mTLS bundle and the other key downloads made by the certificate service
  include the device's private key, where key retention is on.
- A key download answers with a message to issue a new certificate when the key on record
  is not the one of the current certificate.
- Hiding a newly generated device API key in the console no longer generates another one.
- "Download All" for a device certificate saves the certificate, CA chain and key files, or
  says which one is missing.
- The documented HTTPS telemetry address, the `mosquitto_pub` examples and the notes on
  which CA file to use are corrected.

## [1.5.2] - 2026-12-22

A small patch release on top of 1.5.1. To upgrade from 1.5.1, run `make update` and
then `make upgrade` ([docs/en/upgrade.md](docs/en/upgrade.md)). The new volume is
created for you: there is nothing to migrate and nothing to set.

### Fixed

- The MQTT bridge is no longer locked out of signing in when it is restarted several
  times in a row. It keeps the API token it was given in a small file of its own
  volume (`mqtt-bridge-state`, a cache that is safe to lose) and uses it again while it
  is valid, instead of signing in at every start. The API still checks the token on every
  request; a token it refuses is dropped and the bridge signs in again, and a kept token
  is not used after the API address, the account or its password changed. Sign-in for
  users is unchanged.

### Changed

- Continuous integration: the Python dependency check was adjusted for one imaging
  library (Pillow), and the unit-test job now installs the QR library its new test
  needs. There is no change to what the release ships.

## [1.5.1] - 2026-12-22

Newer patch releases of the broker and two databases, a fixed EMQX node name,
retained messages kept on disc, and sign-out and restore changes. There are no
data migrations. Read "From 1.5.0 or earlier" in
[docs/en/upgrade.md](docs/en/upgrade.md) before you start.

### Fixed

- The broker no longer starts empty when its container gets a new address.
  EMQX named itself after the address (`emqx@172.19.0.9`) and kept its data under
  that name, so a changed address (an upgrade, a restore on a new machine) left
  behind the dashboard users added by hand, built-in authentication and ACL rows
  and bans. The name is now fixed (`emqx@127.0.0.1`), and `make upgrade`,
  `make restore` and `make up` (what a by-hand upgrade runs) copy the data of an
  existing install once (`scripts/emqx-node-migrate.sh`): dashboard users,
  built-in authentication and ACL rows, bans, management API keys and retained
  messages. The old directory is not deleted. Going back with `make upgrade`'s own
  roll-back loads the copy again and sets the data of the fixed name aside, so a
  later upgrade does not bring back what was changed in between. Going back by hand
  takes `export` and `retire` first (docs/en/upgrade.md).
- A retained message no longer becomes a new reading, or a change to the device,
  each time the bridge starts. The broker hands over the retained message of every
  topic whenever the bridge subscribes. Up to 1.5.0 the bridge stored each retained
  reading again at every restart of the bridge alone, and each retained status
  moved the device's "updated" time (with the readings, its last-seen and
  last-telemetry times and its reading count too); a restart of the broker dropped
  the retained messages, so it did not repeat them. With retained messages now on
  disc the broker also hands them over after its own restart. The bridge now tells
  the API which messages are retained and from which topic. The API stores a
  retained reading only when it differs from the last reading of that device and
  topic (when the device sends its own time: when no row with that time and those
  values exists). A retained status is sent only when it adds something to the
  device; if the device cannot be read first, it is sent as before. A retained
  heartbeat is acknowledged and not forwarded. Messages that are not retained are
  unchanged. Limits: a device that sends no time and uses the same topic both
  retained and not retained can still get a repeat, as before; rows stored before
  this release carry no topic and count for every topic, so a device with several
  retained telemetry topics can get one repeat after the upgrade. There are two
  look-ups per retained reading, and each gives up after 50 ms (worst case about
  100 ms per retained value); the reading is then stored as before. Before a
  retained status the bridge reads the device with the new `?fields=metadata`
  option of `GET /api/v1/devices/<id>`, which answers the metadata only and does
  not count the device's readings; any other value of `fields` is ignored.
- Signing out answers 503 when it could not be recorded, instead of reporting
  success, and the admin screen says so. A token is not renewed unless the old one
  can be ended. When Redis is full it now drops what ends soonest
  (`volatile-ttl`), so cached readings go before sign-out records, and only
  reading lists of up to 100 rows are cached.
- `make install` and the other setup scripts no longer stop at random, most often at
  the last step of the Vault certificate setup ("step 7/7") on a busy machine. The
  scripts closed a pipe before the program writing to it had finished, and that made
  a run end with exit code 141 depending only on timing. They now read all of the
  output. `scripts/test-pipe-safety.sh` checks this and runs in CI.

### Changed

- EMQX 5.10.6 (was 5.10.0), Redis 7.4.12 (was 7.4.4) and MongoDB 8.0.40, now
  pinned to the patch (an existing install never pulled the floating `8.0` tag
  again). Vault 1.18.3, APISIX 3.11.0, TimescaleDB 2.17.2-pg14 and nginx are
  unchanged: their lines have no newer image.
- **Retained messages are kept on disc.** They were kept in memory and every
  restart of EMQX dropped them. `make upgrade` and `make up` save the ones held in
  memory while the broker still runs and load them again. They use disc space as
  long as they are kept, and no limit is set.
- Everyone signs in again after a restore: `restore.sh` makes a new
  `JWT_SECRET`. `make upgrade` does not sign anyone out.
- Vault no longer has a plugin directory, and APISIX no longer loads the
  `jwt-auth` plugin. The Edition ships no external Vault plugin and no route
  uses `jwt-auth`; if you added either yourself, put the setting back.

## [1.5.0] - 2026-12-20

Hybrid key exchange and `make upgrade`. There are no data migrations. Read "From
1.4.4 or earlier" in [docs/en/upgrade.md](docs/en/upgrade.md) before you start.

### Added

- **Hybrid key exchange (X25519MLKEM768)** on the web page, the HTTPS API,
  device HTTPS and password MQTT (443, 9444, 8884 and 8084). Clients without it
  connect as before. 8883 and 9443 are unchanged, and certificates are still RSA
  or ECDSA. `scripts/pqc-check.sh` shows what an installation accepts.
- **`make update` and `make upgrade`.** The first shows whether there is a newer
  release and what changed; the second upgrades to it, backs up first, goes on
  if it was cut off and goes back if it ends unhealthy. See
  [docs/en/upgrade.md](docs/en/upgrade.md).

### Changed

- Ports 8884 and 8084 are served by a new container, `tesa-mqtt-edge`, in front
  of EMQX. Ports and certificate stay the same. Every MQTT device disconnects
  while the update restarts EMQX; see "From 1.4.4 or earlier" in
  [docs/en/upgrade.md](docs/en/upgrade.md).
- MQTT over WebSocket reports the address of the connection itself.
- MQTT sign-in no longer depends on the port the broker reports.

## [1.4.4] - 2026-12-20

Fixes lost readings. There are no data migrations. Read "From 1.4.3" in
[docs/en/upgrade.md](docs/en/upgrade.md) before you start: run `make secrets`
before `make up`.

### Fixed

- Readings are no longer dropped when they arrive faster than the MQTT bridge
  forwards them one at a time, or while the API is unavailable or the bridge
  restarts. The bridge sends them in batches, acknowledges a message only after
  it is stored, and its broker queue holds 20,000 messages. Limits are in
  [docs/en/mqtt-emqx.md](docs/en/mqtt-emqx.md#4-the-internal-mqtt-bridge).
- Malformed readings are rejected one by one.
- `make health` and `make install` report the MQTT bridge as down while it is not
  connected to the broker and subscribed. A running container is no longer enough.
- `make up` stops, before changing anything, when EMQX's configuration was not
  written by this release's `make secrets`.

## [1.4.3] - 2026-12-20

Fixes that keep readings from being lost, and a clearer answer for a duplicate
device ID. There are no data migrations and no extra upgrade steps.

### Fixed

- Adding a device with an ID that is already in use answers `409`, not `500`.
- Readings that arrive together right after the API starts, on a new
  installation or after a restart, are all stored in TimescaleDB.
- The MQTT bridge reconnects within about 2 seconds of the broker coming back
  (before, up to 30 seconds), so fewer readings are missed after a restart.
  With the broker stopped for 45 seconds, the bridge was back 1.4 seconds after
  it, against 30.1 seconds before.

### Changed

- nginx updated to `nginx:1.30.9-alpine`, for `tesa-nginx` and the `admin-ui`
  image. `make pull` fetches it.

## [1.4.2] - 2026-12-20

Fixes. There are no data migrations. Read "From 1.4.1" in
[docs/en/upgrade.md](docs/en/upgrade.md) before you start.

### Added

- The **API Keys** page lists keys stored by earlier releases, marked **Older
  key**, to administrators, who can revoke them.

### Removed

- `GET`, `POST` and `DELETE /api/v1/api-keys`. They never worked. Use
  organization API keys.

### Fixed

- **Last Seen** and the other times set when a device connects or sends are
  stored as UTC, so they no longer run ahead by the server's time-zone offset.
- After upgrading from 1.4.0 the images carry the version you checked out:
  `make secrets` turns off the `BUILD_TAG=latest` left in `.env`.

## [1.4.1] - 2026-12-20

Stricter permission checks across the API, and fixes. **Please update.** There
are no data migrations. Read "From 1.4.0" in
[docs/en/upgrade.md](docs/en/upgrade.md) before you start.

### Changed

- **Access is checked by organization and by role** on more routes. A device or
  user with no `organization_id` is reached by `super_admin` alone; the upgrade
  guide shows how to give it one.
- `user`, `guest`, `viewer`, `operator` and `product_industrial_designer`
  accounts read, and change their own profile and password.
- An account gives a role only up to its own, and a role the platform does not
  know is refused.
- An `org_user` changes devices, resets their passwords and issues their API
  keys only for the ones it created or owns.
- A standard API key that names no device sends readings for the devices of its
  organization.
- An organization API key with scopes is limited to them: reading telemetry
  needs `telemetry:read`.
- **Reading system logs is stricter**, by organization and by role.
- **Certificate settings apply once an administrator chooses Save and enforce.**
  While the policy does not keep keys, downloads carry no stored private key,
  bundles included.
- A key pair the platform generated when a device was added is not used to
  encrypt downloads, because its private half was never kept.
- A device's registered public key must be a type the device can use; the error
  lists the accepted types.
- A downloaded file that holds a private key says so on the page.
- Readings sent while `make up` recreates the API can be lost.

### Removed

- Endpoints that could not run: `/api/v1/devices/<id>/api-key`,
  `/api/v1/devices/api-keys/stats`, `/api/v1/devices/<id>/auth/regenerate`,
  `/api/v1/certificates/bulk/regenerate` and `/api/v1/certificates/bulk/jobs`.
  For a device API key use `POST /api/v1/devices/<id>/regenerate-api-key`.

### Fixed

- Gateway telemetry upload, and BLE device registration with a gateway API key.
- The dashboard and certificate pages show measured figures only, and "-" where
  there is nothing to show.
- Telemetry received over HTTPS is counted on every route.
- Editing a user who was invited by e-mail saves.
- Resetting, changing and choosing a password work for invited accounts and for
  the administrator made at installation, and a reset is reported only once the
  new password is stored.
- Profile, preferences, activate and deactivate find every account.
- You can no longer delete your own account.
- "Forgot password" works from start to finish: the e-mailed code is sent and
  the new password is saved.
- The HTTPS bundle's README lists the files that are in it.
- Devices whose ids start alike can each use their own HTTPS API key.
- The button in the password-reset e-mail opens the code page, which can send a
  new code.
- Asking for a code gets the same answer for every e-mail address, and a code
  works only for what it was sent for. The password step it opens lasts 30
  minutes and is used once.
- `/api/v1/auth/forgot-password` and `reset-password` use the same code and
  pages as the sign-in screen.
- The public-key download button appears once a key is registered.
- Asking for a code accepts an e-mail address typed with capitals.
- The limit on asking for codes counts each visitor's address. Behind a load
  balancer, its visitors still share one limit.
- Invitation links work for addresses that contain `+`.
- Codes are left out of the API log.
- **Resend OTP** reports a failure when the e-mail cannot be sent.
- At startup, a device whose organization cannot be worked out joins
  `DEFAULT_ORG_ID`, not always `default-org`.

## [1.4.0] - 2026-12-19

Commands to a device, and fixes. There are no data migrations. To upgrade from
1.3.9, check out `v1.4.0` first and then run `make backup`: the backup in 1.3.9
does not work. Then run `make secrets`, `make build` (or `make pull` for the
pre-built images), `make up` and the init steps. If `make set-domain` was ever
run on this host, see "After `make set-domain`" in
[docs/en/mqtt-emqx.md](docs/en/mqtt-emqx.md). See
[docs/en/upgrade.md](docs/en/upgrade.md).

### Added

- **`ca-root.pem` in the Server-TLS bundles.** The Root CA alone, for a
  development board or a TLS library that takes a single CA certificate.
  `ca-chain.pem` is still there, and the device page says which is which.
- **Commands to a device.** `POST /api/v1/devices/<id>/commands/config`
  publishes a JSON object (at most 255 bytes) to the device's
  `commands/config` topic. It needs a signed-in user with the device-update
  permission in the device's organization. It says "sent" only when the broker
  acknowledged the message, and "unconfirmed" when it may or may not have been
  sent. Who sent what is in the audit log (`action=device.command`), written
  before anything is published.
  The device page has a **Command** tab for it, which shows Sent, Not sent or
  Unconfirmed, and under it the device's last five commands: when, who, what
  and the result. `GET /api/v1/logs/audit` takes `resource_id` to read one device's
  records.
- **`docs/{en,th}/mqtt-emqx.md` say which CA the MQTT TLS listeners send.**
  `8883`, `8884` and `8084` send the broker certificate and the intermediate CA,
  not the root, unlike `443`, `9443` and `9444`. The page shows how a client that
  pins a CA by fingerprint reads the intermediate's SHA-256 fingerprint.

### Changed

- **Reading logs is stricter**, by organization and by role.

### Fixed

- **Backup and restore work again.** `make backup` failed on the TimescaleDB
  step because no password was given, and a restore onto an empty stack did not
  bring the data back. The backup now stops with no archive when any part fails.
  The restore exits with a non-zero status when data did not come back, leaves
  the current telemetry in place when the TimescaleDB load fails, and keeps the
  permissions of the config files. The steps for a new machine have changed: see
  `docs/{en,th}/backup-restore.md` before you restore one.

- **The admin UI's pop-up messages appear again.** Downloading the CSV template,
  downloading a device's QR code and errors in the notification panel were sent to
  a component the app does not mount, so success and failure alike showed nothing.
- **Archive all and Mark all as read are off when there is nothing to act on.**
  This edition has no notification feed, and both buttons failed without saying so.
- **Devices can be imported from a CSV file again.** The upload form read the
  API answer one level too deep, so every file, valid or not, ended in
  "Failed to validate CSV" and the import button never appeared.
- **The downloadable CSV template imports.** Its example Trust M UIDs were 56 hex
  characters where 54 are required, so every row was rejected.
- **A CSV import now says what it did.** It lists the rows it did not create,
  with the reason (an ID that already exists is one), and counts only the devices
  it created. Before, rows whose ID existed were dropped, and the page's pop-up
  messages were never shown (they went to a component the app does not mount).
- **`make set-domain` with an IPv4 address writes it as `IP:` in the certificates.**
  It was written as `DNS:`, which clients never match against an address, so
  connecting by IP failed verification on 443, 9443 and 9444. On 9443 APISIX now
  also sends that certificate to a client that connects by address (no SNI), and
  is restarted after its config files are rendered. A value of digits and dots
  that is not a usable IPv4 address is refused.
- **The MQTT broker certificate follows `make set-domain`.** vault-agent kept the
  certificate it had already issued, so 8883, 8884 and 8084 went on presenting the
  old names until it neared expiry, for a domain name as well as an address. It is
  now issued again, by the same intermediate CA, whenever the names change, and
  EMQX now picks the new file up in about ten seconds instead of two minutes. After
  upgrading, see "After `make set-domain`" in [docs/en/mqtt-emqx.md](docs/en/mqtt-emqx.md).
- **Telemetry sent without a timestamp is stored as UTC.** `POST
  /api/v1/devices/<id>/telemetry/ingest` stored the container's local time, which
  was then read back as UTC: with the default `TZ=Asia/Bangkok` every reading
  appeared seven hours in the future. The device API key routes
  (`/api/v1/devices/telemetry`, `/api/v1/devices/status`) now write UTC too, and
  both "today" telemetry counters start at local midnight. Readings stored before
  this fix keep the shifted time; for up to seven hours after upgrading, one of
  them can still be shown as the latest value.
- **The MQTT bridge waits for the broker and the API instead of exiting.**
  After a host reboot the bridge could start before EMQX listened, exit, and be
  restarted by Docker, logging in each time. The sixth login met the per-IP
  limit (429, retry after about 15 minutes) and no telemetry reached the API
  until the window ended. It now retries within one process and honours
  `Retry-After`.
- **`make install` no longer stops with "container tesa-emqx is unhealthy".** EMQX
  can need a minute or more to answer on a small or busy host, and its health
  check now waits for it.

## [1.3.9] - 2026-12-17

A fix release. There are no data migrations. To upgrade, check out `v1.3.9`,
run `make secrets` (it adds the CA to an existing `server-cert.pem`, see below),
then `make build` (or `make pull` for the pre-built images) and `make up`. See [docs/en/upgrade.md](docs/en/upgrade.md).

### Fixed

- **nginx and APISIX send the bootstrap CA with the server certificate.**
  `generate-secrets.sh` wrote only the leaf to `config/tls/server-cert.pem`,
  so nginx (443, 9444) and APISIX (9443) presented a single certificate. A
  client that takes its trust anchor from the presented chain, such as BENTO
  Scene, failed the TLS handshake. The file now holds the leaf followed by the
  CA that signed it, on a new install and after `make set-domain`.

  **Existing installs:** the next `make secrets` (or `make install`,
  `make set-domain`) appends the issuing CA from `ca-bundle.pem` to a
  leaf-only `server-cert.pem`, re-renders `apisix.yaml` with the same chain and
  reloads nginx. A `server-cert.pem` that already holds a chain, or whose
  issuer is not in `ca-bundle.pem`, is left as it is.

- **A host without `setfacl` now stops at preflight.** On Linux, when the install
  is not run as root, APISIX reads its config files through a POSIX ACL. A host
  without the `acl` package only got a warning, the install carried on, and
  `tesa-apisix` restarted in a loop. `preflight-check.sh` now fails there and
  prints the install command for the distribution it finds.

- **APISIX could not read its rendered config on a non-root Linux install.**
  The `apache/apisix` image runs as uid 636, and `generate-secrets.sh` wrote
  `apisix.yaml` and `config.yaml` with mode 0600 owned by the installing user,
  so `tesa-apisix` restarted in a loop after `make install` and
  `make set-domain`. The files keep mode 0600 (`apisix.yaml` holds the TLS
  private key) and the script now grants the APISIX uid access only: `chown`
  when run as root, a POSIX ACL through `setfacl` otherwise. Set `APISIX_UID`
  if your image runs as another uid.
- **The Let's Encrypt webroot was not mounted.** nginx serves
  `/.well-known/acme-challenge/` from `/var/www/certbot`, and TLS Option B
  relies on it, but `docker-compose.yml` never mounted that directory. It now
  mounts `${CERTBOT_WEBROOT:-./config/certbot/www}` read-only. Option B in
  `docs/en|th/security-tls-mtls.md` now describes it.
- **`init-vault-pki.sh` printed a restart command that kept the old AppRole.**
  `docker compose restart` does not re-read `.env`, so the API kept the
  previous `API_ROLE_ID` / `API_SECRET_ID`. The script now prints
  `docker compose up -d --force-recreate vault-agent emqx api`.
- **OTP and password-reset emails failed to send.** `send_email_sync()`
  imported `nest_asyncio`, which the image does not install, called the plain
  sender with a template name, and returned an object where the OTP flow
  expected a dict. It now runs on the standard library event loop, sends
  through the templated path, returns a dict, and finds the packaged templates
  in `api/templates/email` (`otp_verification`, `password_reset`,
  `password_reset_success`, `welcome`).
- **The bootstrap organization admin could not manage users.** On `/users` the
  row Actions menu (View, Edit, Reset Password, Resend OTP,
  Activate/Deactivate) was hidden for the `admin` role that the setup wizard
  creates. `canManageUser()` now accepts `admin`, as `canCreateUsers()`
  already did.
- Removed two redundant local `get_db` imports in the certificates controller.

### Changed

- **Dependencies.** In `admin-ui`: react-router 7.18.7, ws 8.23.1,
  `@tailwindcss/vite` and tailwindcss 4.3.5. The `admin-ui` runtime image runs
  `apk upgrade` on top of the pinned `nginx:1.30.7-alpine` to take the current
  Alpine security updates. `orjson` is removed from the API requirements;
  nothing imports it. npm audit and pip-audit report zero findings.
- **Node-RED example.** `node-red` is now an optional peer dependency of the
  example plugin, as is usual for `node-red-contrib-*` packages; the Docker
  image provides it, and `./run.sh start` runs `npx node-red` locally.
- **Trivy ignore list.** `.trivyignore` lists the `tar` advisories inside the
  npm that `@node-red/registry` bundles in the Node-RED example. No npm release
  bundles a fixed `tar` yet, and each entry expires on 2027-01-15.

## [1.3.8] - 2026-11-19

### Security

- **An organization API key could write telemetry.** The API-key checks on
  `POST /api/v1/telemetry`, `/telemetry/batch` and `/devices/telemetry` never
  looked at the key's role or scopes, so a key issued as `devices:read
  telemetry:read` was accepted for writes. An org key on a write route is now
  `403 API_KEY_READ_ONLY`; an unknown key stays `401`.
- **A device id starting `tesa_mqtt_` could read the whole fleet.** The EMQX ACL
  webhook gave any such username a subscription to `device/+/telemetry`, and a
  serverTLS device's username is its device id, so registering `tesa_mqtt_x` was
  enough (measured: 56 messages from 4 other devices in 70 s). The branch is
  removed, and `validate_device_id` refuses the reserved prefix in any case.
- **NGINX CVE-2026-123007 (HTTP/2 flow control) and the other CVEs nginx
  fixed on 2026-11-18**, among them CVE-2026-123633, CVE-2026-121810,
  CVE-2026-123634 and CVE-2026-118899. `tesa-nginx` and the `admin-ui` image
  move from `nginx:1.27.5-alpine3.21` to `nginx:1.30.7-alpine`, which fixes
  all of them.
  The edge keeps HTTP/2 on 443.
- **APISIX serves HTTP/1.1 only on 9443.** `apache/apisix:3.11.0-debian`
  bundles OpenResty 1.25.3.2, and no fixed OpenResty release exists yet.
  `apisix.enable_http2: false` is our interim measure until one does; see
  `SECURITY.md`. No CE client of 9443 needs HTTP/2.
- **Dependency advisories down to zero.** At the start of this work pip-audit
  reported 67 distinct advisories in the `api` requirements, npm audit 9 in
  `admin-ui`, and Trivy 76 HIGH/CRITICAL findings in the Node-RED example's
  lockfile. All three scanners are now clean.
  - `api`: Werkzeug 3.1.9, PyJWT 2.15.0, pymongo 4.18.3 with motor 3.7.0,
    cryptography 50.0.0 with pyOpenSSL 26.4.0, aiohttp 3.14.4, msgpack 1.2.3;
    `mqtt-bridge`: python-dotenv 1.2.2.
  - **FastAPI 0.133.0, Starlette 1.3.1 and pydantic 2.7.4** for the
    device-management mount, the framework migration 1.3.7 deferred. FastAPI
    from 0.126 on requires pydantic 2, so the models move to the pydantic 2
    API; the behaviour pydantic 1 gave implicitly (optional fields without a
    default, number-to-string coercion) is now explicit, and the old and new
    models were compared case by case. One visible change: a request to
    `/api/v1/device-management/*` with no `Authorization` header now gets
    401 instead of 403, which is what newer FastAPI returns for a missing
    bearer token. The admin UI answers a 401 by asking the user to sign in
    again (`services/api/apiClient.ts`).
  - **python-jose is gone.** Its only caller, the FastAPI bearer-token check,
    now uses PyJWT like every other JWT path. That removes python-jose's
    unfixed CVE-2026-85394 and, with it, ecdsa and pyasn1.
  - `admin-ui`: npm audit fix, plus zod 4.6.6 and vitest 4.1.12 (both major).
  - The Node-RED example moves to Node-RED 5.0.10 and therefore Node.js 22.9:
    Node-RED 4 depends on an npm 10 that bundles vulnerable packages.


### Fixed

- **A telemetry read lagged the write by up to five minutes.** Reads cache a
  device's latest values for 300 s, but only one ingest path dropped that cache,
  so a poller kept seeing the first value (measured: `seq=1` for 70 s while the
  device published every 5 s). Every function that stores telemetry now drops
  the device's cached reads after the row is stored, and a source check fails
  for any new one that forgets.

## [1.3.7] - 2026-09-06

### Security

- **Dependency advisories: 85 known vulnerabilities across 14 packages, down to
  31 across 7.** The Flask 3 stack (Flask 3.1.3, Werkzeug 3.1.8, Flask-Cors
  6.0.5, Flask-JWT-Extended 4.7.4, Flask-Limiter 4.1.1) and PyJWT 2.13.0 came
  from branches already prepared for them; `aiohttp` 3.14.2, `cryptography`
  46.0.3, `pyOpenSSL` 25.3.0, `marshmallow` 3.26.2, `msgpack` 1.2.1 and
  `python-dotenv` 1.2.2 are added here, each within its current major.

  What remains is `starlette` 0.27 and the `fastapi` 0.100 that pins it. Their
  fixes land in starlette 1.x, which is a framework migration rather than a
  version bump, and it needs its own change and its own verification.

### Fixed

- **Live telemetry streaming never connected.** `websocket_telemetry` built its
  own database connections from raw environment variables rather than the URIs
  `core/config` assembles — and compose passes the parts, not the URIs. So
  `MONGODB_URI` was unset, the fallback connected without credentials, and every
  aggregate (which is what a change stream issues) was refused inside a
  five-second retry loop: 336 errors in ten minutes and no streaming at all. The
  Redis client in the same function was built from host and port alone, omitting
  `REDIS_PASSWORD`, so a password-protected Redis refused it with NOAUTH.

## [1.3.6] - 2026-09-06

### Fixed

- **A `POST` with no body returned 500 on eleven endpoints that do not need one.**
  Each reads `request.get_json() or {}` — the `or {}` says the body is optional,
  and one docstring says so outright — but Flask raises 415 inside `get_json()`
  before the `or` is evaluated, and the generic handler renders that as
  *"An unexpected error occurred"*. So the documented
  `curl -X POST .../regenerate-api-key -H "Authorization: Bearer …"` failed while
  the same call carrying `-d '{}'` succeeded, which is why it survived: every
  internal caller sends JSON. `silent=True` on all eleven.
- **The three web examples did not build, test, or point at your own install.**
  `nodered-integration` failed to compile: `lib/client.ts` was ported to fetch
  while all five nodes still typed it as `AxiosInstance` and called it with
  axios semantics. `react-telemetry-dashboard` proxied `/api` to a hosted
  service, shipped a test file written against the pre-CE client (all ten cases
  failing), and had no `test` script. `live-streaming-dashboard` carried a
  cloud broker URL in `.env.example` and its README table although the code had
  been repointed, embedded a screenshot that does not exist, asked for a jsdom
  environment it did not depend on, had no tests, and ran `vitest` in watch
  mode so `npm test` never exited.
- **The C device examples built nothing on a bare `make`** — `mg_fetch.mk`
  defines `deps` and is included before `all` is declared, so `deps` became the
  default goal. Their `certs_credentials/README.md` also named files the code
  does not open and omitted `api_key.txt`, which mTLS needs.
- **`mqtt-telemetry-simulator` raised `TypeError` on every disconnect**, so its
  reconnect path was unreachable: paho 2.x passes `disconnect_flags`, which the
  handler did not accept.
- **The React dashboard documented an authentication it does not use.** The UI
  had an API-key field feeding a config value nothing sends; reads are JWT-only.

### Changed

- `examples/README.md` now opens with a how-to that runs: register a device,
  collect credentials, point an example at your install, and confirm the rows
  reached TimescaleDB. Every command in it was executed against a running stack
  — including the one that turned out to return 500.
- `examples/images/screenshots/react-telemetry-dashboard.png` recaptured against
  a live install; the previous image showed a UI that no longer exists.

## [1.3.5] - 2026-09-06

### Security

- **A device certificate authenticated more than the device it was issued to.**
  The MQTT auth webhook compared the certificate CN against the client id with
  `client_id in peer_cert_cn or peer_cert_cn.startswith(client_id)` — containment,
  where the comment beside it said "CN matches device_id". Against a running
  broker, `sensor-10`'s own genuine certificate connected as `sensor-1`, received
  CONNACK 0, published to `device/sensor-1/telemetry` and subscribed to
  `device/sensor-1/commands`. Any device id that is a substring or prefix of
  another device's id was a key to that device. The comparison is now equality,
  and after the change that connection is refused while both devices still
  authenticate as themselves.

- **The Vault Agent's cache listener was reachable from every container.**
  `vault-agent.hcl` bound `0.0.0.0:8100` with `tls_disable` and
  `cache.use_auto_auth_token`, so anything on the internal network inherited the
  agent's Vault identity without presenting a credential. From another container,
  with no token, `POST pki-int/issue/emqx-server` returned a certificate for an
  arbitrary common name — with its private key — signed by the intermediate CA.
  Combined with the CN defect above, one compromised container could mint an
  identity and then use it. The listener is now loopback-only; nothing consumed
  it across the network.

- **Logging out did not log you out.** `logout()` blacklists the token and the
  Flask path checks that blacklist, but the FastAPI dependency never did, so a
  token kept working on every FastAPI-served route after its owner logged out.
  The dependency now consults the same blacklist, and fails closed only on a hit
  so an unreachable Redis cannot lock anyone out.

- **Tokens issued in the same second were byte-identical.** The JWT payload had
  no `jti` and every other field is second-granularity: twelve rapid logins
  produced four distinct tokens. Blacklisting one logged out every session that
  had signed in during that second, and logging out then straight back in handed
  you the token just blacklisted. Tokens now carry a `jti`.

### Fixed

- **The C device examples built nothing on a bare `make`.** `mg_fetch.mk`
  defines `deps` and is included before `all` is declared, so `deps` became the
  default goal: the command printed how to install a TLS library and exited 0
  with no binary.
- **`certs_credentials/README.md` named files the code does not open** — it asked
  for `client.pem`/`client.key`, the client opens `client_cert.pem`/`client_key.pem`,
  and the downloaded bundle contains `<device_id>.pem`/`<device_id>.key`. It also
  omitted `api_key.txt`, which mTLS needs: without it the client sends a null MQTT
  password and the broker answers `bad_username_or_password` after a successful
  TLS handshake, which reads like a certificate fault.
- **Setup steps sent self-hosters to a hosted portal** to collect credentials for
  the instance they had just installed. They now point at the address `install.sh`
  prints.
- **`mqtt-telemetry-simulator` raised `TypeError` on every disconnect.** It selects
  `CallbackAPIVersion.VERSION2` and requires `paho-mqtt>=2.0.0`, which passes
  `disconnect_flags`; the handler did not accept it, so the exception was raised
  inside the paho network thread and the reconnect path was never reached.

### Added

- Regression tests for the certificate-to-device binding
  (`services/api/tests/unit/test_mtls_cn_binding.py`), covering the substring and
  prefix cases that distinguish equality from containment.

## [1.3.4] - 2026-09-06

### Fixed

- **A default install created an operator account that its own sign-in page
  refused.** `generate-secrets.sh` derives `ADMIN_EMAIL=admin@${DOMAIN}`, and
  `DOMAIN` falls back to `localhost`, so every install that does not pass
  `--domain` gets `admin@localhost` — the address `install.sh` then prints as
  the bootstrap login. The sign-in form validated with zod's `.email()`, which
  requires a dot in the domain, so it rejected that address with *"Please enter
  a valid email address."* before a request was ever sent. The API accepts it,
  and so does the browser on `<input type="email">`; only the form disagreed.

  The UI held three different rules: `.email()` in the three auth schemas,
  `/^[^\s@]+@[^\s@]+\.[^\s@]+$/` in the forgot-password modal, and a looser
  `/^[^\s@]+@[^\s@]+$/` in the setup wizard — so the wizard accepted an
  address the sign-in page would go on to refuse, and an operator could finish
  first-run setup and be locked out by it.

  All of them now use one validator, `src/lib/email.ts`, built on the WHATWG
  "valid e-mail address" definition the browser already enforces. Single-label
  domains (`localhost`, a container name, an internal host) are accepted, as
  RFC 5321 has always allowed; malformed input is still rejected. Existing
  installs are fixed by the new image alone — no re-provisioning, and no change
  to any stored credential.

### Added

- **`Admin UI unit tests` CI job** running `vitest`, plus the first tests in
  `services/admin-ui` (`src/lib/email.test.ts`, 19 cases covering every address
  the installer can issue). It is a separate job from `Build admin UI` on
  purpose: that job lints before it builds, so a failing test placed after the
  lint step would not be reached while the lint backlog stands.

## [1.3.3] - 2026-09-06

### Fixed

- **The job that proves the admin UI still builds had not built anything for
  months.** `Build admin UI` runs `npx eslint src` before `tsc` and `vite build`,
  and eslint exited 1 on 900 errors — 899 of them `no-explicit-any` — so the two
  steps that actually verify the build never ran. A genuinely broken UI and a UI
  with 899 untyped values looked identical from CI.
  `no-explicit-any` is now a warning, and the count is ratcheted: CI reads
  `services/admin-ui/.eslint-any-baseline` (899) and fails if the number grows.
  New code cannot add one, the existing ones can be typed a file at a time, and
  the build is verified again in the meantime. Removing all 899 is a typing
  effort with its own work package, not a cleanup.
  The one error that was not `no-explicit-any` is fixed rather than downgraded:
  `withErrorBoundary<P extends {}>` in `error-boundary.tsx` now constrains to
  `object`, because `{}` admits `0` and `""`.

## [1.3.2] - 2026-09-06

### Fixed

- **Two model helpers called a pydantic 2 API while the project pins pydantic 1,
  so they raised `AttributeError` on a live path.**
  `CSRWorkflowStatusModel.to_mongo_dict()` and `EnhancedDeviceLog.to_mongo_dict()`
  called `model_dump(by_alias=True, exclude_none=True)`, which exists only in
  pydantic 2; `services/api/requirements.txt` pins 1.10.13. Every CSR workflow
  status and every enhanced device log failed at the moment of writing the
  document — `csr_workflow_service.py` and `enhanced_device_log_service.py` both
  go through those helpers before inserting, and the EMQX events webhook reaches
  the first of them when a device connects. The blueprint is guarded, so the API
  still booted and the feature simply stopped working.
  Both files state their target major in a comment a few lines above the fault
  (`# Pydantic v1 compatibility - use allow_population_by_field_name instead of
  v2's populate_by_name`), so this was a slip against the file's own stated
  intent rather than a deliberate upgrade. Both now call
  `dict(by_alias=True, exclude_none=True)`, the pydantic 1 spelling of the same
  operation. Verified rather than assumed: both models rendered through
  `to_mongo_dict()` under pydantic 1.10.13 with `.dict()` and under 2.9.2 with
  `model_dump()` produce identical documents, including a case exercising nested
  models, `None` values inside nested structures and an undeclared extra field.
  Neither call site passes `mode=`, so no pydantic 2 behaviour is given up.
  Migrating the service to pydantic 2 remains the right long-term answer — 1.10
  is end of life — but it is separate work: `Field(regex=)` is removed in v2, and
  the eight `allow_population_by_field_name` configs stop populating aliases
  there, which on these models means `_id` silently becomes a random UUID.

- **A form hook ran conditionally, which is the "rendered fewer hooks than
  expected" crash.** `useFormField` called `useFormContext()` after an early
  return, so the hook ran on some renders and not others. The call moved above
  the guard, and the guard widened to cover a null form context.

- **A block of JSX wrapped three sibling elements in one expression**, which is a
  parse error. `tsc` stops at parse errors before any semantic checking, so that
  single line was hiding 721 type errors across 136 files. Those remain — the
  build does not type-check them today — but they are now visible to anyone who
  turns type-checking on.

- **Two CI jobs failed before they ran anything.** `shellcheck` had been red
  since v1.3.0 on an unused variable in `reset-setup.sh`, and both Trivy jobs
  died resolving an action tag upstream had removed, so nothing in this
  repository had ever actually been scanned. A genuinely broken build looked
  exactly like the status quo.

### Security

- **Removed `authlib`.** Trivy's first completed dependency scan reported
  authlib 1.3.2 / CVE-2026-27962 as CRITICAL — an authentication bypass via the
  JWK header. Nothing imported it: one grep hit across the repository, and that
  hit was the requirements line itself. It came along when CE was split out of
  the full platform. JWT handling here is PyJWT.

- **The two dashboard examples no longer run nginx as root.** Both inherited
  `nginx:alpine` and never dropped privileges. An example is what people copy
  from, so shipping one that runs as root in a distribution documenting
  ETSI EN 303 645 teaches the opposite of the point. They now use the treatment
  the admin UI image already had, listening on 8080 because an unprivileged
  process cannot bind below 1024; the published ports are unchanged.

### Added

- **Unit tests for model serialisation** (`services/api/tests/unit/test_model_serialisation.py`)
  — six tests that import the real models and exercise `to_mongo_dict()`,
  including the nested and `exclude_none` shapes. Proven in both directions: with
  the fix reverted they fail, with it applied they pass.

- **A guard against calling the wrong pydantic major**
  (`scripts/check-pydantic-major.sh`, wired into the lint job). It reads the pin
  out of `requirements.txt` and rejects the spellings that pin forbids, in both
  directions, so a future migration flips the check by editing one line. Neither
  `ruff` nor `compileall` could see the fault it guards against: `model_dump()`
  is a valid attribute access to both, and CI installed neither pydantic nor the
  models. The unit-test job now installs pydantic by reading the same pin rather
  than repeating the version number.

- **`docs/en/dependency-upgrades-2026-08.md`** records the triage of the
  remaining 82 dependency findings — which can be done safely, which need their
  own branch and test cycle, and which cannot be verified on the build host at
  all.

## [1.3.1] - 2026-08-06

### Fixed

- **Telemetry timestamps now say which timezone they are in.** MongoDB stores
  BSON dates in UTC and pymongo hands them back with no `tzinfo`; a bare
  `.isoformat()` on one of those produces a string with no offset, and every
  browser reads that as *local* time. With the compose default
  `TZ=Asia/Bangkok`, the dashboard telemetry chart therefore rendered seven
  hours behind the instant that was actually recorded. The new
  `api/utils/timefmt.py` refuses to guess between the two kinds of naive
  datetime — `utcnow()` produces naive UTC, `now()` produces naive local, and
  they need *opposite* corrections — so the caller states which it holds with
  `iso_from_utc_naive()` or `iso_from_local_naive()`. Fixed on the paths that
  reach a browser: `GET /api/v1/devices/<id>/telemetry` (what the admin UI
  chart reads), `GET /api/v1/telemetry/unified/<id>` (what the shipped React
  dashboard example reads), the device-details telemetry summary, the shared
  `fix_telemetry_data()`/`fix_certificate_data()` shapers, and every payload on
  the `/ws` telemetry socket. Deliberately unchanged: the TimescaleDB read path
  (its `time` columns are `TIMESTAMPTZ`, so psycopg2 already returns an aware
  datetime), the call sites that append their own `'Z'` (adding an offset there
  would emit `...+00:00Z`, which is `Invalid Date`), and internal bookkeeping
  timestamps that are never serialised.
- **Certificates no longer all report "0 days until expiry".** Once
  `valid_to` carried a UTC offset, the `days_until_expiry` arithmetic beside it
  was still comparing against a naive `datetime.now()`. Subtracting a naive
  datetime from an aware one raises `TypeError`, the surrounding `except`
  swallowed it, and every certificate came back with `0` — an expiry warning
  that fires constantly is one nobody reads. Both sides are now aware.
- **OPTIGA™ Trust M devices are matched by UID without regard to hex letter
  case.** The device reports its UID uppercase in the MQTT client id
  (`CD16334D…`) while the platform stores it lowercase when the device bundle
  is generated (`cd16334d…`). The UID is hex, so the case carries no meaning,
  but an exact match rejected devices whose record was sitting right there —
  logged, misleadingly, as *"Trust M device not pre-registered"*. Both halves
  are fixed: the device lookup in `mqtt_auth_service`, and the ACL lookup in
  `emqx_auth` — where a miss was worse than a refused connection, because the
  device connected successfully and then silently carried no telemetry. The
  lookup uses a small `$in` set rather than a case-insensitive regex so the
  `trustm_uid` index stays usable.

### Added

- **Trust anchors that are not part of the Vault PKI now survive certificate
  renewal.** `vault-ca-bundle.pem` is rewritten from the Vault bundle on every
  renewal, so a CA appended to it by hand — an organisation's own device CA, or
  the Infineon factory CA needed to accept an OPTIGA™ Trust M secure element —
  disappeared the next time the server certificate rotated. Devices that had
  worked for weeks began failing with `unknown_ca` while the broker still
  reported healthy. Drop the certificate in
  `/opt/emqx/etc/certs/trust-anchors.d/` instead and `split-emqx-bundle.sh`
  re-appends it on every run. The directory is created automatically; files
  that do not parse as a PEM certificate are skipped with a warning rather than
  appended, since a truncated anchor would corrupt the bundle and stop every
  TLS listener. Documented in `docs/{en,th}/security-tls-mtls.md`.
- **`healthcheck.sh` now reports an `emqx-tls` row.** `emqx ctl status` answers
  "is the broker alive?", which stays green while every TLS handshake is being
  refused. The new check covers the two things that actually have to hold: that
  the broker can *read* its key, certificate and CA bundle (asked from its own
  side — `docker exec` runs as the image's uid, so a root-owned key that EMQX
  cannot open is caught), and that the `ssl:mtls` and `ssl:servertls` listeners
  are genuinely running.
- **Python unit tests and a CI job to run them.** `services/api/tests/` with
  coverage of the timestamp helpers, the two response shapers that use them,
  and the Trust M UID matching. They need no running stack. CI runs the suite
  twice — once under `TZ=Asia/Bangkok` and once under `TZ=UTC`; if the two runs
  ever disagree, a timezone assumption has leaked back into the code.

### Changed

- **Capabilities that belong to Enterprise Cloud are now labelled as such.**
  The admin UI told the operator to "trigger a Protected Update job" to rotate
  an OPTIGA™ Trust M device onto platform-issued credentials, but Protected
  Update is not shipped in the Community Edition (see `PRINCIPLES.md` and
  `examples/security/ncsa/`) — there is no such job in this build. Instructions
  for a button that is not there read as a broken install long before they read
  as an edition boundary. Those screens now carry an *Enterprise only* marker
  and point at the CSR workflow, which is the supported way to do the same
  rotation here. The inert `PROTECTED_UPDATE_*` settings and the
  `mqtt-bridge-protected-update` service identity are annotated rather than
  removed, so the configuration surface still matches Enterprise Cloud for
  anyone migrating between the two.

## [1.3.0] - 2026-07-09

### Added

- **Verified examples suite (`examples/`).** A selective port of the developer-hub
  examples to Community Edition — 12 units across four categories, each adapted to
  CE endpoints/auth and exercised against a live install (telemetry confirmed in
  the `device_telemetry` hypertable; mTLS certificates enrolled through Vault PKI):
  - *Embedded devices* — serverTLS clients in Python (`rpi-servertls`) and
    C/Mongoose (`device-servertls`), an mTLS C client (`device-mtls`), ESP32
    serverTLS firmware (contract-verified on a host simulator), and the shared
    `common-c` Mongoose transport library.
  - *Integrations* — an MQTT telemetry simulator (serverTLS + username/password
    auth added; CE rejects anonymous/plaintext clients) and CE-adapted n8n
    workflows.
  - *Security* — a runnable OPTIGA/PSE84-style secure-element mTLS client
    (on-chip-style EC keygen → CSR → Vault-signed certificate → mTLS publish) and
    a CE-scoped NCSA / EN 303 645 mapping.
  - *Applications* — a React telemetry dashboard (JWT login + CE REST endpoints,
    recharts) and a live MQTT-over-WebSocket streaming dashboard, both charting
    real CE data; Node-RED custom nodes (missing upstream `client.ts` restored so
    the TypeScript builds).
  - Every runnable unit ships a **real-data snapshot** captured from a live
    install, plus per-example CE notes documenting the adaptations: endpoint and
    auth boundaries (API-key = telemetry ingest only, reads are JWT), the mTLS
    requirement to send `username=device_id` + a non-empty password (device API
    key) so the auth webhook can validate the client-certificate CN, and the
    internal-service-account pattern (`mqtt-bridge-*` + `MQTT_BRIDGE_PASSWORD`)
    for fleet-wide MQTT subscriptions.

### Fixed

- **First-run bootstrap CA now carries `keyUsage`, so strict TLS clients can
  verify the HTTPS edge.** `generate-secrets.sh` issued the self-signed bootstrap
  CA without the `keyUsage` extension (and the nginx server leaf without
  `extendedKeyUsage`), so OpenSSL-3-based clients — Python `requests`, Go, Java —
  rejected `https://<host>` with *"CA cert does not include key usage extension"*
  even when given the correct `ca-bundle.pem`. New installs now issue the CA with
  `basicConstraints=critical,CA:TRUE` + `keyUsage=critical,keyCertSign,cRLSign`
  and the server leaf with `keyUsage` + `extendedKeyUsage=serverAuth`.

  **Upgrade note (existing installs):** the fix only affects newly generated
  bootstrap material — an existing install keeps its old certificate until you
  regenerate it:

  ```bash
  rm config/tls/server-cert.pem   # force the bootstrap TLS material to regenerate
  make secrets                    # re-issues the bootstrap CA + server cert
  make init-pki                   # re-appends the Vault chain to ca-bundle.pem
  make restart s=nginx
  ```

  Then redistribute `config/tls/ca-bundle.pem` to any REST/HTTPS clients that pin
  it. MQTT (`8883`/`8884`) is unaffected — EMQX chains to the Vault intermediate
  CA, which always carried proper `keyUsage`.

## [1.2.1] - 2026-07-02

### Security

- **Hardened the log-analytics time-range against SQL injection
  (defense-in-depth).** `get_log_analytics()` built a SQL `INTERVAL` literal by
  string-slicing the caller-supplied `time_range` and interpolating it into four
  queries. It was not reachable (both callers whitelist `time_range`), but the
  function now validates the numeric part to digits and fixes the unit to
  `hours`/`days`, so nothing caller-controlled can reach the SQL string.
- **Stopped logging personal data.** `get_all_organizations()` dumped the full
  authenticated-user object to stdout and `logger.error` on every call (PII in
  logs + error-log pollution); removed.

A security review of v1.2.0 otherwise found no exploitable issues: the setup
wizard is constant-time, fail-closed and one-shot; the API has no Docker socket;
management ports bind to localhost; CORS is fail-closed; and no secrets are
committed.

## [1.2.0] - 2026-07-02

### Added

- **First-run setup wizard.** Install with `make install WIZARD=1` and claim the
  instance from the browser at `/setup`: a four-step wizard (welcome + health →
  administrator → organization → review) gated by a one-time, per-install
  `SETUP_TOKEN` the installer prints — proof of host ownership, never a default
  credential (ETSI EN 303 645 5.1-1/5.1-2; OWASP ASVS 2.5.4). The wizard
  enforces the platform's strong-password policy on the administrator (closing
  the gap where an env-seeded password was never validated), names the single
  organization, and completes atomically with an audit-log entry.
  - **One-shot, server-side.** Once an administrator exists every setup
    endpoint permanently refuses (HTTP 410) — even with the real token — and
    later probes are logged as security events. Completion state lives in
    `system_config` next to the accounts it protects.
  - **Headless installs unchanged.** Plain `make install` still seeds the admin
    from `ADMIN_EMAIL`/`ADMIN_PASSWORD` (first boot only) and auto-skips the
    wizard; existing deployments are backfilled as already-set-up on upgrade.
  - **Host-only recovery.** `make reset-setup` (typed confirmation required)
    removes the admin accounts, rotates the token and reopens the wizard —
    devices, telemetry and certificates are untouched. There is deliberately no
    web-reachable reset.
  - The sign-in page redirects to `/setup` while the instance is unclaimed;
    `scripts/smoke-test.py` now requires explicit credentials instead of
    embedded fallbacks.

## [1.1.8] - 2026-06-21

### Fixed

- **Dashboard device counts no longer exceed the enrolled fleet.** The
  telemetry-derived counts ("active devices (1h)", "devices enrolled (24h)" and
  "active now") counted every distinct `device_id` seen in the time-series
  store, including ids whose device record no longer exists (decommissioned or
  test devices whose telemetry has not yet aged out) — so the dashboard could
  show e.g. *12/3 active* or 14 "enrolled" with only 3 registered devices. All
  three now count only **registered** devices that reported telemetry in the
  window (a shared `_count_registered_devices` intersection), so the figures are
  always a subset of the enrolled fleet.

## [1.1.7] - 2026-06-21

### Fixed

- **Dashboard "Platform Health Score" is accurate.** The detailed system-health
  endpoint built its per-service status only from Docker container stats, which
  the Community Edition API cannot read (it runs without a Docker socket, by
  design). With no containers every service fell back to `unknown`, so the
  dashboard showed **0%**, **0/8 services healthy**, and a misleading **CPU 0% •
  MEM 0%**. It now derives each service's status from the API's own probes
  (MongoDB / Redis / Vault clients, plus the API itself), reports a real
  `platform_health_score`, drops the phantom Prometheus "monitoring" service
  that CE does not ship, and returns CPU/MEM as `null` (the UI hides them) since
  CE has no metrics aggregator.

## [1.1.6] - 2026-06-21

### Fixed

- **Clean application logs.** Several non-fatal conditions that spammed the API
  log are resolved:
  - The time-series telemetry poller ran `MAX(location)` on a JSONB column
    (`function max(jsonb) does not exist`) every few seconds; it now takes one
    value from each `(device_id, time)` group via `array_agg`.
  - The `api_metrics` and `system_logs` observability tables are now created by
    the TimescaleDB init (and on existing installs), so per-request metrics and
    structured logs land instead of logging `relation ... does not exist`.
  - The device-side certificate blueprint was registered twice; the duplicate
    registration (which aborted the certificate-monitoring route setup) is
    removed.
  - PKI role verification at startup now logs an expected, quiet note instead of
    an error when the least-privilege API token cannot list `pki-int/roles`
    (those roles are owned by the bootstrap PKI init).
- **Device certificate status** now reports correctly for issued certificates:
  the status reader reads the stored `expires_at` / `validTo` fields (it
  previously looked only for keys that were never written, so a valid cert
  showed as `unknown`).
- **`ADMIN_BYPASS_RATE_LIMIT` is now actually enforced.** It was documented but
  not implemented; the configured bootstrap admin (`ADMIN_EMAIL`) now bypasses
  both per-IP login throttling and the account-lockout gate, while every other
  account is still rate-limited.

## [1.1.5] - 2026-06-21

### Fixed

- **Clean device-details console.** Viewing a device no longer floods the browser
  console:
  - Verbose `console.log` debug traces (security-tab/algorithm/CSR-detection) are
    stripped from the production bundle; `console.error`/`console.warn` are kept.
  - The Enterprise-only `platform-admin/organizations/<org>/configuration`
    endpoint now has a Community-tier compatibility stub, so it returns sensible
    defaults instead of `404`.
  - The native telemetry WebSocket at `/ws` is now reverse-proxied to the API
    (it was reaching the SPA and failing to upgrade).
  - The **Console** tab's live device-log streaming requires a `/ws/device-logs`
    backend that the Community Edition does not ship; it now shows a clear notice
    instead of opening a WebSocket that always failed. An Enterprise build can
    re-enable it with `VITE_DEVICE_LOG_STREAMING=true`.

### Changed

- Published images now carry an `org.opencontainers.image.description` label so
  the GHCR package pages show what each image is.

## [1.1.4] - 2026-06-21

### Added

- **Open-source governance.** Added [`PRINCIPLES.md`](PRINCIPLES.md) (what is
  free, what is stewarded and why, where revenue goes),
  [`TRADEMARK.md`](TRADEMARK.md) (friendly brand guidelines), and
  [`ADOPTERS.md`](ADOPTERS.md) — all bilingual (EN/TH) — plus a trademark note in
  `NOTICE`.
- **Pre-built container images.** The three TESAIoT-authored images (`api`,
  `admin-ui`, `mqtt-bridge`) are published to `ghcr.io/tesaiot/…` as public,
  multi-arch (linux/amd64 + linux/arm64) images on every release, via a new
  `release-images` GitHub Actions workflow. `make install PREBUILT=1` (or
  `make pull`) pulls them instead of building from source and falls back to a
  source build if they are unavailable; `make install` still builds from source.
  `docker-compose.yml` image references are registry-qualified through
  `TESAIOT_REGISTRY` (default `ghcr.io/tesaiot`), with `BUILD_TAG` still
  selecting the tag.
- **Supply-chain attestations.** Published images are keyless-signed with cosign
  and carry an SBOM and SLSA build provenance; [docs/en/verification.md](docs/en/verification.md)
  §7 shows how to `cosign verify` them.
- **DCO enforced in CI.** A new *DCO sign-off* check requires every pull-request
  commit to carry a `Signed-off-by` trailer; the full DCO text is in the
  [`DCO`](DCO) file.

## [1.1.3] - 2026-06-21

### Fixed

- **mTLS device certificates can be issued again.** Direct Vault PKI issuance
  was hard-coded to the `device-cert` role, whose `key_type=any` Vault permits
  only for `/sign/` (a device-supplied CSR), never `/issue/` (a Vault-generated
  key) — so generating a certificate for an mTLS device failed with *"role key
  type 'any' not allowed for issuing certificates"*. Issuance now uses the
  dedicated EC P-256 `iot-device-ecc` role, and that role allows the device's
  URN identity SAN (`urn:tesa:iot:device:<id>`). A device created with
  `auth_mode: mtls` now receives a working client certificate, connects to the
  EMQX mutual-TLS listener (`:8883`), and its telemetry is stored and readable.
- **Organization API keys now authenticate requests.** Keys minted by the API
  Keys screen were stored and listed but never checked on the request path, so
  they could not actually be used. They are now validated (against the
  `org_api_keys` store) and bind the request to the key's organization as a
  read-only principal. The device telemetry read endpoints
  (`GET /api/v1/devices/<id>/telemetry` and `/telemetry/last`) accept either a
  browser JWT or an `X-API-Key` / `?api_key=` organization key, so telemetry can
  be read straight through the APISIX gateway with a key.
- **Device certificate status endpoint no longer 500s** once a certificate
  exists: it referenced an audit action that was missing from the enum, so every
  status read after issuance raised. The audit action was added.

## [1.1.2] - 2026-06-21

### Fixed

- **Telemetry now persists to TimescaleDB.** The auto-schema writer declared
  `telemetry_generic.device_id` as `UUID` and cast the value with `::uuid`, but
  device ids are arbitrary strings (e.g. `test-sensor-001`), so every
  time-series write failed and rolled back (ingest still returned 200 because
  MongoDB is the primary store). The column is now `TEXT` and the value is
  inserted as-is; the auxiliary `device_telemetry_metadata` table is created on
  demand so its absence can no longer roll back the telemetry write. Telemetry
  is again readable from the time-series tier (dashboard / telemetry API).

## [1.1.1] - 2026-06-21

### Fixed

- A hard refresh of, or a deep link to, the **API Keys** page (and any client
  route that merely starts with `api`) no longer returns a backend 404 — the
  edge `/api/` reverse proxy is now scoped to the API namespace so such routes
  fall through to the single-page app.
- The **Cmd+K global search** palette no longer lists Enterprise-only pages
  that are not part of the Community Edition (Organizations, Platform Admin,
  Analytics, System Health, Activity Logs, 3D Model Store, ACME, etc.).

### Changed

- README now includes a "Screens" tour with a screenshot and highlights for
  each admin-UI page.

## [1.1.0] - 2026-06-21

### Added

- **Organization API keys.** A new **API Keys** screen in the admin UI issues,
  rotates, and revokes organization-scoped API keys for the REST API / gateway,
  backed by new `GET/POST/DELETE /api/v1/organizations/<org>/api-keys` (+`/rotate`,
  `/metrics`) endpoints. Keys are stored only as a SHA-256 hash plus a short
  prefix and shown in full exactly once; they are validated at the API tier
  (APISIX standalone YAML mode has no per-consumer gateway keys).
- **`make smoke`** — an end-to-end smoke test (`scripts/smoke-test.py`, stdlib
  only) that verifies all 11 containers and the login → device → telemetry →
  MQTT → gateway flows. New [docs/en/verification.md](docs/en/verification.md).

### Fixed

- **First-boot admin is now seeded** from `ADMIN_EMAIL`/`ADMIN_USERNAME`/
  `ADMIN_PASSWORD` (mapped through to the organization admin), and login no
  longer rejects single-label hosts such as the default `admin@localhost`.
- **Admin UI builds on Apple Silicon / musl** (npm/`lightningcss` native-module
  resolution); the header now shows the correct **Community** edition badge and
  version.
- **Vault PKI bootstrap** initialises reliably: storage-path permissions, JSON
  parsing of `vault operator init`, stdin forwarding for intermediate-CA signing,
  the agent's server-certificate issuance policy, and persisting the AppRole
  credentials the API needs to start.
- **APISIX** starts and serves correctly (writable runtime config; valid
  `radixtree_sni` SSL router); the health probe no longer depends on `ps`.
- **MongoDB replica set** advertises the in-cluster host so the API can reach
  the primary; database initialization no longer aborts on a non-fatal index
  conflict.
- **TimescaleDB** connection limit raised so the API does not exhaust it on
  start.
- Removed commercial-only surfaces from the Community build (Extensions menu,
  Upgrade call-to-action, DigitalOcean/Prometheus-bound dashboard panels) and
  added compatibility stubs so the UI no longer logs 404s for features the
  edition does not ship.

## [1.0.0] - 2026-06-12

Initial public release of **TESAIoT Community Edition** — a free, self-hostable,
single-organization IoT platform, secure by design and released under
Apache-2.0. Extracted and relicensed from the TESAIoT Secure IoT Platform, and
ready to run in minutes with Docker Compose.

### Features

1. **User Management** — local user accounts, roles, and authentication for a
   single organization.
2. **Device / Identity Management** — register, list, and manage IoT device
   identities and their lifecycle.
3. **serverTLS and mTLS authentication modes** — both server-side TLS and
   mutual-TLS device authentication.
4. **Certificate life-cycle management** — issue, renew, and revoke
   device/server certificates via HashiCorp Vault PKI.
5. **APISIX API gateway** — unified edge gateway routing and securing platform
   APIs.
6. **EMQX MQTT broker** — MQTT ingestion broker for device telemetry and control.
7. **MongoDB & TimescaleDB** — MongoDB for document/metadata storage and
   TimescaleDB for time-series telemetry.
8. **IoT telemetry dashboard** — telemetry visualization embedded in the device
   details view.

### Security by design

- **Device identity is gateway-verified.** Device endpoints require either
  nginx-terminated mTLS (proven by a non-guessable `X-MTLS-Gateway` marker the
  API checks in constant time) or a device API key; the claimed device id is
  bound to the authenticated identity. No `X-*` header is trusted on its own.
- **PKI cannot be used to spoof identities** — Vault issues certificates with
  the common name forced server-side to the device id; private keys live only in
  Vault and are delivered once, encrypted.
- **Fail-closed everywhere it matters** — boot refuses to start on missing/
  placeholder secrets; the EMQX auth/ACL/events webhooks require a constant-time
  bearer; CORS is an explicit env-driven allowlist (never `*` with credentials);
  the API runs under gunicorn (not the Flask dev server).
- **Least privilege** — the MQTT telemetry bridge runs as a dedicated `service`
  role (telemetry-ingest + device-update only), not an admin account; the Vault
  app token is scoped to the specific PKI roles it needs.
- **Abuse resistance** — Redis-backed login rate limiting with account lockout, a
  `Retry-After` header on every 429, trusted-proxy `X-Forwarded-For` handling,
  and an SSRF guard on admin-configured webhook URLs.
- **Hardened transport & secrets** — TLS 1.2/1.3 with an explicit AEAD-only
  cipher list; secret-bearing config files are rendered from versioned `*.tpl`
  templates and git-ignored; current, audited dependencies.
- **Operations** — one-command `make install`; HashiCorp Vault can self-unseal
  on restart (opt-out) with `make unseal` for manual recovery; backups capture
  the Vault and EMQX data volumes; CI lints, type-checks, builds and runs
  dependency/secret scans on every change.

### Notes

- Multi-tenancy is collapsed to a single default organization.
- Excluded from this distribution: AI inference, Flowise, OTA / firmware update,
  WebSocket B2B features, third-party services (BENTO IDE, Developer Hub,
  summit sites), analytics module, and the Grafana/Prometheus monitoring stack.

[1.0.0]: https://github.com/tesaiot/tesaiot-community-edition/releases/tag/v1.0.0
