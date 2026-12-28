<!--
SPDX-License-Identifier: Apache-2.0
Copyright TESAIoT Platform contributors
-->

# Device / Identity Management

A "device" in TESAIoT Community Edition is a record in MongoDB (`devices`
collection) bound to a cryptographic identity — either a username/password
(serverTLS) or an X.509 client certificate from Vault PKI (mTLS), plus an
optional API key for HTTPS telemetry. This document covers registering and
managing devices and their identities.

---

## 1. Device lifecycle overview

```
register ─► assign identity ─► connect & send telemetry ─► monitor ─► renew/revoke ─► retire
            (password / cert / API key)                      (Device Details + dashboard)
```

Each device record carries at least: `device_id` (unique), name/metadata,
status, the chosen auth mode, and identity references (e.g.
`certificate_serial`, API key id). `device_id` has a unique index;
`certificate_serial` is indexed for cert lookups.

---

## 2. Registering a device

### Via the Admin UI
Open **Devices → Add Device**, enter a device name and type, choose the
authentication mode (serverTLS password or mTLS certificate), and save. The form
has no `device_id` field: the server assigns one, and the device's details show
it as **Device ID**. The UI walks you through downloading credentials /
certificate or showing a QR code.

### Via the API (prefix `/api/v1/devices`, admin JWT)

| Method & path | Purpose |
|---------------|---------|
| `GET  /api/v1/devices/` | List devices. |
| `POST /api/v1/devices/` | Create a device. |
| `GET  /api/v1/devices/<id>` | Get one device. |
| `PUT  /api/v1/devices/<id>` | Update a device. |
| `DELETE /api/v1/devices/<id>` | Delete a device. |
| `PUT  /api/v1/devices/<id>/status` | Enable / disable. |
| `GET  /api/v1/devices/stats` | Fleet statistics. |
| `POST /api/v1/devices/bulk-import` | CSV bulk import (`/bulk-import/template`, `/bulk-import/validate-csv`). |

Create a device:

```bash
TOKEN=<admin access_token>
curl -k -X POST https://localhost/api/v1/devices/ \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"device_id":"sensor-01","name":"Workshop sensor","auth_mode":"mtls"}'
```

### Importing many devices from a CSV file

In the Admin UI, open **Devices & Identity → Provisioning**.

1. Choose **Download CSV Template**.
2. Fill in one device per row. `device_id`, `name`, `type` and `auth_mode` (`server_tls` or `mtls`) are required. `trustm_uid`, `location_name`, `latitude`, `longitude`, `description`, `manufacturer`, `model`, `network_type` and `firmware_version` are optional.
3. Upload the file and check the validation result and the preview.
4. Choose **Import**. Rows that were not created are listed with the reason.

![CSV import](../images/screenshots/screen-csv-import.png)

---

## 3. Device identities

### 3.1 Certificate (mTLS)

| Method & path | Purpose |
|---------------|---------|
| `GET  /api/v1/devices/<id>/certificate/info` | Cert metadata (serial, expiry). |
| `GET  /api/v1/certificates/devices/<id>/certificate/download/<type>` | Download cert / key / CA. |
| `POST /api/v1/devices/<id>/certificate/renew` | Re-issue from Vault PKI. |
| `POST /api/v1/devices/<id>/certificate/revoke` | Revoke the cert. |
| `GET\|POST /api/v1/devices/<id>/public-key` | Manage / submit a device public key (CSR flow). |

The certificate is issued from the Vault PKI `iot-device-ecc` / `device-cert` /
`csr-signing` roles and recorded in the `certificates` collection. See
[certificate-lifecycle.md](certificate-lifecycle.md).

### 3.2 Password (serverTLS)

| Method & path | Purpose |
|---------------|---------|
| `POST /api/v1/devices/<id>/reset-password` | Generate / reset the MQTT password. |
| `GET  /api/v1/devices/<id>/password/view/<token>` | One-time password reveal. |

The password is validated by EMQX via the API auth webhook on the serverTLS
listener (`:8884`).

