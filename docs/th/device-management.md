# การจัดการอุปกรณ์ / อัตลักษณ์

โมดูล Device / Identity Management ใช้ลงทะเบียน แสดงรายการ และจัดการอัตลักษณ์ของอุปกรณ์ IoT
ตลอดวงจรชีวิต รวมถึงการเชื่อมโยงใบรับรองและข้อมูลรับรองเข้ากับแต่ละอุปกรณ์

## ภาพรวม

โมดูลนี้อยู่ในโค้ด API ที่ `services/api/api/modules/device_management/` และ mount เข้ากับ
Flask monolith ผ่าน FastAPI ข้อมูลอุปกรณ์เก็บใน MongoDB

ทุกอุปกรณ์อยู่ในองค์กรเดียว (`DEFAULT_ORG_ID`) ตาม Community Edition

## วงจรชีวิตอุปกรณ์

```
ลงทะเบียน (register) -> provisioning (ออกใบรับรอง/credential) -> active
        -> ส่ง telemetry -> (เพิกถอน/ปลดระวาง) -> revoked / decommissioned
```

## การลงทะเบียนอุปกรณ์

จาก Admin UI:

1. login แล้วไปที่หน้า Devices
2. กด "Add Device" กรอกข้อมูล: ชื่ออุปกรณ์, ประเภท, โหมดยืนยันตัวตน (serverTLS หรือ mTLS) ฟอร์มไม่มีช่อง `device_id` ระบบกำหนดให้เอง ดูได้ที่ **Device ID** ในรายละเอียดของอุปกรณ์
3. ระบบสร้าง device identity และ (สำหรับ mTLS) ขอ Vault PKI ออกใบรับรองไคลเอนต์
4. รับข้อมูลสำหรับติดตั้งบนอุปกรณ์: ใบรับรอง + key + CA chain หรือ API key สำหรับ ingest ผ่าน HTTP

### นำเข้าอุปกรณ์หลายตัวจากไฟล์ CSV

ในหน้าเว็บ เปิด **Devices & Identity → Provisioning**

1. กด **Download CSV Template** เพื่อโหลดไฟล์ตัวอย่าง
2. กรอกแถวละหนึ่งอุปกรณ์ ต้องมี `device_id` `name` `type` และ `auth_mode` (`server_tls` หรือ `mtls`) ส่วน `trustm_uid` `location_name` `latitude` `longitude` `description` `manufacturer` `model` `network_type` และ `firmware_version` ใส่หรือไม่ใส่ก็ได้
3. อัปโหลดไฟล์ แล้วดูผลการตรวจและตัวอย่างแถว
4. กด **Import** แถวที่ไม่ถูกสร้างจะแสดงพร้อมเหตุผล

![นำเข้าจาก CSV](../images/screenshots/screen-csv-import.png)

## โหมดยืนยันตัวตนของอุปกรณ์

| โหมด | ใช้สำหรับ | credential |
|---|---|---|
| **serverTLS** | อุปกรณ์เชื่อม MQTT พอร์ต 8884 หรือ HTTP ingest | username/password (MQTT) หรือ API key (HTTP) |
| **mTLS** | อุปกรณ์เชื่อม MQTT พอร์ต 8883 ด้วยใบรับรองไคลเอนต์ | client cert + key จาก Vault PKI |

ดูรายละเอียดโหมดได้ที่ [security-tls-mtls.md](security-tls-mtls.md)

## ข้อมูลรับรองสำหรับ ingest ผ่าน HTTP

อุปกรณ์ที่ส่ง telemetry ผ่าน HTTPS ด้วย API key ให้ส่งไปที่ nginx พอร์ต `443` โดยใส่ key ใน header
`X-API-Key` หรือ query `?api_key=`:

```bash
curl --cacert ca-bundle.pem -X POST https://localhost/api/v1/telemetry \
  -H "X-API-Key: <device-api-key>" \
  -H "Content-Type: application/json" \
  -d '{"device_id":"<device-id>","data":{"temperature":25.4,"humidity":60}}'
```

body ต้องมีทั้ง `device_id` และ `data` และ `device_id` ต้องตรงกับอุปกรณ์เจ้าของ key
ส่วน APISIX gateway พอร์ต `9443` จะตอบ `401` ต่อ key ของอุปกรณ์ที่ path สำหรับส่ง telemetry

