<!--
SPDX-License-Identifier: Apache-2.0
Copyright TESAIoT Platform contributors
-->

# MQTT Broker (EMQX)

EMQX 5 is the MQTT broker. It exposes plain, serverTLS and mTLS listeners, and
delegates device/user authentication and authorization to the CE API over HTTP
webhooks. Configuration lives in `config/emqx/emqx.conf`.

---

## 1. Listeners

| Listener | Port | TLS | Client cert | Use |
|----------|------|-----|-------------|-----|
| `tcp.default` | `1883` | none | — | local / dev only |
| `ssl.servertls` | `8884` | serverTLS | not required (`verify_none`) | password auth over TLS |
| `ssl.bridge` | `8885` | serverTLS | not required | the mqtt-bridge only, inside the Docker network (not published) |
| `ssl.mtls` | `8883` | mTLS | **required** (`verify_peer`, `fail_if_no_peer_cert`) | certificate identity |
| `ws.default` | `8083` | none | — | WebSocket (dev) |
| `wss.default` | `8084` | serverTLS | not required | WebSocket over TLS |
| dashboard | `18083` | http | — | admin UI (**keep private**) |
| `tcp.edge` | `18884` | none, behind `mqtt-edge` | - | password MQTT arriving on 8884 (never published) |
| `ws.edge` | `18085` | none, behind `mqtt-edge` | - | WebSocket arriving on 8084 (never published) |

From outside, ports `8884` and `8084` belong to `tesa-mqtt-edge`, which ends TLS
there and accepts the hybrid key exchange (see
[security-tls-mtls.md](security-tls-mtls.md) §7). `ssl.servertls` and
`wss.default` are not published; `mqtt-bridge` uses `ssl.servertls` inside the
Docker network.

Server cert/key and the CA bundle are rendered into `/opt/emqx/etc/certs` by the
`vault-agent` (`key.pem`, `cert-with-chain.pem`, `vault-ca-bundle.pem`). Both
TLS listeners use TLS 1.2/1.3 with modern AES-GCM / CHACHA20 cipher suites.

---

## 2. Authentication chain

EMQX tries authenticators in order; an `ignore` result falls through to the next:

1. **Built-in database** — only the internal `mqtt-bridge` service account,
   bootstrapped from `config/emqx/auth-built-in-db-bootstrap.csv`. Always
   available, even while the API restarts.
2. **HTTP webhook** — for all real devices and users:
   ```
   POST http://tesa-api:5566/api/v1/emqx/auth
   Authorization: Bearer <EMQX_WEBHOOK_SECRET>
   body: username, password, clientid, peerhost, protocol, sockport,
         cert_common_name, cert_subject
   ```
   The API verifies the password (serverTLS) or the client-cert CN/serial (mTLS)
   against the MongoDB device registry + Vault PKI.

> The bearer secret must match on both sides — it is the `EMQX_WEBHOOK_SECRET`
> value, injected into `emqx.conf` and passed to the API automatically.

---

## 3. Authorization (ACL)

Topic/action authorization is delegated to the API:

```
POST http://tesa-api:5566/api/v1/emqx/acl
Authorization: Bearer <EMQX_WEBHOOK_SECRET>
body: username, topic, action, clientid, protocol, sockport
```

- `no_match = deny`, `deny_action = disconnect` — default-deny, drop on failure.
- ACL results are cached (max 10000 entries, TTL 1 minute).
- `config/emqx/acl.conf` provides a static fallback.

This lets the API enforce per-device topic scoping (e.g. a device may only
publish to `devices/<its-id>/#`).

---

## 4. The internal mqtt-bridge

`tesa-mqtt-bridge` connects to EMQX over serverTLS `8885`, checking the broker
certificate against the CA bundle that vault-agent renders, as user
`mqtt-bridge`. It subscribes to telemetry topics and forwards messages to the
API, which writes them to TimescaleDB/MongoDB. The bridge runs read-only with
all capabilities dropped.

Listener `8885` accepts only a token that the bridge signs with
`MQTT_BRIDGE_PASSWORD` (JWT), and the broker keeps no account for it. After
changing that value, run `make secrets`, then `make up`, then
`docker compose restart emqx mqtt-bridge`.

