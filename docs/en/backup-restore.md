<!--
SPDX-License-Identifier: Apache-2.0
Copyright TESAIoT Platform contributors
-->

# Backup & Restore

TESAIoT Community Edition ships `scripts/backup.sh` and `scripts/restore.sh`
(wrapped by `make backup` / `make restore`) to capture and recover everything
needed to rebuild a deployment: both databases plus the secrets and certificate
material.

---

## 1. What a backup contains

`make backup` produces a single, mode-`600` archive at
`backups/tesaiot-community-edition-<timestamp>.tar.gz` containing:

| Item | Source |
|------|--------|
| `mongodb.archive.gz` | `mongodump` (gzip archive) of all MongoDB databases. |
| `timescaledb.dump` | `pg_dump -Fc` of the telemetry database. |
| `vault-data.tar.gz` | snapshot of the `vault-data` volume — **the whole Vault PKI** (CA keys, issued-cert index, KV device certs). |
| `emqx-data.tar.gz` | snapshot of the `emqx-data` volume (built-in auth DB, retained messages). |
| `.env` | All secrets, **including Vault unseal keys + root token**. |
| `config/mongodb-keyfile` | MongoDB replica-set keyfile. |
| `config/tls/` | serverTLS cert/key + CA bundle (incl. the Vault client-CA chain). |
| `config/secrets-unified/` | vault-agent AppRole role-id / secret-id. |
| `config/token-api/` | the API's Vault token. |
| `config/rendered/` | the rendered runtime configs (`emqx.conf`, bootstrap CSV, APISIX `config.yaml`/`apisix.yaml`, nginx `30-iot-mtls.conf`) so they stay in sync with the restored `.env`. |

> **The archive contains live secrets.** Treat it like a password vault: encrypt
> at rest, restrict access, store off-host.

> **Vault note:** the volume snapshots are taken live (crash-consistent). For a
> bit-exact copy stop the stack first and use the volume-level procedure in §4.

---

## 2. Creating a backup

```bash
make backup
# -> backups/tesaiot-community-edition-YYYYMMDD-HHMMSS.tar.gz
```

The stack should be running (the script execs `mongodump` / `pg_dump` inside the
DB containers). Schedule it with cron, e.g. nightly:

```cron
30 2 * * *  cd /path/to/tesaiot-community-edition && /usr/bin/make backup >> logs/backup.log 2>&1
```

Copy the resulting archive to secure off-host storage and prune old ones.

---

## 3. Restoring

### On the machine that made the backup

The stack must be up:

```bash
make up
make restore FILE=backups/tesaiot-community-edition-YYYYMMDD-HHMMSS.tar.gz
make restart
make unseal        # Vault starts sealed
make health
```

`restore.sh` will:

1. Extract the archive to a temp dir.
2. Restore `.env` (keeping the previous one as `.env.bak.<epoch>`; `JWT_SECRET` is made new, so **everyone signs in again after a restore**), the mongo
   keyfile, `config/tls/`, the vault-agent AppRole, the API token, and the
   rendered runtime configs.
3. Restore the `vault-data` / `emqx-data` volume snapshots (stopping and
   restarting the owning container around the copy).
4. `mongorestore --drop` the MongoDB archive: the data first, the accounts last.
5. Restore the TimescaleDB dump into a new database, then put it in place of the
   current one. If it fails, the current telemetry is left as it was. This needs
   disk space for a second copy of the telemetry for the duration.

The exit status says whether the data came back:

| Status | Meaning |
|--------|---------|
| `0` | Everything in the archive was restored. |
| `2` | Config and secrets are in place, but something is not loaded yet because its container does not exist or is not running. |
| `1` | Something failed or is missing from the archive; the message names it. |

(`make restore` reports `Error 1` or `Error 2` for the last two.) If MongoDB
fails part way it can be left partly loaded: fix the cause and run the restore
again.

### Onto a new machine

Use the same release the backup was made with, and follow this order:

```bash
git clone <repo> && cd tesaiot-community-edition
./scripts/restore.sh <archive>     # 1) .env, keyfile, TLS, AppRole, rendered configs (status 2)
make build
docker compose up -d vault mongodb timescaledb
docker compose create emqx         # creates the broker's data volume, not started
make init-db                       # MongoDB replica set
./scripts/restore.sh <archive>     # 2) vault-data, emqx-data and both databases (status 0)
make install                       # unseals the restored Vault, issues certificates from it, starts the rest
make health
```

An archive made before 1.5.1 keeps the broker's data under a node name that is an
address; the restore moves it to the fixed name (`scripts/emqx-node-migrate.sh`). When
the broker was stopped during the restore the data waits in the `emqx-data` volume
and `make install` (or `make up`) loads it; the restore says so.

**Do not run `make up` or `make install` before the second restore.** Vault would
create a new CA and the broker would keep certificates from it: your devices
refuse them, although `make health` shows every service `UP`. The same applies to
a machine that already ran an install. In both cases run `make clean` (it deletes
that machine's data) and start again.

Because `.env` (with the Vault unseal keys + root token) and the `vault-data`
snapshot come from the same archive, the restored Vault unseals with the
restored keys and the original CA keeps working — already-issued device certs
stay valid.

---

## 4. Volume-level snapshots (full DR)

For bit-exact disaster recovery of Vault and the databases, snapshot the Docker
volumes while the stack is stopped:

```bash
make down
for v in vault-data vault-credentials mongodb-data timescale-data emqx-data emqx-certs; do
  docker run --rm -v "tesaiot-community-edition_${v}:/data" -v "$PWD/backups:/out" \
    alpine tar -czf "/out/${v}.tar.gz" -C /data .
done
make up
```

(The volume name prefix is the Compose project name — usually the directory
name. Check with `docker volume ls`.)

Restore a volume:

```bash
make down
docker run --rm -v "tesaiot-community-edition_vault-data:/data" -v "$PWD/backups:/in" \
  alpine sh -c 'rm -rf /data/* && tar -xzf /in/vault-data.tar.gz -C /data'
make up
```

---

## 5. Restore checklist

- [ ] Stored the archive off-host and encrypted.
- [ ] Verified `.env` restored (and the previous one backed up).
- [ ] `make health` shows all services `UP`.
- [ ] Vault is unsealed (`docker exec tesa-vault vault status`).
- [ ] Telemetry visible in Device Details.
- [ ] Test login with a known user.
