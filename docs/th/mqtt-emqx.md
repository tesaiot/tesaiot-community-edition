# MQTT Broker (EMQX)

EMQX เป็นโบรกเกอร์ MQTT สำหรับรับ telemetry และคำสั่งควบคุมจากอุปกรณ์ IoT รองรับทั้ง serverTLS
และ mTLS โดยการยืนยันตัวตนและ ACL ตรวจผ่าน webhook ของ API

## พอร์ต

```
1883    MQTT plain (สำหรับ local/dev เท่านั้น)
8883    MQTT mTLS
8884    MQTT serverTLS
8885    MQTT serverTLS ของ mqtt-bridge (ภายใน Docker เท่านั้น ไม่เปิดออกนอกเครื่อง)
8083    MQTT over WebSocket (WS)
8084    MQTT over WebSocket Secure (WSS)
18083   Web dashboard
```

จากภายนอก พอร์ต 8884 และ 8084 เป็นของ `tesa-mqtt-edge` ซึ่งรับ TLS (รองรับการแลก
กุญแจแบบผสม ดู [security-tls-mtls.md](security-tls-mtls.md)) แล้วส่งต่อให้ EMQX ที่
พอร์ตภายใน 18884 และ 18085 ซึ่งห้ามเผยแพร่ออกนอกเครื่อง

> ใน production แนะนำให้ปิดพอร์ต 1883 และใช้ 8883 (mTLS) หรือ 8884 (serverTLS)

## ไฟล์ตั้งค่า

| ไฟล์ | บทบาท |
|---|---|
| `config/emqx/emqx.conf` | ตั้งค่าหลักของ broker |
| `config/emqx/acl.conf` | กฎ ACL |
| `config/emqx/auth-built-in-db-bootstrap.csv` | user ภายในเริ่มต้น (bootstrap) |

ใบรับรองเซิร์ฟเวอร์ถูก mount จาก volume `emqx-certs` (vault-agent เป็นผู้ render)

## Dashboard

เข้าใช้งานที่ `http://localhost:18083`

```
username: admin
password: <ค่าจาก EMQX_DASHBOARD_PASSWORD ใน .env>
```

## การยืนยันตัวตนและ ACL

EMQX ตรวจสอบสิทธิ์ผ่าน webhook ที่เรียกกลับมายัง API:

```
อุปกรณ์เชื่อมต่อ -> EMQX -> POST webhook auth/ACL -> API -> อนุญาต/ปฏิเสธ
```

EMQX แนบ bearer secret จาก `EMQX_WEBHOOK_SECRET` ในการเรียก webhook เพื่อให้ API ยืนยันว่าเป็น
คำขอจาก broker จริง

สำหรับ mTLS, CN ในใบรับรองไคลเอนต์จะถูกใช้กำหนด identity ของอุปกรณ์ และ ACL จะตรวจว่าอุปกรณ์มี
สิทธิ์ publish/subscribe ใน topic ใด

## ผู้ใช้ภายใน (built-in users)

`init-emqx.sh` provision ผู้ใช้ภายในที่ telemetry bridge ใช้เชื่อมต่อ:

```bash
make init-emqx
```

ผู้ใช้ `mqtt-bridge` ใช้รหัสผ่านจาก `MQTT_BRIDGE_PASSWORD` และผู้ใช้ `mqtt_user` ใช้
`MQTT_PASSWORD`

## Telemetry bridge

service `mqtt-bridge` subscribe topic telemetry จาก EMQX แล้ว forward เข้า API เพื่อเก็บลง
TimescaleDB/MongoDB เชื่อมต่อ EMQX ภายในผ่านพอร์ต 8885 (serverTLS, ตรวจสอบใบรับรอง broker กับ CA bundle ที่ vault-agent render) ด้วยผู้ใช้
`mqtt-bridge` และ login เข้า API ด้วยบัญชี `BRIDGE_API_USER`

```
EMQX (8885 serverTLS ภายใน) -> mqtt-bridge -> API (5566 ภายใน) -> TimescaleDB / MongoDB
```

พอร์ต `8885` รับเฉพาะโทเคน (JWT) ที่ bridge ลงลายเซ็นด้วย `MQTT_BRIDGE_PASSWORD` broker ไม่เก็บบัญชีไว้ ถ้าเปลี่ยนค่านี้ ให้รัน `make secrets` ตามด้วย `make up` แล้ว `docker compose restart emqx mqtt-bridge`

**ค่าถูกเก็บไว้จนกว่าจะเขียนลงฐานข้อมูลแล้ว** bridge ส่งเป็นชุด และตอบรับข้อความหลังจาก API
เขียนสำเร็จเท่านั้น ระหว่างที่ API ใช้ไม่ได้หรือ bridge เริ่มใหม่ ข้อความจะรออยู่ที่ broker ได้ถึง 20,000
ข้อความ (`zones.bridge` ใน `emqx.conf` · ที่ 100 ข้อความ/วินาที คือนานกว่า 3 นาที)
ข้อจำกัด เพราะคิวอยู่ในหน่วยความจำของ broker:

