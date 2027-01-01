<!--
SPDX-License-Identifier: Apache-2.0
Copyright TESAIoT Platform contributors
-->

# TESAIoT Community Edition

**A self-hosted, single-organization, Apache-2.0 licensed secure IoT platform.**

TESAIoT Community Edition is an extracted, hardened subset of the full
[TESAIoT Secure IoT Platform](#about-this-distribution). It gives a single
organization everything needed to onboard devices, authenticate them with
real X.509 certificates from a private PKI, ingest telemetry over MQTT and
HTTPS, and watch it live — all running on one Docker host.

<!-- Badge placeholders — wire these up when the repo goes public -->
![License](https://img.shields.io/badge/license-Apache--2.0-blue)
![Version](https://img.shields.io/github/v/release/tesaiot/tesaiot-community-edition?label=version&color=informational)
<!-- ![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/<org>/<repo>/badge) -->
<!-- ![OpenSSF Best Practices](https://www.bestpractices.dev/projects/<id>/badge) -->
<!-- ![CI](https://github.com/<org>/<repo>/actions/workflows/ci.yml/badge.svg) -->

## What you can do

Each task below is done in the admin UI or with one command. The screenshots are from a v1.4.0 install with example devices and data; account names are replaced.

### Add devices

Register a device, choose how it authenticates (server TLS with a password, or mutual TLS with its own certificate), and see the whole fleet in one list. Guide: [device management](docs/en/device-management.md#2-registering-a-device).

![Add a device](docs/images/screenshots/screen-add-device.png)

![Device list](docs/images/screenshots/screen-devices.png)

### Import many devices from a CSV file

Upload a CSV, check the preview, then import. Rows that are not created are listed with the reason. Guide: [importing from a CSV file](docs/en/device-management.md#importing-many-devices-from-a-csv-file).

![CSV import](docs/images/screenshots/screen-csv-import.png)

### See live data

Open a device to see its latest values and charts, fed over MQTT or HTTPS. Guide: [telemetry dashboard](docs/en/telemetry-dashboard.md).

![Live telemetry](docs/images/screenshots/screen-telemetry.png)

**Online and Offline.** A device is Online while it holds a connection to the broker; an HTTPS device is Online while it has sent data in the last five minutes. If a device leaves while the API is stopped, its status is corrected when it next connects. To have it corrected as soon as the API starts, create an API key with the role **Viewer** in the EMQX dashboard (System → API Keys), set `EMQX_API_KEY` and `EMQX_API_SECRET` in `.env`, and run `docker compose up -d api`.

### Send commands, and see who sent them

The device must subscribe to `device/<id>/commands/config`. The sample code on the Credentials tab in v1.4.0 names a different topic, so use this one. Send a small JSON command from the **Command** tab. The last five are listed with the time and the sender, and every command is kept in the audit log. Guide: [sending a command](docs/en/device-management.md#7-sending-a-command-to-a-device).

![Send a command](docs/images/screenshots/screen-command.png)

### Connect a TESAIoT Dev Kit

Needs Dev Kit MicroPython firmware **2.8.9 or newer** ([releases](https://github.com/tesaiot/tesaiot-pse84-devkit-sdk/releases)).

1. The server certificate must name the address the board calls. On an installed server, set it once: `make set-domain DOMAIN=<name or IP>`, then `make init-pki`.
2. Add a device, set its password with **Reset Password**, and take `ca-root.pem` from its Server-TLS bundle.
3. Join the board to Wi-Fi and run:

```python
import json, time, mqtt        # join Wi-Fi first

CA = """-----BEGIN CERTIFICATE-----
paste ca-root.pem here
-----END CERTIFICATE-----
"""
DEVICE_ID = "devkit-1"
PASSWORD = "the device password"
HOST = "the name or IP you set above"

if not mqtt.connect(HOST, 8884, client_id=DEVICE_ID, username=DEVICE_ID,
                    password=PASSWORD, tls=True, ca=CA, timeout_ms=8000):
    raise SystemExit("not connected: read the [MQTT] lines above")

mqtt.subscribe("device/%s/commands/config" % DEVICE_ID, 1)
mqtt.publish("device/%s/telemetry" % DEVICE_ID, json.dumps({"temperature": 25.4}), qos=1)

while mqtt.is_connected():
    message = mqtt.get_message()
    if message:
        print("command:", message[1])
    time.sleep_ms(100)
```

`timeout_ms` covers the whole connect call; use 5000 or more. The board checks who issued the server certificate and the server's name or IP, but **not yet the expiry date**.

### Manage certificates

Every install has its own two-tier private CA in Vault. Issue, renew and revoke a certificate per device, and download the CA bundle a board needs. Guides: [certificate life cycle](docs/en/certificate-lifecycle.md), [TLS and mTLS](docs/en/security-tls-mtls.md).

![Certificates overview](docs/images/screenshots/screen-certificates.png)

![A device certificate](docs/images/screenshots/screen-device-certificate.png)

![CA bundle download](docs/images/screenshots/screen-ca-download.png)

### Connect other systems

Create an API key with only the scopes you need and read data from your own program. API keys cannot send commands. Guide: [API gateway](docs/en/api-gateway-apisix.md).

![API keys](docs/images/screenshots/screen-api-keys.png)

### Back up and restore

One command writes one archive; another restores it, on the same machine or a new one. This is done on the host, so there is no screen for it. Guide: [backup and restore](docs/en/backup-restore.md).

```console
$ make backup
...
[ok] Backup written: backups/tesaiot-community-edition-20261219-163258.tar.gz
[!] This archive contains SECRETS (.env, keys, the whole Vault CA). Store it securely.
```

---

## What's new in v1.5.8

To upgrade, run `make upgrade` ([upgrade guide](docs/en/upgrade.md)).

- A device that stores readings while offline can ask for a receipt over MQTT, so each reading is stored once
  ([how](docs/en/device-management.md)).

Full details are in [`CHANGELOG.md`](CHANGELOG.md#158---2026-12-29).

## What's new in v1.5.7

A hardening release. To upgrade, run `make upgrade` ([upgrade guide](docs/en/upgrade.md)).

- Readings sent for an id that is not a registered device are not stored.

Full details are in [`CHANGELOG.md`](CHANGELOG.md#157---2026-12-23).

## What's new in v1.5.6

A hardening release. To upgrade, run `make upgrade` ([upgrade guide](docs/en/upgrade.md)).

- Readings and other requests made on a device's behalf follow the status of that device.

Full details are in [`CHANGELOG.md`](CHANGELOG.md#156---2026-12-23).

## What's new in v1.5.5

Online and Offline now follow each device's connection, and device sign-in is hardened. To upgrade, run `make upgrade` ([upgrade guide](docs/en/upgrade.md)).

- A device that disconnects shows Offline; one that sends over HTTPS stays Online for five minutes after it was last heard.
- A device that sends over HTTPS should be Active.

Full details are in [`CHANGELOG.md`](CHANGELOG.md#155---2026-12-23).

## What's new in v1.5.4

A hardening release. To upgrade, run `make upgrade` ([upgrade guide](docs/en/upgrade.md)).

- A device bundle carries a password or API key only when the certificate policy allows it (Certificate Management, Settings; off by default).
- The "Include" switches shown after Add Device follow that policy.

Full details are in [`CHANGELOG.md`](CHANGELOG.md#154---2026-12-23).

## What's new in v1.5.3

A security fix and hardening release; upgrading is recommended for every installation. Run `make upgrade` (on 1.5.2 or earlier `make update` does not list your devices). Read "From 1.5.2 or earlier" in the [upgrade guide](docs/en/upgrade.md) before you start.

- Sign-in limits count wrong passwords only, so many people behind one address can sign in.
- Adding a device in the console works on a new install.
- The HTTPS + mTLS bundle and "Download All" give usable certificate and key files.

Full details are in [`CHANGELOG.md`](CHANGELOG.md#153---2026-12-23).

## What's new in v1.5.2

The MQTT bridge no longer has to sign in to the API at every start. It signs in once and keeps that sign-in in a small volume of its own (`mqtt-bridge-state`), so restarting it several times in a row no longer gets it locked out of signing in. There is nothing to set and no data to migrate. To upgrade from 1.5.1, run `make update` and then `make upgrade` ([upgrade guide](docs/en/upgrade.md)).

![Still from the video: BENTO Scene sending readings into TESAIoT CE](docs/images/video/whatsnew-152-scene-sends-readings.png)

Video (Thai, with captions): [Install TESAIoT Platform CE and let BENTO Scene send data into it](https://www.youtube.com/watch?v=Y2iPEaKX87E). The still shows BENTO Scene sending readings to your CE, the path the bridge carries into the platform.

Full details are in [`CHANGELOG.md`](CHANGELOG.md#152---2026-12-22).

## What's new in v1.5.1

Newer patch releases of the broker and two databases, a fixed broker name, and retained messages kept on disc. Read "From 1.5.0 or earlier" in the [upgrade guide](docs/en/upgrade.md) before you start.

- **The broker no longer starts empty when its container gets a new address.** EMQX used to name itself after the address and keep its data under that name. The name is now fixed, and `make upgrade` copies the data of an existing install once.
- **A retained message no longer becomes a new reading each time the bridge starts.** Retained messages are also kept on disc, so they survive a broker restart.
- EMQX 5.10.6, Redis 7.4.12 and MongoDB 8.0.40.

![Still from the video: readings arriving in the admin UI](docs/images/video/whatsnew-151-readings-arrive.png)

Video (Thai, with captions): [Install TESAIoT Platform CE and let BENTO Scene send data into it](https://www.youtube.com/watch?v=Y2iPEaKX87E). The still shows the raw readings of a device in the admin UI, as they arrive through the bridge.

Full details are in [`CHANGELOG.md`](CHANGELOG.md#151---2026-12-22).

## What's new in v1.5.0

There are no data migrations. Read "From 1.4.4 or earlier" in the [upgrade guide](docs/en/upgrade.md) before you start: every MQTT device disconnects during the update.

- **Hybrid key exchange (X25519MLKEM768)** is accepted on 443, 9444, 8884 and 8084. Clients without it connect as before. 8883 and 9443 are unchanged, and certificates are still RSA or ECDSA. `scripts/pqc-check.sh` shows what an installation accepts.
- **Ports 8884 and 8084 are served by a new container, `tesa-mqtt-edge`,** in front of EMQX. Ports and certificate stay the same.
- **`make update` and `make upgrade`.** The first shows whether there is a newer release and what changed; the second backs up, upgrades to it, and goes back if it ends unhealthy.

The hybrid exchange combines X25519 with ML-KEM-768 (FIPS 203). It applies to the key exchange only: certificates and signatures are still RSA or ECDSA, and the other two ports use the classical exchange. A client that offers only the hybrid key share needs one extra round (a HelloRetryRequest) with a server that does not support it. A client that offers both kinds of key share, such as OpenSSL 3.5 with its default settings, connects in one round (measured with OpenSSL 3.5.10).

![Still from the video: the ports that accept the hybrid key exchange and the ports that do not](docs/images/video/whatsnew-150-hybrid-ports.png)

Video (Thai, with captions): [PQC in TESAIoT CE 1.5.0: hybrid key exchange X25519MLKEM768](https://www.youtube.com/watch?v=qSOQDefq2Ig). `scripts/pqc-check.sh` shows what your own installation accepts.

Full details are in [`CHANGELOG.md`](CHANGELOG.md#150---2026-12-20).

## Use it with a TESAIoT Dev Kit and BENTO Scene

A TESAIoT Dev Kit (MicroPython 2.8.9 or later) sends readings to your CE over MQTT with TLS on port 8884. The program needs four values: the broker address, the device id, the device password, and the Root CA of your own CE. BENTO Scene pairs with the same CE.

Dev Kit firmware 2.9.3 or later uses the hybrid key exchange (X25519MLKEM768) with CE 1.5.x: in our measurement the server chose the hybrid group, and the board's client share was 1,216 bytes, in 10 of 10 connections. The board offers only the hybrid key share, so with a TLS 1.3 server that does not support it, the connection needs one extra round (a HelloRetryRequest). The board signs in with the username and password from pairing, sent inside TLS 1.3. Client certificates were not measured. The Dev Kit videos below were recorded with earlier firmware and show the classical key exchange.

![Still from the video: the four values to change in a Dev Kit program that connects to your CE on port 8884](docs/images/video/devkit-mqtt-tls-8884.png)

Videos (Thai, with captions):

- [Connect a TESAIoT Dev Kit over TLS: BENTO Scene and TESAIoT CE](https://www.youtube.com/watch?v=3_Kh-zNF5TY)
- [Install TESAIoT Platform CE and let BENTO Scene send data into it](https://www.youtube.com/watch?v=Y2iPEaKX87E)
- [Use the values from TESAIoT CE in other apps: web page, React, Node-RED, n8n](https://www.youtube.com/watch?v=VpVw6W21ek0)
- [reTerminal with BENTO Scene and TESAIoT CE using the hybrid key exchange](https://www.youtube.com/watch?v=nzazf0qYKm0)
- [mosquitto, Node-RED and Python: hybrid key exchange with BENTO Scene and TESAIoT CE](https://www.youtube.com/watch?v=qTQxOL26Rdw) (in English)

## What's new in v1.4.4

Fixes lost readings. There are no data migrations. Read "From 1.4.3" in the [upgrade guide](docs/en/upgrade.md) before you start: run `make secrets` before `make up`.

- **Readings are no longer dropped** when they arrive faster than the MQTT bridge could forward them one at a time, or while the API is unavailable or the bridge restarts. The bridge stores them in batches and acknowledges a message only after it is stored.
- **This holds for QoS 1.** The limits are in [the MQTT guide](docs/en/mqtt-emqx.md#4-the-internal-mqtt-bridge).

Full details are in [`CHANGELOG.md`](CHANGELOG.md#144---2026-12-20).

## What's new in v1.4.3

Fixes that keep readings from being lost. There are no data migrations and no extra upgrade steps.

- **Readings that arrive together right after the API starts** are all stored in TimescaleDB.
- **The MQTT bridge reconnects within about 2 seconds** of the broker coming back (before, up to 30 seconds), so fewer readings are missed after a restart.
- **Adding a device with an ID that is already in use** answers `409`, not `500`.
- **nginx is updated to 1.30.9.** `make pull` fetches it.

Full details are in [`CHANGELOG.md`](CHANGELOG.md#143---2026-12-20).

## What's new in v1.4.2

Fixes. There are no data migrations. Read "From 1.4.1" in the [upgrade guide](docs/en/upgrade.md) before you start.

- **Older keys:** the **API Keys** page lists keys stored by earlier releases to administrators, who can revoke them.
- **`/api/v1/api-keys` is removed.** It never worked. Use organization API keys.
- **Last Seen and the other connect and send times are stored as UTC**, so they no longer run ahead by the server's time-zone offset.
- **After upgrading from 1.4.0 the images carry the version you checked out:** `make secrets` turns off the `BUILD_TAG=latest` left in `.env`.

Full details are in [`CHANGELOG.md`](CHANGELOG.md#142---2026-12-20).

## What's new in v1.4.1

**Please update.** Permission checks are stricter across the API. There are no data migrations. To upgrade from v1.4.0, check out `v1.4.1`, run `make backup`, `make secrets`, `make build` (or `make pull`), `make up` and the init steps, and read "From 1.4.0" in the [upgrade guide](docs/en/upgrade.md) first.

- **Access is checked by organization and by role** on more routes; view-only roles can no longer change records.
- **Certificate settings** apply once an administrator chooses *Save and enforce*.
- **Passwords of invited and installation accounts** can be reset and changed, and *Forgot password* works.
- **The dashboard and certificate pages show measured figures only**, and "-" where there is nothing to show.

Full details are in [`CHANGELOG.md`](CHANGELOG.md#141---2026-12-20).

## What's new in v1.4.0

There are no data migrations. To upgrade from v1.3.9, check out `v1.4.0`, **then** run `make backup` (the backup in v1.3.9 does not work), `make secrets`, `make build` (or `make pull` for the pre-built images), `make up` and the init steps ([upgrade guide](docs/en/upgrade.md)).

- **Send a command to a device** from the new **Command** tab in Device Details, or `POST /api/v1/devices/<id>/commands/config`. The last commands are listed with who sent them.
- **Backup and restore work again**, and a run that fails says so. The steps for a new machine changed ([backup and restore](docs/en/backup-restore.md)).
- **`ca-root.pem` in the Server-TLS bundles:** the Root CA alone, for a board that takes one certificate.
- **CSV import works again**, and says which rows were not created and why.
- **The admin UI's pop-up messages appear again.**
- **Telemetry sent without a timestamp is stored as UTC.**
- **A host reboot no longer stops telemetry** for about fifteen minutes.
- **`make set-domain` with an IP address** writes certificates that clients accept.
- **Reading logs is stricter**, by organization and by role.

Full details are in [`CHANGELOG.md`](CHANGELOG.md#140---2026-12-19) and on the [v1.4.0 release page](https://github.com/tesaiot/tesaiot-community-edition/releases/tag/v1.4.0). The previous release notes are on the [v1.3.9 release page](https://github.com/tesaiot/tesaiot-community-edition/releases/tag/v1.3.9).

## What is supported

Only what was actually run is marked as tested. Tested here means run against v1.4.0 unless a row says otherwise.

| Boards and clients | Status |
|---|---|
| TESAIoT Dev Kit with MicroPython | Connects over TLS on port 8884 with username and password. Needs firmware **2.8.9 or newer** ([how](#connect-a-tesaiot-dev-kit)). Telemetry and commands were tested with a pre-release build of 2.8.9. From firmware **2.9.3** it uses the hybrid key exchange X25519MLKEM768 (group 0x11ec); against CE 1.5.x, 10 of 10 connections connected and were acknowledged. Certificate expiry is not checked yet. |
| TESAIoT Eva Kit with MicroPython | Needs firmware **1.14.3 or newer**. It uses the hybrid key exchange X25519MLKEM768 (group 0x11ec). Tested against CE 1.5.0: 10 of 10 connections connected and were acknowledged, with no HelloRetryRequest. |
| ESP32 ([example](examples/embedded-devices/esp32-servertls)) | Topic and payload were checked with a simulator on a computer in an earlier release. Not run on an ESP32 board. |
| Raspberry Pi ([Python example](examples/embedded-devices/rpi-servertls)) | The example was verified in an earlier release. Not tested on a Raspberry Pi with v1.4.0. |

| Connection | Port | Status |
|---|---|---|
| Admin UI and REST API, HTTPS | 443 | Tested |
| MQTT over TLS (username and password) | 8884 | Tested |
| MQTT with mutual TLS (client certificate, plus device id and API key) | 8883 | Tested |
| MQTT over secure WebSocket | 8084 | Tested |
| Hybrid key exchange X25519MLKEM768 ([details](docs/en/security-tls-mtls.md#7-hybrid-key-exchange-x25519mlkem768)) | 443, 9444, 8884, 8084 | Tested with OpenSSL 3.5 clients on 1.5.0 |
| HTTPS telemetry with a client certificate | 9444 | Tested |
| WebSocket without TLS, and plain MQTT (local use) | 8083, 1883 | Not tested with v1.4.0 |

| Certificates | |
|---|---|
| Private CA | Two tiers (root and intermediate) in HashiCorp Vault, created by each install |
| Device certificate | ECC P-256 tested |
| For boards that take one CA certificate | `ca-root.pem` in the Server-TLS bundles |

| Installing | Status |
|---|---|
| Linux, x86-64 (Debian 12), pre-built images (`make install PREBUILT=1`) | Tested |
| Linux, x86-64, build from source (`make install`) | Tested |
| Upgrade from v1.3.9 | Tested |
| macOS or Windows with Docker Desktop, and ARM64 | Not tested with v1.4.0 (images are built for amd64 and arm64) |

## How it got here

17 releases between 12 June and 19 December 2026. Every entry links to its [GitHub release](https://github.com/tesaiot/tesaiot-community-edition/releases).

| Release | Date | What it brought |
|---|---|---|
| v1.0.0 | 12 Jun 2026 | First public release: users, devices, server TLS and mutual TLS, Vault PKI, EMQX, APISIX, telemetry dashboard |
| v1.1.0 to v1.1.8 | 21 Jun 2026 | Organization API keys, `make smoke`, telemetry stored in TimescaleDB, device certificates issuing again, pre-built multi-arch images, published open-source principles, dashboard fixes |
| v1.2.0 | 2 Jul 2026 | First-run setup wizard in the browser |
| v1.2.1 | 2 Jul 2026 | Security hardening |
| v1.3.0 | 9 Jul 2026 | A set of examples checked against a live install |
| v1.3.7 | 6 Sep 2026 | Certificate identity and session handling, examples that run |
| v1.3.8 | 19 Nov 2026 | API key and fleet-read fixes, nginx CVE, dependency advisories cleared |
| v1.3.9 | 17 Dec 2026 | Server certificate chain, installs by a non-root Linux user, OTP email |
| v1.4.0 | 19 Dec 2026 | Commands to a device, backup and restore that work, CSV import works again |
| v1.4.1 | 20 Dec 2026 | Stricter permission checks, password reset fixes |
| v1.4.2 | 20 Dec 2026 | Old API keys can be seen and revoked, device times stored in UTC |
| v1.4.3 | 20 Dec 2026 | Fewer readings lost after a restart |
| v1.4.4 | 20 Dec 2026 | Readings are kept until they are stored |
| v1.5.0 | 20 Dec 2026 | Hybrid key exchange on four ports, `make upgrade` |
| v1.5.1 | 22 Dec 2026 | EMQX 5.10.6, Redis 7.4.12, MongoDB 8.0.40; fixed EMQX node name; retained messages on disc |
| v1.5.2 | 22 Dec 2026 | The MQTT bridge keeps its sign-in between restarts |
| v1.5.3 | 23 Dec 2026 | Security fix and hardening; read the upgrade guide first |
| v1.5.4 | 23 Dec 2026 | Hardening: device bundles follow the certificate policy |
| v1.5.5 | 23 Dec 2026 | Online and Offline follow each device's connection; hardening of device sign-in |
| v1.5.6 | 23 Dec 2026 | Hardening of device data uploads |
| v1.5.7 | 23 Dec 2026 | Readings are stored for registered devices only |
| v1.5.8 | 29 Dec 2026 | Receipts for readings a device keeps while offline |

---

## Security hardening

These protections are on by default. The links point to where each one is implemented or documented.

| Area | In place |
|---|---|
| **Secrets** | Every install generates its own random secrets, and the API refuses to start in production while any secret is still a `CHANGEME` placeholder ([`scripts/generate-secrets.sh`](scripts/generate-secrets.sh), [`config.py`](services/api/api/core/config.py)). |
| **Device identity** | A unique X.509 certificate per device from a two-tier Vault PKI. The certificate's common name is set by the server to the device id. Private keys stay in Vault. |
| **Transport** | TLS 1.2 and 1.3 only. The web and API ports offer AEAD suites only; some MQTT ports also keep older suites for devices that need them. The web, HTTPS and password MQTT ports accept the hybrid key exchange X25519MLKEM768. MQTT is offered only over TLS on the network. The mTLS listener requires a client certificate and checks revocation (CRL) during the handshake ([security-tls-mtls.md](docs/en/security-tls-mtls.md)). |
| **Authorization** | Each device can publish and subscribe only on its own topics. Organization API keys can read but cannot write. Unknown credentials fail closed. |
| **Accounts** | bcrypt password hashing, per-IP and per-account lockout, `Retry-After` on every `429`, and constant-time secret comparison. |
| **Attack surface** | The API and the databases are not published to the host, and management ports bind to `127.0.0.1`. Networks are segmented. Containers run with `no-new-privileges`, and the bridge also runs read-only with all capabilities dropped. |
| **Supply chain** | CI runs dependency scanning (pip-audit, npm audit, Trivy), secret scanning and image scanning, and fails on HIGH or CRITICAL findings. |
| **Disclosure** | A coordinated vulnerability disclosure policy in English and Thai ([`SECURITY.md`](SECURITY.md)). |

How this maps to ETSI EN 303 645 and the NCSA Consumer IoT guidelines, including what is **not** covered yet, is in [compliance-en-303-645-ncsa.md](docs/en/compliance-en-303-645-ncsa.md). Two of the open items are that images are not yet signed and there is no standalone threat-model document. Operators still own their deployment: read the hardening checklist in [`SECURITY.md`](SECURITY.md#hardening-reminders-for-operators) before going live.

### Hybrid key exchange (X25519MLKEM768)

Four ports accept a key exchange that combines X25519 with ML-KEM-768, the post-quantum standard FIPS 203. Clients that do not offer it connect as before. The other two ports, certificates and signatures are still classical. Details and a check command: [security-tls-mtls.md](docs/en/security-tls-mtls.md#7-hybrid-key-exchange-x25519mlkem768).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/diagrams/hybrid-key-exchange.en.dark.png">
  <img alt="Hybrid key exchange: ports 443, 9444, 8884 and 8084 accept X25519MLKEM768; 8883 and 9443 use the classical key exchange" src="docs/images/diagrams/hybrid-key-exchange.en.light.png">
</picture>

---

## What it does

The Community Edition ships **exactly eight capabilities** — no more, no less:

| # | Capability | What you get |
|---|------------|--------------|
| 1 | **User Management** | Bootstrap admin, user CRUD, JWT auth, bcrypt password hashing, optional email/OTP. |
| 2 | **Device / Identity Management** | Register devices, bind them to certificates, manage their MQTT/telemetry identity. |
| 3 | **serverTLS & mTLS authentication** | Two device transport modes — server-only TLS (username/password over TLS) and mutual TLS (client certificate required). |
| 4 | **Certificate life-cycle via Vault PKI** | Issue, renew and revoke device & service certificates from a two-tier HashiCorp Vault PKI (root → intermediate). |
| 5 | **APISIX API Gateway** | Edge gateway with API-key auth, route-level rate limiting (`limit-req`) and serverTLS/mTLS termination (standalone YAML mode, no etcd). |
| 6 | **EMQX MQTT Broker** | Production MQTT 5 broker with plain/serverTLS/mTLS listeners and webhook-delegated auth/ACL. |
| 7 | **MongoDB & TimescaleDB** | MongoDB for users/devices/certs registry; TimescaleDB for time-series telemetry. |
| 8 | **IoT Telemetry Dashboard** | The live telemetry view inside **Device Details** in the Admin UI. |

**Not included (by design):** multi-tenancy / multiple organizations, AI inference,
OTA / firmware update, B2B / WebSocket features, BENTO IDE, Developer Hub, summit
sites, analytics module, and the Grafana/Prometheus monitoring stack. See the
[full documentation](docs/en/) for details.

---

## More screens

### First-run Setup Wizard
Claim a fresh install from the browser — no default credentials, ever. Install
with `make install WIZARD=1` and the installer prints a one-time `SETUP_TOKEN`
(proof you own the host); the wizard then creates the administrator with an
enforced strong password and names your organization in four short steps. The
token becomes permanently inert the moment setup completes, and re-opening
setup requires host access (`make reset-setup`). Headless installs
(`make install`) skip the wizard entirely and seed the admin from `.env` as
before.

![Setup wizard — welcome](docs/images/screenshots/screen-setup-1-welcome.png)

![Setup wizard — administrator](docs/images/screenshots/screen-setup-2-admin.png)

![Setup wizard — ready](docs/images/screenshots/screen-setup-5-success.png)

### Sign in
Email + password authentication (bcrypt) for the single organization; the
admin is created by the setup wizard (or seeded from `ADMIN_EMAIL` /
`ADMIN_PASSWORD` on headless installs).

![Sign in](docs/images/screenshots/screen-login.png)

### Dashboard — Operational Overview
Real-time snapshot of telemetry throughput, platform reliability and security
posture: platform health score, active alerts, devices holding a valid certificate,
MQTT (TLS or WebSocket) and HTTPS ingest rates, and certificate counts.

![Dashboard](docs/images/screenshots/screen-dashboard.png)

### Users
Local user accounts, roles and JWT authentication for the single organization
(bcrypt password hashing, optional email/OTP).

![Users](docs/images/screenshots/screen-users.png)

### Compliance
A self-assessment against ETSI EN 303 645 and the NCSA consumer IoT guidelines:
what the Community Edition source implements, where to check it, and what it does
not provide. It is not a certification.

![Compliance](docs/images/screenshots/screen-compliance.png)

---

### Built with it — the examples

Everything in [`examples/`](examples/) is run against a live install before it is
published here, and each ships the data it produced. Two that show the platform
end to end:

**A third-party app reading telemetry over the REST API.** JWT sign-in, then
`/api/v1/telemetry/unified/{device}` charted with recharts — 614 points across six
series from a device publishing over MQTT and HTTPS at once.
[`examples/applications/react-telemetry-dashboard`](examples/applications/react-telemetry-dashboard)

![React telemetry dashboard](examples/images/screenshots/react-telemetry-dashboard.png)

**Live streaming over MQTT-over-WebSocket.** The browser subscribes to
`device/+/telemetry` with a device credential and plots each message as it lands —
no polling, no REST round trip.
[`examples/applications/live-streaming-dashboard`](examples/applications/live-streaming-dashboard)

![Live streaming dashboard](examples/images/screenshots/live-streaming-dashboard.png)

And on the device side, a secure element enrolling itself: on-chip key, CSR,
certificate signed by the install's own Vault PKI, then mutual-TLS publish —
[`examples/security/secure-element-mtls`](examples/security/secure-element-mtls).

![Secure element certificate](examples/images/screenshots/secure-element-mtls-certificate.png)

[**All examples and how to run them →**](examples/README.md)

---

## Architecture

![TESAIoT Community Edition](architect/tesaiot-architecture.visual-check.1440x900.light.png)


**12 containers:** `vault`, `vault-agent`, `mongodb`, `timescaledb`, `redis`,
`api`, `admin-ui`, `emqx`, `mqtt-edge`, `mqtt-bridge`, `nginx`, `apisix`.
APISIX runs in standalone YAML mode, so **etcd is not required**.

---

## Quickstart

> Requires a 64-bit host with Docker Engine + the Docker Compose v2 plugin,
> `openssl`, `python3`, and `curl` (on Linux, `acl` too when you do not install as
> root). Runs on Linux and on **Docker Desktop**
> (macOS — Intel and Apple Silicon — and Windows/WSL 2); all images are
> multi-arch. See [docs/en/installation.md](docs/en/installation.md) for full
> prerequisites and server sizing.

```bash
# 1. Clone
git clone https://github.com/tesaiot/tesaiot-community-edition.git
cd tesaiot-community-edition

# 2. One-command bootstrap (generates secrets, brings the stack up)

#    Fast path — pull the pre-built, multi-arch images (ghcr.io/tesaiot/…):
make install PREBUILT=1

#    …or build everything from source instead (contributors, customizing, or
#    air-gapped). This is also the automatic fallback when images are not
#    available:
#    make install

#    Optionally bind a public domain on first run (either path):
#    make install PREBUILT=1 DOMAIN=iot.example.com

#    Prefer creating the admin in the browser? Add WIZARD=1 and claim the
#    instance at https://<domain>/setup with the printed one-time SETUP_TOKEN:
#    make install PREBUILT=1 WIZARD=1

# 3. Watch it come up
make health
```

`make install` runs: preflight → generate secrets + first-run TLS →
**build from source** (or **`PREBUILT=1`** to pull the pre-built images) →
start infra → init Vault PKI → start vault-agent → init databases → start the
app tier → provision EMQX + APISIX → health check.

> Only three images are TESAIoT-authored (`api`, `admin-ui`, `mqtt-bridge`) and
> published to GHCR on each release; the rest are upstream images. Either path
> produces an identical stack — the Dockerfiles are public, so a pre-built image
> is just a build you didn't have to wait for.

When it finishes it prints the URLs and reminds you that the bootstrap admin
login is `ADMIN_EMAIL` / `ADMIN_PASSWORD` from your generated `.env`.

### Default endpoints

| Service | URL |
|---------|-----|
| Admin UI + Telemetry Dashboard | `https://localhost/` (nginx :443) |
| REST API | `https://localhost/api/v1/` (`:5566` is internal-only — deliberately not published on the host) |
| IoT mTLS telemetry ingest | `https://localhost:9444/` |
| APISIX gateway | `http://localhost:9080` (admin `:9180`, https `:9443`) |
| EMQX dashboard | `http://localhost:18083` (user `admin`) |
| EMQX MQTT | `:1883` plain · `:8883` mTLS · `:8884` serverTLS · `:8083/:8084` WS/WSS (8884 and 8084 through `mqtt-edge`) |
| Vault UI | `http://localhost:8200/ui` |

> The first-run certificates are **self-signed** — your browser will warn until
> you switch to Vault-PKI-issued or Let's Encrypt certs. See
> [docs/en/security-tls-mtls.md](docs/en/security-tls-mtls.md).

### Manual / step-by-step

Prefer to drive it yourself? Use the Makefile targets. **Order matters**:
Vault must be up and its PKI initialised *before* the rest of the stack —
vault-agent (and therefore the api's `depends_on`) waits on AppRole
credentials that only `make init-pki` creates:

```bash
make preflight                # check host prerequisites
make secrets                  # write .env + mongo keyfile + first-run TLS + rendered configs
make build                    # build images from source  (or: make pull — pre-built images)
docker compose up -d vault    # start Vault FIRST
make init-pki                 # initialise + unseal Vault, build the PKI hierarchy
make up                       # now start the rest of the stack
make init-db                  # MongoDB replica set + TimescaleDB hypertable
make init-emqx                # provision the internal bridge user
make init-apisix              # sync the admin key + verify routes
make health                   # status table
```

Run `make help` to see every target.

---

## Upgrading

```bash
make update     # is there a newer release? shows what changed, changes nothing
make upgrade    # back up, upgrade and check; goes back if it ends unhealthy
```

On 1.4.4 or earlier, which do not have these commands yet, use the first-time
line in the [upgrade guide](docs/en/upgrade.md) once; after that, `make upgrade`.

## Documentation

Full English docs live in [`docs/en/`](docs/en/):

| Guide | Covers |
|-------|--------|
| [installation.md](docs/en/installation.md) | Prerequisites, sizing, install Docker, configure, first login, verify. |
| [verification.md](docs/en/verification.md) | First login, health check, `make smoke` end-to-end test, per-service checks. |
| [configuration.md](docs/en/configuration.md) | Every `.env` variable, config files, domain wiring. |
| [architecture.md](docs/en/architecture.md) | Components, networks, data flow, ports. |
| [security-tls-mtls.md](docs/en/security-tls-mtls.md) | serverTLS vs mTLS, the device cert flow. |
| [certificate-lifecycle.md](docs/en/certificate-lifecycle.md) | Vault PKI issue / renew / revoke. |
| [user-management.md](docs/en/user-management.md) | Users, roles, auth, OTP. |
| [device-management.md](docs/en/device-management.md) | Register & manage devices and identities. |
| [api-gateway-apisix.md](docs/en/api-gateway-apisix.md) | APISIX routes, consumers, rate limits. |
| [mqtt-emqx.md](docs/en/mqtt-emqx.md) | EMQX listeners, auth webhook, ACL, bridge. |
| [telemetry-dashboard.md](docs/en/telemetry-dashboard.md) | The dashboard inside Device Details. |
| [backup-restore.md](docs/en/backup-restore.md) | Back up & restore data + secrets. |
| [troubleshooting.md](docs/en/troubleshooting.md) | Common problems and fixes. |
| [upgrade.md](docs/en/upgrade.md) | Upgrading between versions safely. |

---

## Support & contributing

- **Questions:** see [SUPPORT.md](SUPPORT.md) (if present) or open a Discussion.
- **Bugs / features:** open an issue using the templates in `.github/ISSUE_TEMPLATE/`.
- **Security:** **do not** open a public issue — follow [SECURITY.md](SECURITY.md).
- **Contributing:** read [CONTRIBUTING.md](CONTRIBUTING.md) and the
  [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
- **Our open-source stance:** read [PRINCIPLES.md](PRINCIPLES.md) — what is free,
  what we protect and why, and where any revenue goes. Using TESAIoT? You are
  welcome to add your organization to [ADOPTERS.md](ADOPTERS.md).

---

## About this distribution

TESAIoT Community Edition is an Apache-2.0 relicensing of an extracted,
single-organization subset of the TESAIoT Secure IoT Platform, released by the
platform's owner. See [`LICENSE`](LICENSE) for the full Apache License 2.0 text
and [`NOTICE`](NOTICE) for attribution and origin. Changes are tracked in
[`CHANGELOG.md`](CHANGELOG.md) following [Keep a Changelog](https://keepachangelog.com)
and [Semantic Versioning](https://semver.org).

The code is Apache-2.0; the **TESAIoT name and marks** are stewarded by TESA for
everyone who relies on them — see [`PRINCIPLES.md`](PRINCIPLES.md) for our stance
and [`TRADEMARK.md`](TRADEMARK.md) for simple, friendly brand guidelines (the
answer to "may we use the name?" is almost always yes).
