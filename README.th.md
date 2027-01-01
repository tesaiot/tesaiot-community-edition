# TESAIoT Community Edition

> เอกสารฉบับภาษาไทย — ดูฉบับภาษาอังกฤษได้ที่ [`README.md`](README.md)

**TESAIoT Community Edition** เป็นชุดแจกจ่าย (distribution) แบบโอเพนซอร์สภายใต้สัญญาอนุญาต
Apache-2.0 สำหรับการติดตั้งใช้งานเอง (self-host) ในรูปแบบ **องค์กรเดียว (single-organization)**
โดยสกัดมาจาก TESAIoT Secure IoT Platform ฉบับเต็ม เป้าหมายคือให้ทีมขนาดเล็กสามารถยกแพลตฟอร์ม
IoT ที่ปลอดภัยขึ้นมาใช้งานได้ด้วยคำสั่งเดียว บนเครื่องเดียว โดยไม่ต้องพึ่งพาบริการคลาวด์ภายนอก

## ทำอะไรได้แล้ว

ทุกงานด้านล่างทำได้จากหน้าเว็บผู้ดูแล หรือด้วยคำสั่งเดียว ภาพถ่ายจากระบบรุ่น v1.4.0 จริง ใช้อุปกรณ์และข้อมูลตัวอย่าง และเปลี่ยนชื่อบัญชีในภาพแล้ว

### เพิ่มอุปกรณ์