**Readings are kept until they are stored.** The bridge sends them in batches and
acknowledges a message only after the API has written it. While the API is
unavailable, or the bridge restarts, they wait in the broker, up to 20,000
messages (`zones.bridge` in `emqx.conf`; at 100 a second that is over three
minutes). What the bridge's session holds is kept in memory:

- if **EMQX** stops, the messages waiting in it are lost;
- messages over the 20,000 are dropped, counted by
  `emqx ctl broker metrics` as `delivery.dropped.queue_full`;
- a session is kept for 2 hours after the bridge disconnects;
- a reading without its own `timestamp` is stamped when the API receives it,
  which after a wait is later than when it was sent.

All of this holds for QoS 1. A QoS 0 message is never acknowledged: it can be
lost when the bridge stops, and past 10,000 waiting in the bridge it is dropped
(`Dropped=` in the bridge's statistics line). While either database is
unavailable, readings wait in the broker the same way.

`init-emqx.sh` provisions / updates the `mqtt-bridge` user in the built-in auth
DB from `.env`; it is also seeded by the bootstrap CSV on first boot.

---

## 5. Connecting devices

The client ID (`-i`) must be the device ID; without it the broker answers `not authorised`.

### mTLS (port 8883)
```bash
mosquitto_pub -h <DOMAIN> -p 8883 -i sensor-01 \
  --cafile ca-bundle.pem \
  --cert device-cert.pem --key device-key.pem \
  -t "devices/sensor-01/telemetry" -m '{"temperature":23.5}'
```

### serverTLS (port 8884, username/password)
```bash
mosquitto_pub -h <DOMAIN> -p 8884 -i sensor-01 \
  --cafile ca-bundle.pem \
  -u sensor-01 -P '<device-password>' \
  -t "devices/sensor-01/telemetry" -m '{"temperature":23.5}'
```

The CA bundle comes from the Vault PKI (the device cert/key for mTLS, and the
serverTLS trust anchor, are obtained from the platform — see
[device-management.md](device-management.md)).

### What the MQTT TLS listeners send

`8883`, `8884` and `8084` send the broker certificate and the intermediate CA, not the
root CA. This differs from `443`, `9443` and `9444`, which use the bootstrap CA.

- A client that takes a CA file needs `ca-bundle.pem`, as in the examples above.
- A client that pins a CA by fingerprint, such as BENTO Scene, pins the intermediate,
  the second certificate the listener sends:

```bash
echo | openssl s_client -showcerts -connect <DOMAIN>:8884 2>/dev/null |
  awk '/BEGIN CERT/{n++} n==2' | openssl x509 -noout -fingerprint -sha256
```

Run it on the CE host, or compare the value with one taken there: a fingerprint read
over an untrusted network only says what answered.

### After `make set-domain`

`make set-domain DOMAIN=<name or IPv4 address>` accepts a domain name or an IPv4
address only, not IPv6. It changes the certificates as follows:

- `443`, `9443`, `9444`: a **new bootstrap CA**, so its fingerprint changes. Run
  `make init-pki`, then give the new `config/tls/ca-bundle.pem` to every client that
  uses that file or pins the bootstrap CA.
- `8883`, `8884`, `8084`: the broker certificate is issued again for the new name or
  address by the **same intermediate CA**, so a client that pins the intermediate, or
  already trusts the Vault chain, keeps what it has. EMQX starts sending it within
  about ten seconds of being issued, and connected clients stay connected.

Upgrading from 1.3.9 or earlier, if `set-domain` was ever run on this host:

```bash
docker compose up -d --force-recreate vault-agent   # issues the broker certificate again
# only if DOMAIN is an IP address (the old certificate names it as DNS:):
make set-domain DOMAIN=<the same address>
make init-pki
```

---

## 6. Dashboard & operations

```bash
docker exec tesa-emqx emqx ctl status          # broker status
docker exec tesa-emqx emqx ctl listeners       # listener state
docker exec tesa-emqx emqx ctl authn list      # authenticators
make logs s=emqx
```

EMQX dashboard: `http://localhost:18083` (user `admin`, password
`EMQX_DASHBOARD_PASSWORD`). **Do not expose `:18083` publicly.**

---

## 7. MQTT settings

From `emqx.conf`: max packet size 10 MB, QoS up to 2, retained messages enabled,
wildcard + shared subscriptions enabled, session expiry 2h, max inflight 32.
Tune these in `config/emqx/emqx.conf` and restart EMQX to apply.
