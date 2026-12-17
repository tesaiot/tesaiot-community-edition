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

## What's new in v1.3.9

A fix release; there are no data migrations. To upgrade from v1.3.8, check out `v1.3.9`, run `make secrets`, then `make build` (or `make pull` for the pre-built images) and `make up` ([upgrade guide](docs/en/upgrade.md)).

- **Clients that build trust from the presented chain now connect.** nginx (443, 9444) and APISIX (9443) send the bootstrap CA after the server certificate. `make secrets` adds the CA to an existing install's `server-cert.pem`.
- **Non-root Linux installs work end to end.** APISIX gets access to its config files through `chown` or a POSIX ACL, and preflight stops with the install command when `setfacl` is missing. Install the `acl` package first (`sudo apt-get install -y acl` on Debian and Ubuntu).
- **OTP and password-reset emails are sent.**
- **The bootstrap admin can manage organization users** from the Actions menu on `/users`.
- **Let's Encrypt (TLS Option B) works:** the certbot webroot is mounted into nginx.
- **`init-vault-pki.sh` prints the right command** (`docker compose up -d --force-recreate …`) so services pick up the new AppRole.
- **No open dependency advisories** in npm audit or pip-audit.

Full details are in [`CHANGELOG.md`](CHANGELOG.md#139---2026-12-17) and on the [v1.3.9 release page](https://github.com/tesaiot/tesaiot-community-edition/releases/tag/v1.3.9). The previous release notes are on the [v1.3.8 release page](https://github.com/tesaiot/tesaiot-community-edition/releases/tag/v1.3.8).

## Security hardening

These protections are on by default. The links point to where each one is implemented or documented.

| Area | In place |
|---|---|
| **Secrets** | Every install generates its own random secrets, and the API refuses to start in production while any secret is still a `CHANGEME` placeholder ([`scripts/generate-secrets.sh`](scripts/generate-secrets.sh), [`config.py`](services/api/api/core/config.py)). |
| **Device identity** | A unique X.509 certificate per device from a two-tier Vault PKI. The certificate's common name is set by the server to the device id. Private keys stay in Vault. |
| **Transport** | TLS 1.2 and 1.3 only, AEAD ciphers only (no CBC, no SHA-1). MQTT is offered only over TLS on the network. The mTLS listener requires a client certificate and checks revocation (CRL) during the handshake ([security-tls-mtls.md](docs/en/security-tls-mtls.md)). |
| **Authorization** | Each device can publish and subscribe only on its own topics. Organization API keys can read but cannot write. Unknown credentials fail closed. |
| **Accounts** | bcrypt password hashing, per-IP and per-account lockout, `Retry-After` on every `429`, and constant-time secret comparison. |
| **Attack surface** | The API and the databases are not published to the host, and management ports bind to `127.0.0.1`. Networks are segmented. Containers run with `no-new-privileges`, and the bridge also runs read-only with all capabilities dropped. |
| **Supply chain** | CI runs dependency scanning (pip-audit, npm audit, Trivy), secret scanning and image scanning, and fails on HIGH or CRITICAL findings. |
| **Disclosure** | A coordinated vulnerability disclosure policy in English and Thai ([`SECURITY.md`](SECURITY.md)). |

How this maps to ETSI EN 303 645 and the NCSA Consumer IoT guidelines, including what is **not** covered yet, is in [compliance-en-303-645-ncsa.md](docs/en/compliance-en-303-645-ncsa.md). Two of the open items are that images are not yet signed and there is no standalone threat-model document. Operators still own their deployment: read the hardening checklist in [`SECURITY.md`](SECURITY.md#hardening-reminders-for-operators) before going live.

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

## Screens

A quick tour of the admin UI (single-organization Community Edition).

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
posture: platform health score, active alerts, secure-device certificate sync,
MQTTS / MQTT-over-WS / HTTPS ingest rates, and an aggregated security score.

![Dashboard](docs/images/screenshots/screen-dashboard.png)

### Devices & Identity
Register devices and bind them to real X.509 identities; choose **serverTLS** or
**mTLS**, track certificate status, and view each device's live telemetry.

![Devices & Identity](docs/images/screenshots/screen-devices.png)

### Users
Local user accounts, roles and JWT authentication for the single organization
(bcrypt password hashing, optional email/OTP).

![Users](docs/images/screenshots/screen-users.png)

### Certificates
Issue, renew and revoke device & service certificates from the two-tier
HashiCorp Vault PKI (root → intermediate).

![Certificates](docs/images/screenshots/screen-certificates.png)

### API Keys — Developer Access
Issue, scope, rotate and revoke organization API keys for the REST API / gateway,
with per-key rate limits and usage. Keys are stored as a hash + prefix and shown
in full exactly once.

![API Keys](docs/images/screenshots/screen-api-keys.png)

### Compliance
The deployment's standards posture — ETSI EN 303 645 and ISO/IEC 27402 — about
the **70% baseline** the Community Edition ships at the platform layer, with the
remaining operator/roadmap items published as openly as the strengths.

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


**11 containers:** `vault`, `vault-agent`, `mongodb`, `timescaledb`, `redis`,
`api`, `admin-ui`, `emqx`, `mqtt-bridge`, `nginx`, `apisix`.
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
git clone <your-fork-url> tesaiot-community-edition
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
| EMQX MQTT | `:1883` plain · `:8883` mTLS · `:8884` serverTLS · `:8083/:8084` WS/WSS |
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