**ใช้ไฟล์ CA ไหน** พอร์ต `443`, `9443` และ `9444` ตรวจสอบด้วย CA ของเซิร์ฟเวอร์ คือไฟล์ `config/tls/ca-bundle.pem` บนเซิร์ฟเวอร์ (คัดลอกไปไว้ที่อุปกรณ์ในชื่อ `ca-bundle.pem`) ส่วน `ca-chain.pem` / `ca-root.pem` ในบันเดิลของอุปกรณ์ใช้กับ MQTT (`8883`/`8884`) เท่านั้น ใช้ตรวจสอบ HTTPS ไม่ได้ ถ้าเปลี่ยนใบรับรองของเซิร์ฟเวอร์แล้ว ให้ใช้ CA ที่ออกใบนั้น

API key ของอุปกรณ์ออกและตรวจสอบโดย API backend (`api_key_service.py`) — ไม่ได้ลงทะเบียนเป็น APISIX consumer ใน standalone YAML mode (ดู [api-gateway-apisix.md](api-gateway-apisix.md))

คีย์แบบเก่าที่รุ่นก่อนบันทึกไว้และไม่ใช่คีย์ระดับองค์กร ผู้ดูแลยกเลิกได้ในหน้า **API Keys**
([verification.md](verification.md) หัวข้อ 5)

## การส่ง telemetry ผ่าน MQTT

อุปกรณ์ publish telemetry ไปยัง topic ที่ EMQX การยืนยันตัวตนและ ACL ตรวจผ่าน webhook ของ API
(ดู [mqtt-emqx.md](mqtt-emqx.md)) telemetry bridge จะรับและ forward เข้า API เพื่อเก็บลง
TimescaleDB/MongoDB

### เวลาของข้อมูลแต่ละรายการ

อุปกรณ์ใส่เวลาของตัวเองในฟิลด์ `timestamp` ได้ ทั้งทาง MQTT และ HTTPS:

```json
{"temperature": 23.5, "timestamp": "2026-12-19T10:15:00+07:00"}
```

- ระบบใช้เวลานี้เมื่อเป็น ISO 8601 **ที่มี timezone** (`Z` หรือ `+07:00`) เก่าไม่เกิน 7 วัน และล้ำหน้าเวลาของเซิร์ฟเวอร์ไม่เกิน 5 นาที
- กรณีอื่น หรือไม่ส่งเวลามาเลย จะบันทึกด้วยเวลาที่ข้อมูลมาถึง บอร์ดที่นาฬิกาไม่ตรงจึงไม่ต้องส่งเวลา
- ทุกรายการเก็บ `received_at` และ `timestamp_source` (`device` หรือ `server`) ไว้ใน metadata ส่วน **Last seen** และ **Online** ใช้เวลาที่ข้อมูลมาถึง
- คำขอ HTTPS ที่ `timestamp` อ่านไม่ได้จะถูกปฏิเสธด้วย `400` เหมือนเดิม

ใน body ของ HTTPS ให้วาง `timestamp` ไว้ข้าง `data` ไม่ใช่ข้างใน

### ค่าที่อุปกรณ์เก็บไว้ตอนออฟไลน์ (MQTT)

อุปกรณ์ที่เก็บค่าไว้จนกว่าแพลตฟอร์มจะได้รับ ให้เพิ่ม `receipt`:

```json
{"temp": 41.2, "timestamp": "2026-12-27T09:15:00Z", "receipt": {"log": "a3f9c1", "seq": 1042}}
```

`log` ยาว 1-64 ตัวจาก `A-Z a-z 0-9 _ -` ส่วน `seq` เป็นจำนวนเต็ม 0 ถึง 2^53 ที่เพิ่มทีละ 1
`timestamp` ต้องมีเขตเวลา ล่วงหน้าไม่เกิน 5 นาที และเก่าไม่เกิน 7 วัน
อุปกรณ์ subscribe หัวข้อ `device/<id>/commands/telemetry_ack` (QoS 1)

| คำตอบ | ความหมาย |
|---|---|
| `{"log":"a3f9c1","stored":[1042]}` | เก็บแล้ว ลบออกจากอุปกรณ์ได้ |
| `{"log":"a3f9c1","refused":[1042],"why":"too_old"}` | ไม่รับ เหตุอื่นคือ `bad_time` และ `bad_data` |
| `{"log":null,"refused":[],"why":"bad_receipt"}` | `receipt` ผิดรูปแบบ ไม่ได้เก็บ |

ไม่มีคำตอบคือให้ส่งซ้ำ ค่าเดิม (อุปกรณ์, log, seq) ถูกเก็บครั้งเดียว ถ้ามีคำตอบที่โบรกเกอร์ปฏิเสธถาวร
คำตอบของอุปกรณ์อื่นอาจช้าได้ราว 3 นาที ข้อความที่ไม่มี `receipt` ทำงานเหมือนเดิม

## การจัดการใบรับรองของอุปกรณ์

