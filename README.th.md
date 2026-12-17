# TESAIoT Community Edition

> เอกสารฉบับภาษาไทย — ดูฉบับภาษาอังกฤษได้ที่ [`README.md`](README.md)

**TESAIoT Community Edition** เป็นชุดแจกจ่าย (distribution) แบบโอเพนซอร์สภายใต้สัญญาอนุญาต
Apache-2.0 สำหรับการติดตั้งใช้งานเอง (self-host) ในรูปแบบ **องค์กรเดียว (single-organization)**
โดยสกัดมาจาก TESAIoT Secure IoT Platform ฉบับเต็ม เป้าหมายคือให้ทีมขนาดเล็กสามารถยกแพลตฟอร์ม
IoT ที่ปลอดภัยขึ้นมาใช้งานได้ด้วยคำสั่งเดียว บนเครื่องเดียว โดยไม่ต้องพึ่งพาบริการคลาวด์ภายนอก

## ความสามารถในขอบเขต (8 ด้าน)

1. **การจัดการผู้ใช้ (User Management)** — บัญชีผู้ใช้ภายใน บทบาท และการยืนยันตัวตนสำหรับองค์กรเดียว
2. **การจัดการอุปกรณ์ / อัตลักษณ์ (Device / Identity Management)** — ลงทะเบียน แสดงรายการ และจัดการอัตลักษณ์ของอุปกรณ์ IoT ตลอดวงจรชีวิต
3. **โหมดยืนยันตัวตน serverTLS และ mTLS** — รองรับทั้ง TLS ฝั่งเซิร์ฟเวอร์ และ mutual-TLS สำหรับอุปกรณ์
4. **การจัดการวงจรชีวิตใบรับรอง (Certificate Life-cycle)** — ออก ต่ออายุ และเพิกถอนใบรับรองผ่าน HashiCorp Vault PKI
5. **APISIX API Gateway** — เกตเวย์ขอบสำหรับจัดเส้นทางและป้องกัน API ของแพลตฟอร์ม
6. **EMQX MQTT Broker** — โบรกเกอร์ MQTT สำหรับรับ telemetry และคำสั่งควบคุมจากอุปกรณ์
7. **MongoDB และ TimescaleDB** — MongoDB สำหรับข้อมูลเอกสาร/เมทาดาทา และ TimescaleDB สำหรับข้อมูลอนุกรมเวลา
8. **แดชบอร์ด Telemetry** — กราฟ telemetry ที่ฝังอยู่ในหน้า Device Details

## สิ่งที่ไม่รวมอยู่ในชุดนี้

multi-tenancy / หลายองค์กร, AI inference, Flowise, OTA / firmware update, virtual-ota-server,
WebSocket B2B, cpp-ml-service, third-party services (BENTO IDE, Developer Hub, summit sites),
โมดูล analytics และ stack มอนิเตอร์ Grafana/Prometheus

## สถาปัตยกรรมโดยย่อ

stack ประกอบด้วย 11 services ที่จัดการผ่าน Docker Compose:

| Service | อิมเมจ | บทบาท | พอร์ตที่เผยแพร่ |
|---|---|---|---|
| `vault` | hashicorp/vault:1.18.3 | PKI + secrets engine | 8200 |
| `vault-agent` | hashicorp/vault:1.18.3 | render/ต่ออายุใบรับรองอัตโนมัติ | — |
| `mongodb` | mongo:8.0 | ทะเบียนผู้ใช้/อุปกรณ์/ใบรับรอง | — (ภายใน) |
| `timescaledb` | timescale/timescaledb:2.17.2-pg14 | telemetry time-series | — (ภายใน) |
| `redis` | redis:7.4.4-alpine | cache + rate-limit | — (ภายใน) |
| `api` | tesa-api | API หลัก (Flask + FastAPI) | 5566 |
| `admin-ui` | tesa-admin-ui | React SPA (nginx) | — (ภายใน) |
| `emqx` | emqx/emqx:5.10.0 | MQTT broker | 1883, 8883, 8884, 8083, 8084, 18083 |
| `mqtt-bridge` | tesa-mqtt-bridge | สะพาน telemetry EMQX → API | — |
| `nginx` | nginx:1.30.7-alpine | TLS termination + reverse proxy | 80, 443, 9444 |
| `apisix` | apache/apisix:3.11.0-debian | API gateway (standalone YAML, ปิด HTTP/2) | 9080, 9443, 9180 |

