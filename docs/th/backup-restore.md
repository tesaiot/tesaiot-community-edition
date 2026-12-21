# การสำรองและกู้คืนข้อมูล

TESAIoT Community Edition มีสคริปต์สำรอง/กู้คืนที่ครอบคลุมฐานข้อมูลและ secret/config ที่จำเป็นต่อการ
กู้คืน stack กลับมา

## สิ่งที่ถูกสำรอง

`scripts/backup.sh` จะ dump และเก็บ:

- **MongoDB** — ทะเบียนผู้ใช้/อุปกรณ์/ใบรับรอง
- **TimescaleDB** — ข้อมูล telemetry time-series
- **config/secrets** ที่จำเป็นต่อการกู้คืน: `.env`, mongo keyfile, TLS material, vault-agent approle
  รวมถึงไฟล์ config ที่ render แล้ว (emqx.conf, apisix.yaml ฯลฯ)
- **Vault storage** — snapshot ของ volume `vault-data` (ทั้ง PKI: กุญแจ CA, ทะเบียนใบรับรอง)
- **EMQX data** — snapshot ของ volume `emqx-data` (auth DB ภายใน, retained messages)

ผลลัพธ์: `./backups/tesaiot-community-edition-<timestamp>.tar.gz`

## การสำรอง

```bash
make backup
```

หรือเรียกสคริปต์ตรง:

```bash
./scripts/backup.sh
```

ไฟล์ backup จะถูกตั้งชื่อด้วย timestamp เช่น `backups/tesaiot-community-edition-20260608-143000.tar.gz`

> เก็บไฟล์ backup ไว้นอกเครื่อง (off-site) เพราะมี secret ทั้งหมดรวมถึง Vault unseal key
> และ root token

## การกู้คืน

### บนเครื่องเดิมที่ทำ backup

stack ต้องทำงานอยู่:

```bash
make up
make restore FILE=backups/tesaiot-community-edition-20260608-143000.tar.gz
make restart
make unseal        # Vault เริ่มขึ้นมาในสถานะ sealed
make health
```

`restore.sh` จะทำตามลำดับ:

1. แตกไฟล์ archive ไปยังไดเรกทอรีชั่วคราว
2. กู้คืน config + secret (`.env` โดยเก็บของเดิมเป็น `.env.bak.<epoch>`, keyfile, TLS, approle, API token, rendered configs)
   (`JWT_SECRET` จะถูกสร้างใหม่ **ทุกคนต้องเข้าสู่ระบบใหม่หลังกู้คืน**)
3. กู้คืน volume `vault-data` / `emqx-data` (หยุดและเปิด container เจ้าของให้เอง)
4. โหลด MongoDB ด้วย `mongorestore --drop` ข้อมูลก่อน บัญชีผู้ใช้ฐานข้อมูลทีหลังสุด
5. โหลด TimescaleDB ลงฐานข้อมูลใหม่ แล้วจึงสลับเข้าแทนของเดิม ถ้าล้มเหลว ข้อมูล telemetry เดิมยังอยู่ครบ
   ระหว่างกู้ต้องมีพื้นที่ดิสก์พอสำหรับ telemetry อีกหนึ่งชุด

รหัสจบบอกว่าข้อมูลกลับมาหรือไม่:

| รหัส | ความหมาย |
|------|----------|
| `0` | กู้คืนครบทุกอย่างใน archive |
| `2` | วาง config และ secret แล้ว แต่บางส่วนยังไม่ได้โหลด เพราะ container ยังไม่มีหรือไม่ได้ทำงาน |
| `1` | มีบางส่วนล้มเหลวหรือไม่มีใน archive ข้อความจะบอกชื่อ |

(`make restore` จะแสดง `Error 1` หรือ `Error 2` สำหรับสองกรณีหลัง) ถ้า MongoDB ล้มกลางทาง
ข้อมูลอาจเข้าไปเพียงบางส่วน ให้แก้สาเหตุแล้วกู้คืนซ้ำ

## ขั้นตอนกู้คืนบนเครื่องใหม่ (disaster recovery)

ใช้ release เดียวกับตอนทำ backup และทำตามลำดับนี้:

```bash
# 1. clone โปรเจกต์และคัดลอกไฟล์ backup มาที่ ./backups
git clone <repo> && cd tesaiot-community-edition

# 2. กู้คืนรอบแรก: .env / keyfile / TLS / approle / rendered configs (จบด้วยรหัส 2)
./scripts/restore.sh backups/tesaiot-community-edition-<timestamp>.tar.gz

# 3. build และยกเฉพาะ Vault กับฐานข้อมูล
make build
docker compose up -d vault mongodb timescaledb
docker compose create emqx     # สร้าง volume ข้อมูลของ broker โดยยังไม่เปิด
make init-db                   # ตั้ง MongoDB replica set

# 4. กู้คืนรอบสอง: vault-data, emqx-data และฐานข้อมูลทั้งสอง (จบด้วยรหัส 0)
./scripts/restore.sh backups/tesaiot-community-edition-<timestamp>.tar.gz

# 5. unseal Vault ที่กู้มา ออกใบรับรองจาก Vault นั้น แล้วเปิดบริการที่เหลือ
make install
make health
```

ไฟล์สำรองที่ทำก่อน 1.5.1 เก็บข้อมูลของโบรกเกอร์ไว้ใต้ชื่อโหนดที่เป็นที่อยู่ การกู้คืนจะย้ายไปชื่อคงที่
(`scripts/emqx-node-migrate.sh`) ถ้าโบรกเกอร์หยุดอยู่ระหว่างกู้คืน ข้อมูลจะรออยู่ในวอลุ่ม `emqx-data`
และ `make install` (หรือ `make up`) จะโหลดให้ การกู้คืนจะแจ้งเรื่องนี้

**ห้ามรัน `make up` หรือ `make install` ก่อนกู้คืนรอบสอง** Vault จะสร้าง CA ใหม่ และ broker จะถือ
ใบรับรองจาก CA นั้นต่อไป อุปกรณ์เดิมจะปฏิเสธ ทั้งที่ `make health` แสดง `UP` ครบ เครื่องที่เคย
ติดตั้งมาแล้วก็เช่นกัน ทั้งสองกรณีให้รัน `make clean` (ลบข้อมูลของเครื่องนั้น) แล้วเริ่มใหม่

## ข้อควรระวัง

- การกู้คืนจะ **เขียนทับ** ข้อมูลในฐานข้อมูลปัจจุบัน — ตรวจให้แน่ใจก่อนรัน
- `.env` ที่กู้คืนมาต้องตรงกับ secret เดิม (โดยเฉพาะ Vault keys) มิฉะนั้นใบรับรองเดิมจะใช้ไม่ได้
  · `JWT_SECRET` เป็นข้อยกเว้น: restore สร้างใหม่เสมอ
- ค่า `DEFAULT_ORG_ID` ต้องเหมือนกับตอน backup เสมอ

## การสำรองอัตโนมัติ (แนะนำ)

ตั้ง cron บน host เพื่อสำรองเป็นประจำ เช่น ทุกวันตี 2:

```cron
0 2 * * * cd /path/to/tesaiot-community-edition && make backup >> logs/backup.log 2>&1
```

หมุนเวียนลบไฟล์ backup เก่าเพื่อประหยัดพื้นที่

## ดูเพิ่มเติม

- [certificate-lifecycle.md](certificate-lifecycle.md) — Vault keys ที่ต้องสำรอง
- [upgrade.md](upgrade.md) — สำรองก่อนอัปเกรดเสมอ