- ออกใบรับรองตอนลงทะเบียน (สำหรับ mTLS)
- ต่ออายุ — vault-agent ดูแลใบรับรองเซิร์ฟเวอร์ ส่วนใบรับรองอุปกรณ์ออกใหม่ผ่าน API
- เพิกถอน — เพิกถอนผ่าน Admin UI/API ซึ่งจะเพิ่ม serial เข้า CRL ของ Vault PKI

ดูรายละเอียดที่ [certificate-lifecycle.md](certificate-lifecycle.md)

## การดู telemetry ของอุปกรณ์

หน้า Device Details ของแต่ละอุปกรณ์ฝังแดชบอร์ด telemetry ที่ดึงข้อมูลอนุกรมเวลาจาก TimescaleDB
มาแสดงเป็นกราฟ ดู [telemetry-dashboard.md](telemetry-dashboard.md)

## การส่งคำสั่งไปยังอุปกรณ์

อุปกรณ์ที่รอรับคำสั่งจะ subscribe topic `device/<id>/commands/config` ส่งได้จากหน้าอุปกรณ์ใน Admin UI (**Device Details → Command** เห็นเฉพาะผู้ใช้ที่มีสิทธิ์แก้ไขอุปกรณ์) หน้าเว็บตอบว่า **Sent** (ส่งแล้ว), **Not sent** (ไม่ได้ส่ง พร้อมเหตุผล) หรือ **Unconfirmed** (ไม่ยืนยัน) ซึ่งตรงกับ `202`, `502`/`503` และ `504` ด้านล่าง ใต้กล่องมีคำสั่งล่าสุด 5 รายการของอุปกรณ์นั้นจาก audit log (เวลา ผู้สั่ง คำสั่ง ผล) หรือส่งผ่าน API:

```bash
TOKEN=<access_token ของผู้ใช้ที่มีสิทธิ์แก้ไขอุปกรณ์>
curl -k -X POST https://localhost/api/v1/devices/sensor-01/commands/config \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"led":1}'
```

- เนื้อหาต้องเป็น JSON object ความหมายของแต่ละช่องขึ้นกับอุปกรณ์
- ยาวได้ไม่เกิน **255 ไบต์** เมื่อเขียนแบบกระชับ เพราะเฟิร์มแวร์ PSoC Edge ที่ปล่อยแล้วและ bridge ของ TESAIoT Scene รับได้เท่านี้
- สั่งได้เฉพาะผู้ใช้ที่เข้าสู่ระบบและมีสิทธิ์แก้ไขอุปกรณ์ และเฉพาะอุปกรณ์ในองค์กรตัวเอง คีย์ API สั่งไม่ได้

| คำตอบ | ความหมาย |
|-------|----------|
| `202` | ส่งแล้ว: broker รับข้อความแล้ว (QoS 1) |
| `502 COMMAND_NOT_SENT` | ไม่ได้ส่ง: ต่อ broker ไม่ได้ หรือ broker ปฏิเสธการเชื่อมต่อ |
| `504 COMMAND_UNCONFIRMED` | ส่งข้อความให้ broker แล้วแต่ไม่ได้รับคำยืนยัน อาจถึงหรือไม่ถึง ให้ดู telemetry ของอุปกรณ์ก่อนส่งซ้ำ |
| `503 AUDIT_UNAVAILABLE` | ไม่ได้ส่ง: เขียน audit log ไม่สำเร็จ |

- ส่งแล้วไม่ได้แปลว่าอุปกรณ์ทำตามแล้ว ข้อความไม่ถูก retain อุปกรณ์ที่ออฟไลน์จะไม่ได้รับ และช่องทางนี้ไม่มีคำตอบกลับจากอุปกรณ์ ให้ดูผลจาก telemetry
- ทุกคำสั่งมีบันทึกใน audit log ว่าใครส่ง เมื่อไร และส่งอะไร: `GET /api/v1/logs/audit?action=device.command` (เติม `resource_id=<device id>` เพื่อดูเฉพาะอุปกรณ์เดียว) คำสั่งหนึ่งมีสองรายการที่ `command_id` เดียวกัน คือ `requested` ซึ่งเขียนก่อนส่ง ตามด้วย `success`, `failure` หรือ `unconfirmed`

## ที่เก็บข้อมูล

- metadata อุปกรณ์ + ใบรับรอง: MongoDB (`tesa_iot`)
- telemetry: TimescaleDB (`tesa_telemetry`, hypertable) และ MongoDB เมื่อเปิด dual storage
  (`ENABLE_DUAL_STORAGE=true`)

## ดูเพิ่มเติม

- [certificate-lifecycle.md](certificate-lifecycle.md)
- [mqtt-emqx.md](mqtt-emqx.md)
- [telemetry-dashboard.md](telemetry-dashboard.md)