> APISIX ทำงานในโหมด standalone YAML จึง **ไม่ต้องใช้ etcd**

## มีอะไรใหม่ใน v1.3.9

รุ่นแก้ไข ไม่มีการย้ายข้อมูล อัปเกรดจาก v1.3.8 ด้วยการ checkout `v1.3.9` แล้วรัน `make secrets` ตามด้วย `make build` (หรือ `make pull` ถ้าใช้อิมเมจสำเร็จรูป) และ `make up` ([คู่มืออัปเกรด](docs/en/upgrade.md))

- **ไคลเอนต์ที่เชื่อ CA จาก chain ที่เซิร์ฟเวอร์ส่งมาต่อได้แล้ว** nginx (443, 9444) และ APISIX (9443) ส่ง CA ตามหลังใบรับรองของเซิร์ฟเวอร์ ส่วนเครื่องที่ติดตั้งไว้แล้ว `make secrets` จะเติม CA ลงใน `server-cert.pem` ให้
- **ติดตั้งบน Linux แบบไม่ใช้ root ได้ครบ** APISIX อ่านไฟล์ config ได้ผ่าน `chown` หรือ POSIX ACL และ preflight จะหยุดพร้อมบอกคำสั่งติดตั้งถ้าไม่มี `setfacl` ติดตั้งแพ็กเกจ `acl` ก่อน (`sudo apt-get install -y acl` บน Debian และ Ubuntu)
- **อีเมล OTP และรีเซ็ตรหัสผ่านส่งได้แล้ว**
- **admin เริ่มต้นจัดการผู้ใช้ในองค์กรได้** จากเมนู Actions ในหน้า `/users`
- **Let's Encrypt (TLS Option B) ใช้ได้** เพราะ mount webroot ของ certbot เข้า nginx แล้ว
- **`init-vault-pki.sh` บอกคำสั่งที่ถูกต้อง** (`docker compose up -d --force-recreate …`) เพื่อให้บริการใช้ AppRole ใหม่
- **ไม่มีช่องโหว่ค้างใน dependency** ตาม npm audit และ pip-audit