ลงทะเบียนอุปกรณ์ เลือกวิธียืนยันตัวตน (server TLS ใช้รหัสผ่าน หรือ mutual TLS ใช้ใบรับรองของอุปกรณ์เอง) และดูอุปกรณ์ทั้งหมดในรายการเดียว คู่มือ: [การลงทะเบียนอุปกรณ์](docs/th/device-management.md#การลงทะเบียนอุปกรณ์)

![เพิ่มอุปกรณ์](docs/images/screenshots/screen-add-device.png)

![รายการอุปกรณ์](docs/images/screenshots/screen-devices.png)

### นำเข้าอุปกรณ์หลายตัวจากไฟล์ CSV

อัปโหลดไฟล์ ดูตัวอย่างก่อน แล้วจึงนำเข้า แถวที่ไม่ถูกสร้างจะบอกเหตุผล คู่มือ: [นำเข้าจาก CSV](docs/th/device-management.md#นำเข้าอุปกรณ์หลายตัวจากไฟล์-csv)

![นำเข้าจาก CSV](docs/images/screenshots/screen-csv-import.png)

### ดูข้อมูลสดจากอุปกรณ์

เปิดอุปกรณ์เพื่อดูค่าล่าสุดและกราฟ รับข้อมูลได้ทั้งทาง MQTT และ HTTPS คู่มือ: [แดชบอร์ด telemetry](docs/th/telemetry-dashboard.md)

![ข้อมูลสด](docs/images/screenshots/screen-telemetry.png)

### สั่งอุปกรณ์ และดูว่าใครสั่ง

อุปกรณ์ต้อง subscribe `device/<id>/commands/config` (โค้ดตัวอย่างในแท็บ Credentials ของ v1.4.0 ใช้ topic อื่น ให้ใช้ค่านี้แทน) ส่งคำสั่ง JSON สั้นๆ จากแท็บ **Command** ระบบแสดงห้ารายการล่าสุดพร้อมเวลาและผู้สั่ง และบันทึกทุกคำสั่งไว้ใน audit log คู่มือ: [การส่งคำสั่ง](docs/th/device-management.md#การส่งคำสั่งไปยังอุปกรณ์)

![ส่งคำสั่ง](docs/images/screenshots/screen-command.png)

### สถานะ Online และ Offline

อุปกรณ์แสดง Online ขณะต่ออยู่กับ broker ส่วนอุปกรณ์แบบ HTTPS แสดง Online เมื่อส่งข้อมูลมาภายใน 5 นาที ถ้าอุปกรณ์หลุดตอนที่ API ปิดอยู่ สถานะจะแก้เมื่ออุปกรณ์ต่อใหม่ หากต้องการให้แก้ทันทีที่ API เริ่มทำงาน ให้สร้าง API key บทบาท **Viewer** ในแดชบอร์ด EMQX (System → API Keys) ใส่ `EMQX_API_KEY` และ `EMQX_API_SECRET` ใน `.env` แล้วรัน `docker compose up -d api`

### ต่อ TESAIoT Dev Kit

ต้องใช้เฟิร์มแวร์ MicroPython ของ Dev Kit **2.8.9 ขึ้นไป** ([หน้าดาวน์โหลด](https://github.com/tesaiot/tesaiot-pse84-devkit-sdk/releases))

1. ใบรับรองของเซิร์ฟเวอร์ต้องออกให้ที่อยู่ที่บอร์ดเรียก บนเครื่องที่ติดตั้งแล้ว ตั้งครั้งเดียวด้วย `make set-domain DOMAIN=<ชื่อหรือ IP>` แล้ว `make init-pki`
2. เพิ่มอุปกรณ์ ตั้งรหัสผ่านด้วยปุ่ม **Reset Password** และนำไฟล์ `ca-root.pem` จากชุด Server-TLS ของอุปกรณ์นั้น
3. ต่อบอร์ดเข้า Wi-Fi แล้วรัน

```python
import json, time, mqtt        # ต่อ Wi-Fi ก่อน

CA = """-----BEGIN CERTIFICATE-----
วางเนื้อหา ca-root.pem ตรงนี้
-----END CERTIFICATE-----
"""
DEVICE_ID = "devkit-1"
PASSWORD = "รหัสผ่านของอุปกรณ์"
HOST = "ชื่อหรือ IP ที่ตั้งไว้ข้างบน"

if not mqtt.connect(HOST, 8884, client_id=DEVICE_ID, username=DEVICE_ID,
                    password=PASSWORD, tls=True, ca=CA, timeout_ms=8000):
    raise SystemExit("ต่อไม่ได้: อ่านบรรทัด [MQTT] ด้านบน")

mqtt.subscribe("device/%s/commands/config" % DEVICE_ID, 1)
mqtt.publish("device/%s/telemetry" % DEVICE_ID, json.dumps({"temperature": 25.4}), qos=1)

while mqtt.is_connected():
    message = mqtt.get_message()
    if message:
        print("command:", message[1])
    time.sleep_ms(100)
```

`timeout_ms` คือเวลาของการต่อทั้งคำสั่ง ให้ใช้ 5000 ขึ้นไป บอร์ดตรวจผู้ออกใบรับรองและชื่อหรือ IP ของเซิร์ฟเวอร์ แต่ **ยังไม่ตรวจวันหมดอายุ**

### จัดการใบรับรอง

ทุกการติดตั้งมี CA ส่วนตัวสองชั้นของตัวเองใน Vault ออก ต่ออายุ และเพิกถอนใบรับรองรายอุปกรณ์ได้ และดาวน์โหลดชุด CA ที่บอร์ดต้องใช้ คู่มือ: [วงจรชีวิตใบรับรอง](docs/th/certificate-lifecycle.md), [TLS และ mTLS](docs/th/security-tls-mtls.md)

![ภาพรวมใบรับรอง](docs/images/screenshots/screen-certificates.png)

![ใบรับรองของอุปกรณ์](docs/images/screenshots/screen-device-certificate.png)

![ดาวน์โหลดชุด CA](docs/images/screenshots/screen-ca-download.png)

### เชื่อมกับระบบอื่น

สร้าง API key โดยให้สิทธิ์เท่าที่จำเป็น แล้วอ่านข้อมูลจากโปรแกรมของคุณเอง API key สั่งอุปกรณ์ไม่ได้ คู่มือ: [API Gateway](docs/th/api-gateway-apisix.md)

![API key](docs/images/screenshots/screen-api-keys.png)

### สำรองและกู้คืนข้อมูล

คำสั่งเดียวได้ไฟล์สำรองหนึ่งไฟล์ อีกคำสั่งกู้คืนกลับ ได้ทั้งเครื่องเดิมและเครื่องใหม่ ทำบนเครื่องแม่ข่าย จึงไม่มีหน้าจอ คู่มือ: [สำรองและกู้คืน](docs/th/backup-restore.md)

```console
$ make backup
...
[ok] Backup written: backups/tesaiot-community-edition-20261219-163258.tar.gz
[!] This archive contains SECRETS (.env, keys, the whole Vault CA). Store it securely.
```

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

stack ประกอบด้วย 12 services ที่จัดการผ่าน Docker Compose:

| Service | อิมเมจ | บทบาท | พอร์ตที่เผยแพร่ |
|---|---|---|---|
| `vault` | hashicorp/vault:1.18.3 | PKI + secrets engine | 8200 |
| `vault-agent` | hashicorp/vault:1.18.3 | render/ต่ออายุใบรับรองอัตโนมัติ | — |
| `mongodb` | mongo:8.0.40 | ทะเบียนผู้ใช้/อุปกรณ์/ใบรับรอง | — (ภายใน) |
| `timescaledb` | timescale/timescaledb:2.17.2-pg14 | telemetry time-series | — (ภายใน) |
| `redis` | redis:7.4.12-alpine | cache + rate-limit | — (ภายใน) |
| `api` | tesa-api | API หลัก (Flask + FastAPI) | 5566 |
| `admin-ui` | tesa-admin-ui | React SPA (nginx) | — (ภายใน) |
| `emqx` | emqx/emqx:5.10.6 | MQTT broker | 1883, 8883, 8083, 18083 |
| `mqtt-edge` | nginx:1.30.9-alpine | รับ TLS ของ MQTT แล้วส่งต่อให้ EMQX | 8884, 8084 |
| `mqtt-bridge` | tesa-mqtt-bridge | สะพาน telemetry EMQX → API | — |
| `nginx` | nginx:1.30.9-alpine | TLS termination + reverse proxy | 80, 443, 9444 |
| `apisix` | apache/apisix:3.11.0-debian | API gateway (standalone YAML, ปิด HTTP/2) | 9080, 9443, 9180 |

> APISIX ทำงานในโหมด standalone YAML จึง **ไม่ต้องใช้ etcd**

### การแลกกุญแจแบบผสม (X25519MLKEM768)

สี่พอร์ตรับการแลกกุญแจที่รวม X25519 กับ ML-KEM-768 ซึ่งเป็นมาตรฐานหลังยุคควอนตัม FIPS 203 ลูกข่ายที่ยังไม่รองรับต่อได้เหมือนเดิม ส่วนอีกสองพอร์ต ใบรับรอง และลายเซ็น ยังเป็นแบบเดิม รายละเอียดและคำสั่งตรวจอยู่ใน [security-tls-mtls.md](docs/th/security-tls-mtls.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/diagrams/hybrid-key-exchange.th.dark.png">
  <img alt="การแลกกุญแจแบบผสม: พอร์ต 443, 9444, 8884 และ 8084 รับ X25519MLKEM768 ส่วน 8883 และ 9443 ใช้แบบเดิม" src="docs/images/diagrams/hybrid-key-exchange.th.light.png">
</picture>

## มีอะไรใหม่ใน v1.5.8

อัปเกรดด้วย `make upgrade` ([คู่มืออัปเกรด](docs/th/upgrade.md))

- อุปกรณ์ที่เก็บค่าไว้ตอนออฟไลน์ขอใบรับผ่าน MQTT ได้ ค่าแต่ละค่าถูกเก็บครั้งเดียว
  ([วิธีใช้](docs/th/device-management.md))

รายละเอียดทั้งหมดอยู่ใน [`CHANGELOG.md`](CHANGELOG.md#158---2026-12-29)

## มีอะไรใหม่ใน v1.5.7

รุ่นนี้เป็น hardening อัปเกรดด้วย `make upgrade` ([คู่มืออัปเกรด](docs/th/upgrade.md))

- ค่าที่ส่งให้ id ที่ไม่ได้ลงทะเบียนเป็นอุปกรณ์จะไม่ถูกเก็บ

รายละเอียดทั้งหมดอยู่ใน [`CHANGELOG.md`](CHANGELOG.md#157---2026-12-23)

## มีอะไรใหม่ใน v1.5.6

รุ่นนี้เป็น hardening อัปเกรดด้วย `make upgrade` ([คู่มืออัปเกรด](docs/th/upgrade.md))

- ข้อมูลและคำขออื่นที่ส่งแทนอุปกรณ์เป็นไปตามสถานะของอุปกรณ์ตัวนั้น

รายละเอียดทั้งหมดอยู่ใน [`CHANGELOG.md`](CHANGELOG.md#156---2026-12-23)

## มีอะไรใหม่ใน v1.5.5

สถานะ Online และ Offline ตามการเชื่อมต่อจริงของอุปกรณ์แล้ว และปรับการยืนยันตัวของอุปกรณ์ให้รัดกุมขึ้น อัปเกรดด้วย `make upgrade` ([คู่มืออัปเกรด](docs/th/upgrade.md))

- อุปกรณ์ที่หลุดการเชื่อมต่อจะแสดง Offline ส่วนอุปกรณ์ที่ส่งทาง HTTPS จะแสดง Online ต่ออีกห้านาทีหลังจากได้ยินครั้งล่าสุด
- อุปกรณ์ที่ส่งข้อมูลทาง HTTPS ต้องมีสถานะ Active

รายละเอียดทั้งหมดอยู่ใน [`CHANGELOG.md`](CHANGELOG.md#155---2026-12-23)

## มีอะไรใหม่ใน v1.5.4

รุ่นนี้เป็น hardening อัปเกรดด้วย `make upgrade` ([คู่มืออัปเกรด](docs/th/upgrade.md))

- bundle ของอุปกรณ์จะใส่รหัสผ่านหรือ API key เฉพาะเมื่อนโยบายใบรับรองอนุญาต (Certificate Management, Settings ค่าเริ่มต้นคือปิด)
- สวิตช์ "Include" หลัง Add Device แสดงตามนโยบายนั้น

รายละเอียดทั้งหมดอยู่ใน [`CHANGELOG.md`](CHANGELOG.md#154---2026-12-23)

## มีอะไรใหม่ใน v1.5.3

รุ่นนี้เป็น security fix และ hardening แนะนำให้อัปเกรดทุกเครื่องด้วย `make upgrade` (บน 1.5.2 หรือเก่ากว่า `make update` จะไม่แสดงรายชื่ออุปกรณ์) อ่านหัวข้อ "จาก 1.5.2 หรือเก่ากว่า" ใน[คู่มืออัปเกรด](docs/th/upgrade.md) ก่อนเริ่ม

- การจำกัด sign-in นับเฉพาะครั้งที่รหัสผิด หลายคนที่ใช้ IP เดียวกันจึงเข้าสู่ระบบได้
- เพิ่มอุปกรณ์ใน console บนเครื่องติดตั้งใหม่ได้
- ชุดไฟล์ HTTPS + mTLS และปุ่ม "Download All" ได้ไฟล์ใบรับรองและกุญแจที่ใช้งานได้

รายละเอียดทั้งหมดอยู่ใน [`CHANGELOG.md`](CHANGELOG.md#153---2026-12-23)

## มีอะไรใหม่ใน v1.5.2

MQTT bridge ไม่ต้องเข้าสู่ระบบ API ใหม่ทุกครั้งที่เริ่มทำงานอีกแล้ว มันเข้าสู่ระบบครั้งเดียวแล้วเก็บไว้ใน volume เล็ก ๆ ของตัวเอง (`mqtt-bridge-state`) จึงรีสตาร์ทติดกันหลายครั้งก็ไม่ถูกล็อกไม่ให้เข้าสู่ระบบ ไม่ต้องตั้งค่าอะไรและไม่มีข้อมูลต้องย้าย อัปเกรดจาก 1.5.1 ให้รัน `make update` แล้วตามด้วย `make upgrade` ([คู่มืออัปเกรด](docs/th/upgrade.md))

![ภาพจากวิดีโอ: BENTO Scene ส่งค่าที่อ่านได้เข้า TESAIoT CE](docs/images/video/whatsnew-152-scene-sends-readings.png)

วิดีโอ (ภาษาไทย มีคำบรรยาย): [ติดตั้ง TESAIoT Platform CE แล้วให้ BENTO Scene ส่งข้อมูลเข้าไป](https://www.youtube.com/watch?v=Y2iPEaKX87E) ภาพนี้แสดง BENTO Scene ส่งค่าที่อ่านได้เข้า CE ของคุณ ซึ่งเป็นเส้นทางที่ bridge พาเข้าสู่แพลตฟอร์ม

รายละเอียดทั้งหมดอยู่ใน [`CHANGELOG.md`](CHANGELOG.md#152---2026-12-22)

## มีอะไรใหม่ใน v1.5.1

broker กับฐานข้อมูลสองตัวได้แพตช์รุ่นใหม่ ชื่อ broker คงที่ และข้อความ retained เก็บลงดิสก์ อ่านหัวข้อ "จาก 1.5.0 หรือเก่ากว่า" ใน[คู่มืออัปเกรด](docs/th/upgrade.md) ก่อนเริ่ม

- **broker ไม่เริ่มต้นแบบว่างเปล่าอีกเมื่อคอนเทนเนอร์ได้ที่อยู่ใหม่** EMQX เคยตั้งชื่อตัวเองตามที่อยู่และเก็บข้อมูลไว้ใต้ชื่อนั้น ตอนนี้ชื่อคงที่แล้ว และ `make upgrade` คัดลอกข้อมูลของระบบที่ติดตั้งไว้แล้วให้หนึ่งครั้ง
- **ข้อความ retained ไม่กลายเป็นค่าที่อ่านได้ใหม่ทุกครั้งที่ bridge เริ่มทำงานอีก** ข้อความ retained ยังถูกเก็บลงดิสก์ด้วย จึงรอดเมื่อ broker รีสตาร์ท
- EMQX 5.10.6, Redis 7.4.12 และ MongoDB 8.0.40

![ภาพจากวิดีโอ: ค่าที่อ่านได้เข้ามาในหน้าผู้ดูแล](docs/images/video/whatsnew-151-readings-arrive.png)

วิดีโอ (ภาษาไทย มีคำบรรยาย): [ติดตั้ง TESAIoT Platform CE แล้วให้ BENTO Scene ส่งข้อมูลเข้าไป](https://www.youtube.com/watch?v=Y2iPEaKX87E) ภาพนี้แสดงค่าดิบของอุปกรณ์ในหน้าผู้ดูแล ขณะที่เข้ามาผ่าน bridge

รายละเอียดทั้งหมดอยู่ใน [`CHANGELOG.md`](CHANGELOG.md#151---2026-12-22)

## มีอะไรใหม่ใน v1.5.0

ไม่มีการย้ายข้อมูล อ่านหัวข้อ "จาก 1.4.4 หรือเก่ากว่า" ใน[คู่มืออัปเกรด](docs/th/upgrade.md) ก่อนเริ่ม: อุปกรณ์ MQTT ทุกตัวจะหลุดระหว่างอัปเกรด

- **การแลกกุญแจแบบผสม (X25519MLKEM768)** รับที่พอร์ต 443, 9444, 8884 และ 8084 ลูกข่ายที่ยังไม่รองรับต่อได้เหมือนเดิม พอร์ต 8883 และ 9443 ยังเป็นแบบเดิม และใบรับรองยังเป็น RSA หรือ ECDSA ตรวจว่าระบบที่ติดตั้งรับอะไรได้ด้วย `scripts/pqc-check.sh`
- **พอร์ต 8884 และ 8084 ย้ายไปอยู่หลังคอนเทนเนอร์ใหม่ `tesa-mqtt-edge`** หน้า EMQX พอร์ตและใบรับรองเหมือนเดิม
- **`make update` และ `make upgrade`** คำสั่งแรกบอกว่ามีรุ่นใหม่ไหมและมีอะไรเปลี่ยน คำสั่งที่สองสำรองข้อมูล อัปเกรด และถอยกลับเองถ้าจบแบบระบบไม่พร้อม

การแลกกุญแจแบบผสมรวม X25519 กับ ML-KEM-768 (FIPS 203) ใช้กับการแลกกุญแจเท่านั้น: ใบรับรองและลายเซ็นยังเป็น RSA หรือ ECDSA และอีกสองพอร์ตใช้การแลกกุญแจแบบเดิม ลูกข่ายที่ส่ง key share แบบผสมอย่างเดียวต้องใช้อีกหนึ่งรอบ (HelloRetryRequest) เมื่อต่อกับเซิร์ฟเวอร์ที่ไม่รองรับ ลูกข่ายที่ส่ง key share ทั้งสองแบบ เช่น OpenSSL 3.5 ที่ตั้งค่าเริ่มต้น ต่อได้ในรอบเดียว (วัดด้วย OpenSSL 3.5.10)

![ภาพจากวิดีโอ: พอร์ตที่รับการแลกกุญแจแบบผสมและพอร์ตที่ยังไม่รับ](docs/images/video/whatsnew-150-hybrid-ports.png)

วิดีโอ (ภาษาไทย มีคำบรรยาย): [PQC ใน TESAIoT CE 1.5.0: แลกกุญแจแบบผสม X25519MLKEM768](https://www.youtube.com/watch?v=qSOQDefq2Ig) ตรวจว่าระบบที่ติดตั้งรับอะไรได้ด้วย `scripts/pqc-check.sh`

รายละเอียดทั้งหมดอยู่ใน [`CHANGELOG.md`](CHANGELOG.md#150---2026-12-20)

## ใช้กับ TESAIoT Dev Kit และ BENTO Scene

TESAIoT Dev Kit (MicroPython 2.8.9 ขึ้นไป) ส่งค่าที่อ่านได้เข้า CE ของคุณผ่าน MQTT แบบ TLS ที่พอร์ต 8884 โปรแกรมต้องการค่าสี่ตัว: ที่อยู่ broker, device id, รหัสผ่านอุปกรณ์ และ Root CA ของ CE ของคุณเอง BENTO Scene จับคู่กับ CE ตัวเดียวกันได้

เฟิร์มแวร์ Dev Kit 2.9.3 ขึ้นไปใช้การแลกกุญแจแบบผสม (X25519MLKEM768) กับ CE 1.5.x: จากที่เราวัด เซิร์ฟเวอร์เลือกกลุ่มแบบผสม และ client share ของบอร์ดมีขนาด 1,216 ไบต์ ในการเชื่อมต่อ 10 จาก 10 ครั้ง บอร์ดส่ง key share แบบผสมอย่างเดียว ถ้าต่อกับเซิร์ฟเวอร์ TLS 1.3 ที่ไม่รองรับ จะต้องใช้อีกหนึ่งรอบ (HelloRetryRequest) บอร์ดเข้าสู่ระบบด้วยชื่อผู้ใช้และรหัสผ่านจากการจับคู่ ส่งภายใน TLS 1.3 ส่วนใบรับรองฝั่งลูกข่ายยังไม่ได้วัด วิดีโอ Dev Kit ด้านล่างถ่ายด้วยเฟิร์มแวร์รุ่นก่อนและแสดงการแลกกุญแจแบบเดิม

![ภาพจากวิดีโอ: ค่าสี่ตัวที่ต้องแก้ในโปรแกรม Dev Kit เพื่อต่อ CE ของคุณที่พอร์ต 8884](docs/images/video/devkit-mqtt-tls-8884.png)

วิดีโอ (ภาษาไทย มีคำบรรยาย):

- [ต่อ TESAIoT Dev Kit ผ่าน TLS: BENTO Scene และ TESAIoT CE](https://www.youtube.com/watch?v=3_Kh-zNF5TY)
- [ติดตั้ง TESAIoT Platform CE แล้วให้ BENTO Scene ส่งข้อมูลเข้าไป](https://www.youtube.com/watch?v=Y2iPEaKX87E)
- [ดึงค่าจาก TESAIoT CE ไปใช้ในแอปอื่น: หน้าเว็บ, React, Node-RED, n8n](https://www.youtube.com/watch?v=VpVw6W21ek0)
- [reTerminal ต่อ BENTO Scene และ TESAIoT CE ด้วยกุญแจแบบผสม X25519MLKEM768](https://www.youtube.com/watch?v=nzazf0qYKm0)
- [mosquitto, Node-RED และ Python แลกกุญแจแบบผสมกับ BENTO Scene และ TESAIoT CE](https://www.youtube.com/watch?v=MmWRVF4NCLk)

## มีอะไรใหม่ใน v1.4.4

แก้ปัญหาค่าจากอุปกรณ์ตกหล่น ไม่มีการย้ายข้อมูล อ่านหัวข้อ "จาก 1.4.3" ใน[คู่มืออัปเกรด](docs/th/upgrade.md) ก่อนเริ่ม: ต้องรัน `make secrets` ก่อน `make up`

- **ค่าไม่ถูกทิ้งแล้ว** ทั้งตอนที่ค่าเข้ามาเร็วกว่าที่ MQTT bridge ส่งต่อทีละค่าได้ ตอนที่ API ใช้ไม่ได้ และตอนที่ bridge รีสตาร์ต bridge เก็บเป็นชุด และตอบรับข้อความหลังจากเก็บแล้วเท่านั้น
- **ใช้กับข้อความ QoS 1** ข้อจำกัดดูใน[คู่มือ MQTT](docs/th/mqtt-emqx.md)

รายละเอียดทั้งหมดอยู่ใน [`CHANGELOG.md`](CHANGELOG.md#144---2026-12-20)

## มีอะไรใหม่ใน v1.4.3

แก้จุดที่ทำให้ค่าจากอุปกรณ์หายได้ ไม่มีการย้ายข้อมูล และไม่มีขั้นอัปเกรดเพิ่ม

- **ค่าที่เข้ามาพร้อมกันทันทีหลัง API เริ่มทำงาน** ถูกเก็บลง TimescaleDB ครบ
- **MQTT bridge ต่อกลับภายในราว 2 วินาที** หลัง broker กลับมา (เดิมนานได้ถึง 30 วินาที) ค่าจึงตกหล่นน้อยลงหลังรีสตาร์ต
- **เพิ่มอุปกรณ์ด้วย ID ที่มีอยู่แล้ว** ตอบ `409` ไม่ใช่ `500`
- **อัปเดต nginx เป็น 1.30.9** ดึงด้วย `make pull`

รายละเอียดทั้งหมดอยู่ใน [`CHANGELOG.md`](CHANGELOG.md#143---2026-12-20)

## มีอะไรใหม่ใน v1.4.2

รุ่นแก้ปัญหา ไม่มีการย้ายข้อมูล อ่านหัวข้อ "จาก 1.4.1" ใน[คู่มืออัปเกรด](docs/th/upgrade.md) ก่อนเริ่ม

- **คีย์รุ่นเก่า:** หน้า **API Keys** แสดงคีย์ที่รุ่นก่อนเก็บไว้ให้ผู้ดูแลเห็น และเพิกถอนได้
- **เอา `/api/v1/api-keys` ออก** เพราะใช้งานไม่ได้มาแต่เดิม ให้ใช้ API key ขององค์กร
- **Last Seen และเวลาอื่นที่บันทึกตอนอุปกรณ์เชื่อมต่อหรือส่งค่า เก็บเป็น UTC** จึงไม่เร็วเกินจริงตามเขตเวลาของเครื่องอีก
- **อัปเกรดจาก 1.4.0 แล้วอิมเมจได้เลขรุ่นตรงกับที่ checkout:** `make secrets` ปิด `BUILD_TAG=latest` ที่ค้างใน `.env`

รายละเอียดทั้งหมดอยู่ใน [`CHANGELOG.md`](CHANGELOG.md#142---2026-12-20)

## มีอะไรใหม่ใน v1.4.1

**ควรอัปเดต** รุ่นนี้ตรวจสิทธิ์เข้มขึ้นทั้ง API ไม่มีการย้ายข้อมูล อัปเกรดจาก v1.4.0 ให้ checkout `v1.4.1` แล้วรัน `make backup` `make secrets` `make build` (หรือ `make pull`) `make up` และขั้น init โดยอ่านหัวข้อ "จาก 1.4.0" ใน[คู่มืออัปเกรด](docs/th/upgrade.md) ก่อน

- **ตรวจสิทธิ์ตามองค์กรและบทบาท** ในเส้นทางมากขึ้น บทบาทที่ดูได้อย่างเดียวแก้ข้อมูลไม่ได้
- **การตั้งค่าใบรับรอง** มีผลเมื่อผู้ดูแลกด *Save and enforce*
- **บัญชีที่เชิญทางอีเมลและบัญชีที่สร้างตอนติดตั้ง** รีเซ็ตและเปลี่ยนรหัสผ่านได้ และ *ลืมรหัสผ่าน* ใช้งานได้
- **หน้า dashboard และหน้าใบรับรองแสดงเฉพาะตัวเลขที่วัดได้จริง** ถ้าไม่มีข้อมูลขึ้น "-"

รายละเอียดทั้งหมดอยู่ใน [`CHANGELOG.md`](CHANGELOG.md#141---2026-12-20)

## มีอะไรใหม่ใน v1.4.0

ไม่มีการย้ายข้อมูล อัปเกรดจาก v1.3.9 ให้ checkout `v1.4.0` **ก่อน** แล้วจึงรัน `make backup` (การสำรองข้อมูลของ v1.3.9 ใช้ไม่ได้) `make secrets` `make build` (หรือ `make pull` ถ้าใช้อิมเมจสำเร็จรูป) `make up` และขั้น init ([คู่มืออัปเกรด](docs/th/upgrade.md))

- **สั่งอุปกรณ์ได้** จากแท็บ **Command** ใหม่ในหน้าอุปกรณ์ หรือ `POST /api/v1/devices/<id>/commands/config` พร้อมรายการคำสั่งล่าสุดว่าใครสั่ง
- **สำรองและกู้คืนข้อมูลใช้ได้แล้ว** ถ้าล้มจะแจ้งว่าล้ม ขั้นตอนกู้บนเครื่องใหม่เปลี่ยน ([สำรองและกู้คืน](docs/th/backup-restore.md))
- **ชุดดาวน์โหลด Server-TLS มี `ca-root.pem`** คือ Root CA ใบเดียว สำหรับบอร์ดที่รับใบรับรองได้ใบเดียว
- **นำเข้าอุปกรณ์จาก CSV ได้อีกครั้ง** และบอกว่าแถวไหนไม่ถูกสร้าง เพราะอะไร
- **ข้อความเด้งของหน้าเว็บกลับมาแสดง**
- **telemetry ที่ส่งมาโดยไม่มีเวลา ถูกเก็บเป็น UTC**
- **เปิดเครื่องใหม่แล้ว telemetry ไม่หายไปราว 15 นาทีอีก**
- **`make set-domain` ด้วยที่อยู่ IP** ออกใบรับรองที่เครื่องลูกข่ายรับ
- **สิทธิ์อ่านบันทึกเข้มขึ้น** ตามองค์กรและบทบาท

รายละเอียดทั้งหมดอยู่ใน [`CHANGELOG.md`](CHANGELOG.md#140---2026-12-19) และ[หน้ารุ่น v1.4.0](https://github.com/tesaiot/tesaiot-community-edition/releases/tag/v1.4.0)

## รองรับอะไร

ระบุว่า "ทดสอบแล้ว" เฉพาะสิ่งที่รันจริง หมายถึงรันกับ v1.4.0 ยกเว้นแถวที่บอกเป็นอย่างอื่น

| บอร์ดและโปรแกรมฝั่งอุปกรณ์ | สถานะ |
|---|---|
| TESAIoT Dev Kit ด้วย MicroPython | ต่อแบบ TLS ที่พอร์ต 8884 ด้วยชื่อผู้ใช้และรหัสผ่าน ต้องใช้เฟิร์มแวร์ **2.8.9 ขึ้นไป** ([วิธีต่อ](#ต่อ-tesaiot-dev-kit)) ทดสอบส่งข้อมูลและรับคำสั่งด้วยรุ่นทดสอบของ 2.8.9 ก่อนปล่อย ตั้งแต่เฟิร์มแวร์ **2.9.3** ใช้การแลกกุญแจแบบผสม X25519MLKEM768 (กลุ่ม 0x11ec) กับ CE 1.5.x ต่อสำเร็จและได้รับ ack 10 จาก 10 ครั้ง ยังไม่ตรวจวันหมดอายุใบรับรอง |
| TESAIoT Eva Kit ด้วย MicroPython | ต้องใช้เฟิร์มแวร์ **1.14.3 ขึ้นไป** ใช้การแลกกุญแจแบบผสม X25519MLKEM768 (กลุ่ม 0x11ec) ทดสอบกับ CE 1.5.0: ต่อสำเร็จและได้รับ ack 10 จาก 10 ครั้ง ไม่มี HelloRetryRequest |
| ESP32 ([ตัวอย่าง](examples/embedded-devices/esp32-servertls)) | เคยตรวจ topic และข้อมูลด้วยโปรแกรมจำลองบนคอมพิวเตอร์ในรุ่นก่อน ยังไม่ได้รันบนบอร์ด ESP32 |
| Raspberry Pi ([ตัวอย่าง Python](examples/embedded-devices/rpi-servertls)) | โปรแกรมตัวอย่างเคยตรวจแล้วในรุ่นก่อน ยังไม่ทดสอบบน Raspberry Pi กับ v1.4.0 |

| การเชื่อมต่อ | พอร์ต | สถานะ |
|---|---|---|
| หน้าเว็บผู้ดูแลและ REST API ผ่าน HTTPS | 443 | ทดสอบแล้ว |
| MQTT ผ่าน TLS (ชื่อผู้ใช้และรหัสผ่าน) | 8884 | ทดสอบแล้ว |
| MQTT แบบ mutual TLS (ใบรับรองอุปกรณ์ พร้อม device id และ API key) | 8883 | ทดสอบแล้ว |
| MQTT ผ่าน WebSocket แบบเข้ารหัส | 8084 | ทดสอบแล้ว |
| การแลกกุญแจแบบผสม X25519MLKEM768 ([รายละเอียด](docs/th/security-tls-mtls.md)) | 443, 9444, 8884, 8084 | ทดสอบกับลูกข่าย OpenSSL 3.5 บน 1.5.0 แล้ว |
| ส่ง telemetry ผ่าน HTTPS ด้วยใบรับรองอุปกรณ์ | 9444 | ทดสอบแล้ว |
| WebSocket ไม่เข้ารหัส และ MQTT ธรรมดา (ใช้ในเครื่อง) | 8083, 1883 | ยังไม่ทดสอบกับ v1.4.0 |

| ใบรับรอง | |
|---|---|
| CA ส่วนตัว | สองชั้น (root และ intermediate) ใน HashiCorp Vault สร้างใหม่ทุกการติดตั้ง |
| ใบรับรองอุปกรณ์ | ECC P-256 ทดสอบแล้ว |
| บอร์ดที่รับ CA ได้ใบเดียว | ใช้ `ca-root.pem` ในชุด Server-TLS |

| การติดตั้ง | สถานะ |
|---|---|
| Linux x86-64 (Debian 12) ด้วยอิมเมจสำเร็จรูป (`make install PREBUILT=1`) | ทดสอบแล้ว |
| Linux x86-64 แบบ build จากซอร์ส (`make install`) | ทดสอบแล้ว |
| อัปเกรดจาก v1.3.9 | ทดสอบแล้ว |
| macOS หรือ Windows ด้วย Docker Desktop และ ARM64 | ยังไม่ทดสอบกับ v1.4.0 (อิมเมจ build ไว้ทั้ง amd64 และ arm64) |

## พัฒนามาอย่างไร

17 รุ่น ระหว่าง 12 มิถุนายน ถึง 19 ธันวาคม 2026 ดูรายละเอียดได้ที่[หน้า release บน GitHub](https://github.com/tesaiot/tesaiot-community-edition/releases)

| รุ่น | วันที่ | สิ่งที่ได้ |
|---|---|---|
| v1.0.0 | 12 มิ.ย. 2026 | รุ่นแรก: ผู้ใช้ อุปกรณ์ server TLS และ mutual TLS, Vault PKI, EMQX, APISIX, แดชบอร์ด telemetry |
| v1.1.0 ถึง v1.1.8 | 21 มิ.ย. 2026 | API key ขององค์กร, `make smoke`, เก็บ telemetry ใน TimescaleDB, ออกใบรับรองอุปกรณ์ได้อีกครั้ง, อิมเมจสำเร็จรูปหลายสถาปัตยกรรม, ประกาศหลักการโอเพนซอร์ส, แก้หน้าแดชบอร์ด |
| v1.2.0 | 2 ก.ค. 2026 | ตัวช่วยตั้งค่าครั้งแรกผ่านเบราว์เซอร์ |
| v1.2.1 | 2 ก.ค. 2026 | เพิ่มความปลอดภัย |
| v1.3.0 | 9 ก.ค. 2026 | ชุดตัวอย่างที่ตรวจกับระบบจริง |
| v1.3.7 | 6 ก.ย. 2026 | ตัวตนในใบรับรองและการจัดการ session, ตัวอย่างที่รันได้ |
| v1.3.8 | 19 พ.ย. 2026 | แก้ API key และสิทธิ์อ่านรายการอุปกรณ์, ช่องโหว่ nginx, เคลียร์ประกาศช่องโหว่ของไลบรารี |
| v1.3.9 | 17 ธ.ค. 2026 | สายใบรับรองของเซิร์ฟเวอร์, ติดตั้งด้วยผู้ใช้ Linux ที่ไม่ใช่ root, OTP ทางอีเมล |
| v1.4.0 | 19 ธ.ค. 2026 | สั่งอุปกรณ์ได้, สำรองและกู้คืนใช้ได้, นำเข้า CSV ใช้ได้อีกครั้ง |
| v1.4.1 | 20 ธ.ค. 2026 | ตรวจสิทธิ์เข้มขึ้น, แก้การรีเซ็ตรหัสผ่าน |
| v1.4.2 | 20 ธ.ค. 2026 | เห็นและเพิกถอน API key รุ่นเก่าได้, เวลาของอุปกรณ์เก็บเป็น UTC |
| v1.4.3 | 20 ธ.ค. 2026 | ค่าตกหล่นน้อยลงหลังรีสตาร์ต |
| v1.4.4 | 20 ธ.ค. 2026 | ค่าถูกเก็บไว้จนกว่าจะบันทึกสำเร็จ |
| v1.5.0 | 20 ธ.ค. 2026 | แลกกุญแจแบบผสมสี่พอร์ต, `make upgrade` |
| v1.5.1 | 22 ธ.ค. 2026 | EMQX 5.10.6, Redis 7.4.12, MongoDB 8.0.40, ชื่อโหนด EMQX คงที่, ข้อความ retained เก็บลงดิสก์ |
| v1.5.2 | 22 ธ.ค. 2026 | bridge ของ MQTT เก็บการเข้าสู่ระบบไว้ใช้ต่อเมื่อรีสตาร์ท |
| v1.5.3 | 23 ธ.ค. 2026 | security fix และ hardening อ่านคู่มืออัปเกรดก่อน |
| v1.5.4 | 23 ธ.ค. 2026 | hardening: bundle ของอุปกรณ์ทำตามนโยบายใบรับรอง |
| v1.5.5 | 23 ธ.ค. 2026 | สถานะ Online/Offline ตามการเชื่อมต่อจริง และ hardening การยืนยันตัวของอุปกรณ์ |
| v1.5.6 | 23 ธ.ค. 2026 | hardening การรับข้อมูลของอุปกรณ์ |
| v1.5.7 | 23 ธ.ค. 2026 | เก็บค่าเฉพาะของอุปกรณ์ที่ลงทะเบียน |
| v1.5.8 | 29 ธ.ค. 2026 | ใบรับข้อมูลสำหรับค่าที่อุปกรณ์เก็บไว้ตอนออฟไลน์ |

## เริ่มต้นอย่างรวดเร็ว

ต้องมี Docker Engine + Docker Compose v2, `openssl`, `python3`, `curl` (บน Linux ที่ไม่ได้ติดตั้งด้วย root ต้องมี `acl` ด้วย) รันได้ทั้งบน
Linux และบน **Docker Desktop** (macOS ทั้ง Intel และ Apple Silicon รวมถึง Windows/WSL 2)
อิมเมจทั้งหมดเป็น multi-arch

```bash
git clone https://github.com/tesaiot/tesaiot-community-edition.git
cd tesaiot-community-edition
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
make health      # ตารางสถานะ 12 services
make smoke       # ทดสอบ end-to-end (login → device → telemetry → MQTT → gateway)
```

อ่านรายละเอียดทั้งหมดได้ใน [`docs/th/installation.md`](docs/th/installation.md) และ
[`docs/th/verification.md`](docs/th/verification.md)

## การอัปเกรด

```bash
make update     # มีรุ่นใหม่ไหม แสดงสิ่งที่เปลี่ยน ไม่แก้อะไร
make upgrade    # สำรอง อัปเกรด และตรวจ ถ้าไม่ผ่านกลับรุ่นเดิมเอง
```

ถ้าใช้ 1.4.4 หรือเก่ากว่า ซึ่งยังไม่มีคำสั่งนี้ ครั้งแรกให้ใช้บรรทัดใน[คู่มืออัปเกรด](docs/th/upgrade.md) ครั้งต่อไปใช้ `make upgrade`

## ภาพหน้าจอเพิ่มเติม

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

### Compliance
การประเมินตนเองเทียบกับ ETSI EN 303 645 และแนวทาง IoT สำหรับผู้บริโภคของ สกมช.:
สิ่งที่มีอยู่ในซอร์สของ Community Edition พร้อมตำแหน่งให้ตรวจ และสิ่งที่ยังไม่มี ไม่ใช่ใบรับรอง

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