### 3.3 API key (HTTPS telemetry)

| Method & path | Purpose |
|---------------|---------|
| `POST /api/v1/devices/<id>/regenerate-api-key` | (Re)issue the device API key. |

The device sends the key as `X-API-Key` to `POST /api/v1/telemetry` on `443`.
nginx limits `/api/` per client address and the API validates the key. There is
no per-key rate limit.

A device key sends for its own device. A standard API key that names no device
can send readings for **any device of its organization**, and for no device of
another: give it only to a system you would trust with all of them. A stored key
that records no organization sends for none. Administrators can revoke these
keys on the **API Keys** page ([verification.md](verification.md) §5). See
[api-gateway-apisix.md](api-gateway-apisix.md).

An `org_user` can issue or reset a device's password and API key only for a
device it created or owns.

### 3.4 QR / zero-touch provisioning

| Method & path | Purpose |
|---------------|---------|
| `GET  /api/v1/devices/<id>/qrcode` | Enrollment QR code. |
| `POST /api/v1/devices/qrcode/scan` | Complete enrollment from a scanned QR. |
| `POST /api/v1/devices/provision/zero-touch` | Zero-touch provisioning. |

The QR encodes the public ingest URLs (`TESA_PUBLIC_*` in `.env`).

---

## 4. Choosing serverTLS vs mTLS

| | serverTLS | mTLS |
|---|-----------|------|
| Device identity | username + password | X.509 client cert |
| MQTT port | `8884` | `8883` |
| HTTPS ingest | `443` (API key/password) | `9444` (client cert) |
| Setup effort | low | higher (cert provisioning) |
| Assurance | medium | high |

You can mix modes across the fleet. See
[security-tls-mtls.md](security-tls-mtls.md) for the full flow.

---

## 5. Sending telemetry from a device

### MQTT (preferred)
Publish to a device-scoped topic; the broker authorizes via the API ACL webhook
and the bridge forwards it to TimescaleDB. The client ID (`-i`) must be the device ID; without it the broker answers `not authorised`.

```bash
# mTLS
mosquitto_pub -h <DOMAIN> -p 8883 -i sensor-01 \
  --cafile ca-bundle.pem --cert device-cert.pem --key device-key.pem \
  -t "devices/sensor-01/telemetry" -m '{"temperature":23.5}'

# serverTLS (username/password)
mosquitto_pub -h <DOMAIN> -p 8884 -i sensor-01 --cafile ca-bundle.pem \
  -u sensor-01 -P '<device-password>' \
  -t "devices/sensor-01/telemetry" -m '{"temperature":23.5}'
```

### HTTPS
```bash
# With an API key (nginx, 443)
curl --cacert ca-bundle.pem -X POST https://<DOMAIN>/api/v1/telemetry \
  -H "X-API-Key: <device-api-key>" -H 'Content-Type: application/json' \
  -d '{"device_id":"sensor-01","data":{"temperature":23.5}}'

# Via nginx mTLS ingest with a client certificate
curl --cert device-cert.pem --key device-key.pem --cacert ca-bundle.pem \
  -X POST https://<DOMAIN>:9444/api/v1/telemetry \
  -H 'Content-Type: application/json' \
  -d '{"device_id":"sensor-01","data":{"temperature":23.5}}'
```

The body needs both `device_id` and `data`, and `device_id` must be the device
the key belongs to. Send API-key telemetry to `443`: the APISIX gateway on
`9443` answers `401` to a device key on the telemetry paths.

**Which CA file.** `443`, `9443` and `9444` are verified with the server's CA, `config/tls/ca-bundle.pem` on the server (copy it to the device as `ca-bundle.pem`). The `ca-chain.pem` / `ca-root.pem` inside a device bundle is for MQTT (`8883`/`8884`) only and does not verify HTTPS. If you have replaced the server certificate, use the CA that issued it.

### The time of a reading

A device may put its own time in the message as `timestamp`, over MQTT or HTTPS:

```json
{"temperature": 23.5, "timestamp": "2026-12-19T10:15:00+07:00"}
```