รายละเอียดทั้งหมดอยู่ใน [`CHANGELOG.md`](CHANGELOG.md#139---2026-12-17) และ[หน้ารุ่น v1.3.9](https://github.com/tesaiot/tesaiot-community-edition/releases/tag/v1.3.9)

## เริ่มต้นอย่างรวดเร็ว

ต้องมี Docker Engine + Docker Compose v2, `openssl`, `python3`, `curl` (บน Linux ที่ไม่ได้ติดตั้งด้วย root ต้องมี `acl` ด้วย) รันได้ทั้งบน
Linux และบน **Docker Desktop** (macOS ทั้ง Intel และ Apple Silicon รวมถึง Windows/WSL 2)
อิมเมจทั้งหมดเป็น multi-arch

```bash
cp .env.example .env

# ทางหลัก (เร็ว) — ดึงอิมเมจ pre-built แบบ multi-arch จาก ghcr.io/tesaiot/…
make install PREBUILT=1

# …หรือ build จาก source เอง (สำหรับ contributor / แก้โค้ด / ออฟไลน์)
# เป็น fallback อัตโนมัติด้วยถ้าดึงอิมเมจไม่ได้:
#   make install

# ระบุโดเมนตอนติดตั้งครั้งแรกได้ (ทั้งสองทาง):
#   make install PREBUILT=1 DOMAIN=iot.example.com

# อยากสร้าง admin ผ่านเบราว์เซอร์? เพิ่ม WIZARD=1 แล้ว claim เครื่องที่
# https://<domain>/setup ด้วย SETUP_TOKEN แบบใช้ครั้งเดียวที่พิมพ์ให้:
#   make install PREBUILT=1 WIZARD=1
```

`make install` จะรันลำดับ: preflight → secrets → **build จาก source** (หรือ
**`PREBUILT=1`** เพื่อดึงอิมเมจ pre-built) → vault/databases → Vault PKI →
db init → restart services ที่ต้องใช้ใบรับรอง → ยก app ขึ้น → emqx + apisix → health

> มีเพียง 3 อิมเมจที่ TESAIoT สร้างเอง (`api`, `admin-ui`, `mqtt-bridge`) และเผยแพร่ขึ้น
> GHCR ทุกครั้งที่ release ส่วนที่เหลือเป็นอิมเมจจากต้นทาง ทั้งสองทางได้ stack เหมือนกันเป๊ะ —
> Dockerfile เปิดให้ตรวจสอบได้ อิมเมจ pre-built ก็คือ build ที่คุณไม่ต้องรอเท่านั้นเอง

หลังติดตั้งเสร็จ:

- Admin UI / API: `https://localhost` (ผ่าน nginx) — เข้าระบบด้วย `ADMIN_EMAIL` / `ADMIN_PASSWORD` จาก `.env`
- EMQX dashboard: `http://localhost:18083`
- Vault UI: `http://localhost:8200`

ตรวจสอบว่าทุก service ทำงานครบด้วย:

```bash
make health      # ตารางสถานะ 11 services
make smoke       # ทดสอบ end-to-end (login → device → telemetry → MQTT → gateway)
```

อ่านรายละเอียดทั้งหมดได้ใน [`docs/th/installation.md`](docs/th/installation.md) และ
[`docs/th/verification.md`](docs/th/verification.md)

## ภาพหน้าจอ (Screens)

ทัวร์หน้าจอ Admin UI โดยย่อ (Community Edition แบบองค์กรเดียว)

### ตัวช่วยตั้งค่าครั้งแรก (First-run Setup Wizard)
Claim เครื่องที่ติดตั้งใหม่ผ่านเบราว์เซอร์ — **ไม่มี default credentials เด็ดขาด**
ติดตั้งด้วย `make install WIZARD=1` แล้วตัวติดตั้งจะพิมพ์ `SETUP_TOKEN` แบบใช้ครั้งเดียว
(พิสูจน์ว่าคุณเป็นเจ้าของเครื่องจริง) จากนั้น wizard จะพาสร้างบัญชีผู้ดูแลระบบพร้อมบังคับ
รหัสผ่านแข็งแรง และตั้งชื่อองค์กร ใน 4 ขั้นตอนสั้นๆ — token จะใช้ไม่ได้อีกถาวรทันทีที่ตั้งค่าเสร็จ
และการเปิด setup ใหม่ต้องมีสิทธิ์เข้าถึงเครื่อง (`make reset-setup`) เท่านั้น
ส่วนการติดตั้งแบบ headless (`make install` ปกติ) จะข้าม wizard และ seed admin จาก `.env`
เหมือนเดิมทุกประการ

![Setup wizard — welcome](docs/images/screenshots/screen-setup-1-welcome.png)

![Setup wizard — administrator](docs/images/screenshots/screen-setup-2-admin.png)

![Setup wizard — ready](docs/images/screenshots/screen-setup-5-success.png)

### เข้าสู่ระบบ (Sign in)
ยืนยันตัวตนด้วยอีเมล + รหัสผ่าน (bcrypt) สำหรับองค์กรเดียว admin ถูกสร้างผ่าน setup wizard
(หรือ seed จาก `ADMIN_EMAIL` / `ADMIN_PASSWORD` ในการติดตั้งแบบ headless)

![Sign in](docs/images/screenshots/screen-login.png)

### แดชบอร์ด (Operational Overview)
ภาพรวมเรียลไทม์ของอัตรา telemetry, ความเสถียรของแพลตฟอร์ม และสถานะความปลอดภัย

![Dashboard](docs/images/screenshots/screen-dashboard.png)

### Devices & Identity
ลงทะเบียนอุปกรณ์และผูกกับอัตลักษณ์ X.509 จริง เลือกโหมด **serverTLS** หรือ **mTLS**

![Devices](docs/images/screenshots/screen-devices.png)

### Certificates
ออก / ต่ออายุ / เพิกถอนใบรับรองอุปกรณ์และบริการจาก Vault PKI สองชั้น

![Certificates](docs/images/screenshots/screen-certificates.png)

### API Keys (Developer Access)
ออก กำหนดสิทธิ์ หมุน และเพิกถอน API key ระดับองค์กรสำหรับ REST API / gateway
(เก็บเป็น hash + prefix แสดงเต็มครั้งเดียวตอนสร้าง)

![API Keys](docs/images/screenshots/screen-api-keys.png)

### Compliance
สถานะมาตรฐานความปลอดภัยของระบบ — ETSI EN 303 645 และ ISO/IEC 27402 (~70% baseline
ที่ CE ครอบคลุมในชั้นแพลตฟอร์ม) พร้อมเปิดเผยส่วนที่เป็นความรับผิดชอบของผู้ดูแล/แผนงานอย่างตรงไปตรงมา

![Compliance](docs/images/screenshots/screen-compliance.png)

## เอกสาร (ภาษาไทย)

- [การติดตั้ง (installation.md)](docs/th/installation.md)
- [การตรวจสอบการทำงาน (verification.md)](docs/th/verification.md)
- [การตั้งค่า (configuration.md)](docs/th/configuration.md)
- [สถาปัตยกรรม (architecture.md)](docs/th/architecture.md)
- [ความปลอดภัย TLS/mTLS (security-tls-mtls.md)](docs/th/security-tls-mtls.md)
- [วงจรชีวิตใบรับรอง (certificate-lifecycle.md)](docs/th/certificate-lifecycle.md)
- [การจัดการผู้ใช้ (user-management.md)](docs/th/user-management.md)
- [การจัดการอุปกรณ์ (device-management.md)](docs/th/device-management.md)
- [API Gateway / APISIX (api-gateway-apisix.md)](docs/th/api-gateway-apisix.md)
- [MQTT / EMQX (mqtt-emqx.md)](docs/th/mqtt-emqx.md)
- [แดชบอร์ด Telemetry (telemetry-dashboard.md)](docs/th/telemetry-dashboard.md)
- [สำรอง/กู้คืนข้อมูล (backup-restore.md)](docs/th/backup-restore.md)
- [การแก้ปัญหา (troubleshooting.md)](docs/th/troubleshooting.md)
- [การอัปเกรด (upgrade.md)](docs/th/upgrade.md)

## สัญญาอนุญาต

เผยแพร่ภายใต้ Apache License 2.0 ดู [`LICENSE`](LICENSE) และ [`NOTICE`](NOTICE)

## หลักการโอเพนซอร์สและการใช้แบรนด์

โค้ดเป็น Apache-2.0 ส่วน **ชื่อและเครื่องหมาย "TESAIoT"** สมาคมสมองกลฝังตัวไทย (TESA)
ดูแลไว้ *เพื่อทุกคนที่ไว้ใจชื่อนี้*

- [`PRINCIPLES.md`](PRINCIPLES.md) — ปฏิญญาโอเพนซอร์ส: อะไรฟรีตลอดไป เราปกป้องอะไรและทำไม รายได้นำไปทำอะไร
- [`TRADEMARK.md`](TRADEMARK.md) — แนวปฏิบัติการใช้ชื่อ/แบรนด์ (อะไรทำได้ทันที / อะไรควรทักมาคุยก่อน — คำตอบเกือบจะเป็น "ได้" เสมอ)
- [`ADOPTERS.md`](ADOPTERS.md) — ใช้ TESAIoT อยู่? ยินดีต้อนรับให้เพิ่มชื่อองค์กรของคุณ (ไม่บังคับ)