- ถ้า **EMQX** หยุด ข้อความที่ค้างในคิวจะหาย
- เกิน 20,000 ข้อความจะถูกทิ้ง ดูจำนวนได้จาก `emqx ctl broker metrics` บรรทัด `delivery.dropped.queue_full`
- session ถูกเก็บไว้ 2 ชั่วโมงหลัง bridge หลุด
- ค่าที่ไม่มี `timestamp` มาเอง จะได้เวลาตอนที่ API รับ ซึ่งหลังรอคิวจะช้ากว่าเวลาที่ส่งจริง

ทั้งหมดนี้ใช้กับ QoS 1 ข้อความ QoS 0 ไม่มีการตอบรับ จึงหายได้เมื่อ bridge หยุด และเมื่อรออยู่ใน bridge
เกิน 10,000 ข้อความจะถูกทิ้ง (ดู `Dropped=` ในบรรทัดสถิติของ bridge) ถ้าฐานข้อมูลตัวใดใช้ไม่ได้
ข้อความจะรออยู่ที่ broker เช่นเดียวกัน

## การ publish telemetry

client ID (`-i`) ต้องเป็น device ID ถ้าไม่ใส่ broker จะตอบ `not authorised`

### serverTLS (พอร์ต 8884)

```bash
mosquitto_pub \
  -h localhost -p 8884 -i dev-001 \
  --cafile ca-bundle.pem \
  -u <device-username> -P '<device-password>' \
  -t "devices/dev-001/telemetry" \
  -m '{"temp": 25.4}'
```

### mTLS (พอร์ต 8883)

```bash
mosquitto_pub \
  -h localhost -p 8883 -i dev-001 \
  --cafile ca-bundle.pem \
  --cert device-cert.pem \
  --key device-key.pem \
  -t "devices/dev-001/telemetry" \
  -m '{"temp": 25.4}'
```

### ใบรับรองที่พอร์ต MQTT TLS ส่งมา

`8883`, `8884` และ `8084` ส่งใบรับรองของ broker กับ CA ระดับกลาง (intermediate)
ไม่ส่ง root CA ต่างจาก `443`, `9443` และ `9444` ที่ใช้ CA ชุดเริ่มต้น (bootstrap)

- ไคลเอนต์ที่ใช้ไฟล์ CA ให้ใช้ `ca-bundle.pem` ตามตัวอย่างด้านบน
- ไคลเอนต์ที่ปัก CA ด้วยลายนิ้วมือ เช่น BENTO Scene ให้ปัก CA ระดับกลาง
  คือใบที่สองที่พอร์ตส่งมา:

```bash
echo | openssl s_client -showcerts -connect <DOMAIN>:8884 2>/dev/null |
  awk '/BEGIN CERT/{n++} n==2' | openssl x509 -noout -fingerprint -sha256
```

ให้รันบนเครื่อง CE หรือเทียบกับค่าที่อ่านจากเครื่อง CE เพราะลายนิ้วมือที่อ่านผ่านเครือข่ายที่ยังไม่เชื่อถือ
บอกได้แค่ว่าปลายทางที่ตอบส่งอะไรมา

### หลัง `make set-domain`

`make set-domain DOMAIN=<ชื่อโดเมนหรือ IPv4>` รับเฉพาะชื่อโดเมนหรือ IPv4 ไม่รับ IPv6
ใบรับรองเปลี่ยนดังนี้:

- `443`, `9443`, `9444`: ได้ **CA ชุดเริ่มต้น (bootstrap) ชุดใหม่** ลายนิ้วมือจึงเปลี่ยน ให้รัน
  `make init-pki` แล้วส่ง `config/tls/ca-bundle.pem` ไฟล์ใหม่ให้ไคลเอนต์ทุกตัวที่ใช้ไฟล์นี้
  หรือปัก CA ชุดเริ่มต้นไว้
- `8883`, `8884`, `8084`: ระบบออกใบรับรองของ broker ใหม่ตามชื่อหรือ IP ใหม่ โดย
  **CA ระดับกลางตัวเดิม** ไคลเอนต์ที่ปัก CA ระดับกลาง หรือเชื่อ chain ของ Vault อยู่แล้ว
  ใช้ของเดิมต่อได้ EMQX เริ่มส่งใบใหม่ภายในราวสิบวินาทีหลังออกใบ ไคลเอนต์ที่ต่ออยู่ไม่หลุด

อัปเกรดจาก 1.3.9 หรือเก่ากว่า และเครื่องนี้เคยรัน `set-domain`:

```bash
docker compose up -d --force-recreate vault-agent   # ออกใบรับรองของ broker ใหม่
# เฉพาะกรณี DOMAIN เป็น IP (ใบเดิมบันทึก IP ไว้เป็น DNS:):
make set-domain DOMAIN=<IP เดิม>
make init-pki
```

## ตรวจสอบ

```bash
make logs s=emqx
docker exec tesa-emqx emqx ctl status
docker exec tesa-emqx emqx ctl listeners      # ดู listener และพอร์ต
```

## ดูเพิ่มเติม

- [security-tls-mtls.md](security-tls-mtls.md)
- [device-management.md](device-management.md)
- [telemetry-dashboard.md](telemetry-dashboard.md)