- It is used when it is ISO 8601 **with a timezone** (`Z` or `+07:00`), no more than 7 days old and no more than 5 minutes ahead of the server.
- Otherwise, or with no time at all, the reading is stored under the time it arrived. A board without a correct clock needs to send nothing.
- Every reading records `received_at` and `timestamp_source` (`device` or `server`) in its metadata. **Last seen** and **Online** follow the time of arrival.
- An HTTPS request whose `timestamp` cannot be read is refused with `400`, as before.

In an HTTPS body, `timestamp` sits next to `data`, not inside it.

---

### Readings a device keeps while offline (MQTT)

A device that stores readings until the platform has them adds a receipt:

```json
{"temp": 41.2, "timestamp": "2026-12-27T09:15:00Z", "receipt": {"log": "a3f9c1", "seq": 1042}}
```

`log` is 1-64 characters of `A-Z a-z 0-9 _ -`, chosen by the device for one stored series; `seq` is a whole
number from 0 to 2^53 that grows by one. `timestamp` must carry a time zone, be no more than 5 minutes ahead,
and no more than 7 days old. Subscribe to `device/<id>/commands/telemetry_ack` (QoS 1):

| Answer | Meaning |
|---|---|
| `{"log":"a3f9c1","stored":[1042]}` | Stored. Remove it from the device. |
| `{"log":"a3f9c1","refused":[1042],"why":"too_old"}` | Never taken: also `bad_time`, `bad_data`. |
| `{"log":null,"refused":[],"why":"bad_receipt"}` | The receipt is not in the form above; nothing was stored. |

No answer means send it again. (device, log, seq) is stored once however often it is sent. An answer the
broker always refuses can delay other devices' answers by about three minutes before it is dropped.
A reading without `receipt` is handled as before.

## 6. Monitoring devices

- **Device Details** in the Admin UI shows status, identity, certificate health,
  and the live **Telemetry Dashboard** (see
  [telemetry-dashboard.md](telemetry-dashboard.md)).
- `GET /api/v1/devices/<id>/health`, `/status`, `/logs`, `/telemetry/last`.
- Certificate monitoring: `GET /api/v1/certificates/expiring`,
  `/renewal-candidates`, `/device/<id>/status`.

---

## 7. Sending a command to a device

A device that listens for commands subscribes to
`device/<id>/commands/config`. Send one from the device's page
in the Admin UI (**Device Details → Command**, shown to users who may update
devices): it answers **Sent**, **Not sent** with the reason, or **Unconfirmed**,
which match `202`, `502`/`503` and `504` below. Under the box are the device's
last five commands from the audit log (when, who, what, result). Or publish through the API:

```bash
TOKEN=<access_token of a user who may update devices>
curl -k -X POST https://localhost/api/v1/devices/sensor-01/commands/config \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"led":1}'
```

- The body is a JSON object; what the fields mean is up to the device.
- At most **255 bytes** once written compactly: the released PSoC Edge firmware
  and TESAIoT Scene's bridge cannot take more.
- Only signed-in users with the *device update* permission, and only for devices
  of their own organization. API keys cannot send commands.

| Answer | Meaning |
|--------|---------|
| `202` | Sent: the broker accepted the message (QoS 1). |
| `502 COMMAND_NOT_SENT` | Not sent: the broker could not be reached or refused the connection. |
| `504 COMMAND_UNCONFIRMED` | The message was handed to the broker and no acknowledgement came. It may or may not arrive: check the device's telemetry before sending it again. |
| `503 AUDIT_UNAVAILABLE` | Not sent: the audit log could not be written. |

- Sent is not the same as done: the message is not retained, so a device that is
  offline never gets it, and the device sends no reply on this route. Check its
  telemetry to see what it did.
- Every command is in the audit log with who sent it, when and what:
  `GET /api/v1/logs/audit?action=device.command` (add `resource_id=<device id>` for one device). It has two records with the
  same `command_id`: `requested`, written before anything is published, then
  `success`, `failure` or `unconfirmed`.
