# การอัปเกรด

คู่มือนี้อธิบายการอัปเกรด TESAIoT Community Edition ไปยังเวอร์ชันใหม่อย่างปลอดภัย

## หลักการกำหนดเวอร์ชัน

โปรเจกต์ยึดตาม [Semantic Versioning 2.0.0](https://semver.org/spec/v2.0.0.html):

```
MAJOR.MINOR.PATCH
```

- **MAJOR** — การเปลี่ยนแปลงที่ไม่เข้ากันย้อนหลัง (breaking change)
- **MINOR** — เพิ่มฟีเจอร์แบบเข้ากันย้อนหลังได้
- **PATCH** — แก้บั๊กแบบเข้ากันย้อนหลังได้

อ่านสิ่งที่เปลี่ยนในแต่ละเวอร์ชันได้ที่ [`CHANGELOG.md`](../../CHANGELOG.md) ซึ่งจัดรูปแบบตาม
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) เวอร์ชันปัจจุบันดูได้จาก `VERSION.txt`

## ก่อนอัปเกรด: สำรองข้อมูลเสมอ

```bash
make backup
```

**อัปจาก 1.3.9:** การสำรองข้อมูลของรุ่นนั้นใช้ไม่ได้ ให้ checkout รุ่นใหม่ก่อน แล้วสำรองด้วยสคริปต์ใหม่
ตามขั้นตอนข้างล่าง

เก็บไฟล์ backup ไว้นอกเครื่องก่อนดำเนินการต่อ (ดู [backup-restore.md](backup-restore.md))

## อัปเกรดด้วยคำสั่งเดียว

```bash
cd tesaiot-community-edition
make update     # มีรุ่นใหม่ไหม แสดงสิ่งที่เปลี่ยน ไม่แก้อะไร
make upgrade    # ถามยืนยันครั้งเดียว แล้วทำให้ทั้งหมด
```

`make upgrade` ตรวจเนื้อที่ว่างและไฟล์ของคุณ ดึงรุ่นใหม่ สำรองข้อมูลด้วยสคริปต์ของรุ่นใหม่
เติมค่าใหม่ใน `.env` ดาวน์โหลดอิมเมจ เปิดใหม่เฉพาะส่วนที่เปลี่ยน รันขั้น init และจบด้วยการตรวจสุขภาพ

- **เลือกรุ่นเอง:** `make upgrade VERSION=v1.x.y` · major version ใหม่จะข้ามให้เมื่อคุณระบุเองเท่านั้น
- **ไม่ต้องถาม:** `make upgrade YES=1`
- **ไฟล์ที่คุณแก้เอง** ไม่ถูกเขียนทับ คำสั่งจะหยุดและบอกชื่อไฟล์
- **ค่าที่คุณตั้งใน `.env`** ไม่ถูกแตะ ส่วนคีย์ภายในของระบบ (`API_SECRET_ID`) ระบบออกใหม่เอง
  เหมือนการอัปเกรดด้วยมือ
- **ถ้าจบแล้วตรวจสุขภาพไม่ผ่าน** ระบบกลับไปรุ่นเดิมเองและบอกที่อยู่ไฟล์สำรอง รุ่นที่เปลี่ยนโครงข้อมูล
  จะบอกก่อนเริ่ม และไม่ย้อนกลับเอง
- **ถ้าหลุดกลางทาง** (เช่น SSH หลุด) ให้รัน `bash .git/upgrade.sh` แล้วจะทำต่อจากเดิม
- **ระหว่างอัปเกรด** ค่าที่อุปกรณ์ส่งอาจหาย ควรเลือกเวลาที่ใช้งานน้อย

**ครั้งแรก ถ้าใช้ 1.4.4 หรือเก่ากว่า** เครื่องยังไม่มีคำสั่งนี้ ให้ใช้บรรทัดนี้หยิบสคริปต์จากรุ่นใหม่
ครั้งต่อไปใช้ `make upgrade` ได้เลย (ทดลองแล้วจาก 1.4.3 และ 1.4.4)

```bash
git fetch --tags && git show v<เวอร์ชันใหม่>:scripts/upgrade.sh > .git/upgrade.sh && bash .git/upgrade.sh
```

ก่อนเริ่ม อ่านหัวข้อ "จาก ..." ของรุ่นที่คุณใช้อยู่ บางรุ่นมีสิ่งที่ต้องทำเองซึ่งคำสั่งนี้ไม่ได้ทำให้

## อัปเกรดทีละขั้นด้วยมือ

```bash
# 1. ดึงโค้ดเวอร์ชันใหม่
git fetch --tags
git checkout v<เวอร์ชันใหม่>

# 2. สำรองข้อมูลด้วยสคริปต์ใหม่ ก่อน build ใดๆ
make backup        # ถ้าไม่จบด้วย "Backup written" ให้หยุดก่อน

# 3. ตรวจ CHANGELOG หา breaking change และตัวแปร .env ใหม่
#    เทียบ .env ของคุณกับ .env.example
diff <(grep -oE '^[A-Z_]+=' .env | sort -u) \
     <(grep -oE '^[A-Z_]+=' .env.example | sort -u)

# 4. build อิมเมจใหม่
make secrets       # รหัสลับเดิมไม่เปลี่ยน สร้างไฟล์ config ใหม่
make build

# 5. นำขึ้นใช้งาน (compose จะ recreate เฉพาะ container ที่เปลี่ยน)
make up

# 6. รันสคริปต์ init ที่เกี่ยวข้องซ้ำ (ทั้งหมด idempotent)
make init-pki
make init-db
make init-emqx
make init-apisix

# 7. ตรวจสุขภาพ
make health
```

**ถ้าเครื่องนี้เคยสั่ง `make set-domain`** หลังอัปเกรดเสร็จให้ทำตามหัวข้อ "หลัง `make set-domain`" ใน
[mqtt-emqx.md](mqtt-emqx.md):

```bash
docker compose up -d --force-recreate vault-agent   # ออกใบรับรองของ broker ใหม่
# เฉพาะเมื่อ domain เป็นที่อยู่ IP:
make set-domain DOMAIN=<ที่อยู่เดิม>
make init-pki
```

### จาก 1.5.0 หรือเก่ากว่า

ไม่มีการย้ายข้อมูล และไม่มีอะไรที่คุณต้องทำเพิ่มกับ `make upgrade` สิ่งที่เปลี่ยน:

- **EMQX, Redis และ MongoDB เป็นรุ่นแก้ไขใหม่** (EMQX 5.10.6, Redis 7.4.12, MongoDB 8.0.40)
  MongoDB ตรึงถึงเลขรุ่นแก้ไขแล้ว ก่อนหน้านี้ระบบที่ติดตั้งไปแล้วไม่เคยดึงแท็ก `8.0` ที่เปลี่ยนตามเวลาอีก
- **EMQX มีชื่อโหนดคงที่** (`emqx@127.0.0.1` ตั้งใน `docker-compose.yml`)
  แต่ก่อนชื่อตามที่อยู่ของคอนเทนเนอร์ (`emqx@172.19.0.9`) และเก็บข้อมูลในโฟลเดอร์ชื่อนั้น
  พอที่อยู่เปลี่ยน (อัปเกรด หรือกู้คืนบนเครื่องใหม่) โบรกเกอร์จึงเริ่มใหม่แบบว่างเปล่า
  `make upgrade`, `make restore` และ `make up` (ซึ่งเป็นสิ่งที่การอัปเกรดด้วยมือรัน ขั้นที่ 4) คัดลอกสิ่งที่โบรกเกอร์เคยมีมาให้: ผู้ใช้แดชบอร์ดที่เพิ่มด้วยมือ
  แถวของการยืนยันตัวตนในตัวและ ACL รายการที่ถูกแบน และคีย์ API สำหรับการจัดการ ถ้าไม่มีอะไรต้องย้าย `make up` ไม่ทำอะไร โฟลเดอร์เดิมยังอยู่ในวอลุ่ม `emqx-data`
  และมีสำเนาข้อมูลอีกชุดที่ `backups/emqx-node-migrate-<เวลา>.bin` (สิทธิ์ 600 เพราะมีแฮชรหัสผ่าน)
  การย้อนกลับของ `make upgrade` เองจะโหลดสำเนานี้กลับ
- **ข้อความ retained เก็บลงดิสก์** (`EMQX_RETAINER__BACKEND__STORAGE_TYPE`)
  ถึง 1.5.0 เก็บในหน่วยความจำ และทุกครั้งที่ EMQX เริ่มใหม่ข้อความเหล่านั้นหายไป
  `make upgrade` และ `make up` เก็บข้อความที่อยู่ในหน่วยความจำไว้ขณะที่โบรกเกอร์ยังทำงาน แล้วโหลดกลับให้
  โบรกเกอร์ที่หยุดไปก่อนแล้วจะสูญเสียข้อความที่อยู่ในหน่วยความจำ เหมือนที่เคยหายทุกครั้งที่เริ่มใหม่
  สแนปช็อต `emqx-data` ของ `make backup` มีข้อความ retained ที่เก็บบนดิสก์

  ข้อความ retained ใช้เนื้อที่ดิสก์และหน่วยความจำตลอดเวลาที่เก็บไว้ EMQX ไม่ได้ตั้งเพดาน
  (`max_retained_messages = 0`) อุปกรณ์ที่ retain หลายหัวข้อจะทำให้วอลุ่ม `emqx-data` โตขึ้น
- **การกู้คืน** (`make restore`) สร้าง `JWT_SECRET` ใหม่ ทุกคนต้องเข้าสู่ระบบใหม่

**ถ้าจะย้อนกลับด้วยมือหลังอัปเกรดสำเร็จ ต้องเก็บข้อมูลของโบรกเกอร์ไว้ก่อน** คัดลอก
`scripts/emqx-node-migrate.sh` ออกจากโฟลเดอร์ที่ checkout (รุ่นเก่าไม่มีไฟล์นี้) รัน
`bash <ไฟล์ที่คัดลอก> export backups/emqx-now.bin` แล้วรัน `bash <ไฟล์ที่คัดลอก> retire` ขณะที่รุ่นใหม่ยังทำงาน
`retire` จะหยุดโบรกเกอร์และเก็บข้อมูลของชื่อคงที่ไว้ข้าง ๆ ในวอลุ่ม `emqx-data`
(`emqx@127.0.0.1.retired-<เวลา>` ไม่มีอะไรถูกลบ) จากนั้นย้อนกลับตามหัวข้อ
"การ rollback" และเมื่อโบรกเกอร์ขึ้นแล้วรัน `bash <ไฟล์ที่คัดลอก> import backups/emqx-now.bin`
กลับมาเฉพาะสิ่งที่สคริปต์นี้ย้าย (ผู้ใช้แดชบอร์ด แถวการยืนยันตัวตนในตัวและ ACL รายการที่ถูกแบน
คีย์ API สำหรับการจัดการ ข้อความ retained) เซสชันและสิ่งอื่นที่ EMQX เก็บไว้ไม่กลับมา

ทำไมต้อง `retire`: ถ้าไม่ทำ การอัปเกรดครั้งถัดไปจะพบข้อมูลของชื่อคงที่อีกครั้ง
และนำบัญชีกับรหัสผ่านที่คุณเปลี่ยนหรือลบไว้บนรุ่นเก่ากลับมา ตอนนี้สคริปต์จะหยุดพร้อมข้อความแทนการเลือกเอง
(ไม่เปลี่ยนอะไร) และบอกให้รัน `retire` ส่วนการ rollback ของ `make upgrade` ทำเรื่องนี้ให้เอง

ถ้าข้ามขั้น export และ import โบรกเกอร์จะกลับมาพร้อมผู้ใช้ `admin` คนเดียว
ผู้ใช้แดชบอร์ดที่เพิ่มไว้ รายการที่ถูกแบน แถวการยืนยันตัวตนในตัวและ ACL และข้อความ retained จะหายไป

### จาก 1.4.4 หรือเก่ากว่า

**ถ้าอัปเกรดเอง ให้รัน `make secrets` ก่อน `make up`** (ขั้นที่ 4): EMQX มี listener ใหม่
`make secrets` ไม่เปลี่ยนรหัสที่คุณมีอยู่ และเขียน `config/emqx/emqx.conf` ใหม่จาก `emqx.conf.tpl`
สิ่งที่แก้ไว้ใน `emqx.conf` เองจะถูกแทนที่ (`make backup` เก็บสำเนาไว้ให้) ถ้าข้ามขั้นนี้ `make up`
จะหยุดก่อนแตะอะไรและบอกให้ทำ ส่วน `make upgrade` ทำขั้นนี้ให้เอง

**อุปกรณ์ MQTT ทุกตัวจะหลุดระหว่างอัปเกรด** รวมทั้งพอร์ต 8883 ขณะที่ EMQX เริ่มใหม่
ค่าที่ส่งในช่วงนั้นอาจหายได้ อุปกรณ์ที่ต่อกลับเองจะกลับมาเมื่อ `make health` เป็นสีเขียว

**พอร์ต 8884 และ 8084 ย้ายไปคอนเทนเนอร์ใหม่ `tesa-mqtt-edge`** พอร์ตและใบรับรอง
เหมือนเดิม อุปกรณ์และกฎไฟร์วอลล์จึงไม่ต้องแก้ ถ้าคุณเคยแก้ `listeners.ssl.servertls`
หรือ `listeners.wss.default` ใน `config/emqx/emqx.conf.tpl` (ชุด cipher หรือเพดาน)
ให้แก้แบบเดียวกันใน `config/mqtt-edge/nginx.conf` เพราะอุปกรณ์ใช้ค่าในไฟล์นั้นแล้ว

หน้าเว็บและ HTTPS API เริ่มรับการแลกกุญแจแบบใหม่หลัง `make init-pki` (ขั้นที่ 5) สั่ง nginx
โหลดค่าใหม่ ตรวจผลด้วย `bash scripts/pqc-check.sh localhost config/tls/ca-bundle.pem`

### จาก 1.4.3 หรือเก่ากว่า

ตอนนี้ MQTT bridge มี listener ของตัวเอง และเก็บค่าไว้จนกว่าจะบันทึกสำเร็จ ค่าที่ยังไม่ได้เก็บจะรออยู่ใน
EMQX ข้อจำกัดดูใน [mqtt-emqx.md](mqtt-emqx.md)

### จาก 1.4.1

- **tag ของอิมเมจ** `.env` ที่สร้างถึงรุ่น 1.4.0 มี `BUILD_TAG=latest` คำสั่ง `make secrets` จะปิด
  บรรทัดนี้ อิมเมจจึงใช้เลขรุ่นของโค้ดที่ checkout ถ้าต้องการใช้ tag อื่น ให้ตั้ง `BUILD_TAG` ใหม่หลังจากนั้น
- **API key แบบเก่า** แสดงในหน้า **API Keys** ให้ผู้ดูแลเห็นแล้ว ให้ยกเลิกคีย์ที่ไม่ใช้
  (ดู [verification.md](verification.md) หัวข้อ 5)
- **เส้นทาง API ที่ถูกตัดออก** `GET`, `POST` และ `DELETE /api/v1/api-keys` ใช้งานไม่ได้อยู่เดิม
  ให้ใช้ API key ระดับองค์กร
- **เวลาของอุปกรณ์** เก็บเป็น UTC ค่า **Last Seen** ที่บันทึกไว้ก่อนหน้าจะถูกต้องเมื่ออุปกรณ์เชื่อมต่อหรือ
  ส่งข้อมูลครั้งถัดไป ส่วนเวลาที่บันทึกครั้งเดียว เช่น การเชื่อมต่อครั้งแรก ยังเป็นค่าเดิม

### จาก 1.4.0

**ค่าที่ส่งระหว่าง `make up` อาจหายได้** API และ MQTT bridge ถูกสร้างใหม่ ส่วน broker ยังทำงาน
อุปกรณ์ MQTT จึงไม่หลุดและได้รับการตอบรับ แต่ค่าที่ส่งในช่วงไม่กี่วินาทีนั้นไม่ถูกเก็บ
(ราว 40 วินาทีบนเครื่องทดสอบที่จำกัดไว้ 1 คอร์) ส่วนคำขอ HTTPS ในช่วงนั้นถูกปฏิเสธ อุปกรณ์ส่งซ้ำได้

**รายการที่ไม่มีองค์กร** บัญชีเข้าถึงได้เฉพาะข้อมูลขององค์กรตัวเอง อุปกรณ์หรือผู้ใช้ที่ไม่มี
`organization_id` จึงมีแต่ `super_admin` ที่เข้าถึงได้ และ standard API key ที่ไม่มีองค์กร
จะส่งค่าไม่ได้อีก ให้นับทั้งสามอย่าง แล้วใส่องค์กรที่ถูกต้อง คำสั่งด้านล่างใช้องค์กรของระบบ
คือ `DEFAULT_ORG_ID` ใน `.env` (เป็น `default-org` ถ้าคุณไม่ได้เปลี่ยน):

```bash
mongo() {
  docker exec -e JS="$1" tesa-mongodb sh -c 'mongosh --quiet -u "$MONGO_INITDB_ROOT_USERNAME" \
    -p "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin "$MONGO_INITDB_DATABASE" --eval "$JS"'
}

# องค์กรของระบบ
ORG=$(sed -n 's/^DEFAULT_ORG_ID=//p' .env); ORG=${ORG:-default-org}

# นับจำนวน
mongo 'for (const c of ["devices","users","api_keys"]) print(c, db[c].countDocuments({organization_id: {$in: [null, ""]}}))'

# ใส่องค์กรของระบบให้
mongo 'for (const c of ["devices","users","api_keys"]) print(c, db[c].updateMany({organization_id: {$in: [null, ""]}}, {$set: {organization_id: "'"$ORG"'"}}).modifiedCount)'
```

**การตั้งค่าใบรับรอง** ค่าที่บันทึกไว้ก่อนอัปเกรดยังไม่ปฏิเสธอะไร จนกว่าผู้ดูแลจะกด
*Save and enforce* ในหน้าตั้งค่า (ดู [certificate-lifecycle.md](certificate-lifecycle.md))

**เส้นทาง API ที่ถูกตัดออก** เส้นทางเหล่านี้ใช้งานไม่ได้อยู่เดิม ถ้าต้องการ API key ของอุปกรณ์
ให้ใช้ `POST /api/v1/devices/<id>/regenerate-api-key`

- `/api/v1/devices/<id>/api-key`
- `/api/v1/devices/api-keys/stats`
- `/api/v1/devices/<id>/auth/regenerate`
- `/api/v1/certificates/bulk/regenerate`
- `/api/v1/certificates/bulk/jobs`

## การจัดการตัวแปร .env ใหม่

เมื่ออัปเกรดอาจมีตัวแปรใหม่ใน `.env.example` ที่ `.env` ของคุณยังไม่มี ให้เพิ่มเข้าไปด้วยมือ
โดยอ้างค่าเริ่มต้นจาก `.env.example` **อย่าเขียนทับ `.env` เดิม** เพราะจะทำให้ secret และ Vault
key หายไป

## การจัดการไฟล์ config ที่ถูก render

ไฟล์ config ที่มี secret — `config/emqx/emqx.conf`, `config/apisix/config.yaml`,
`config/apisix/apisix.yaml`, `config/emqx/auth-built-in-db-bootstrap.csv` และ
`config/nginx/conf.d/30-iot-mtls.conf` — เป็นไฟล์ที่ถูก **generate ขึ้นมา** (และถูก
git-ignore): `generate-secrets.sh` จะ render แต่ละไฟล์จากเทมเพลต `<name>.tpl` ใหม่
ทุกครั้งที่รัน โดยฉีดค่า secret จาก `.env` **อย่าแก้ไฟล์ที่ถูก render โดยตรง — การแก้จะหาย
ตอน render รอบถัดไป** ถ้าต้องการปรับแต่ง ให้แก้ที่ไฟล์ `.tpl` แล้วรัน
`./scripts/generate-secrets.sh` ใหม่ (idempotent) หลังดึง release ใหม่ ให้ตรวจการ
เปลี่ยนแปลงของไฟล์ `*.tpl` แล้ว render ใหม่

## การอัปเกรดเวอร์ชันอิมเมจของ infra

เวอร์ชันอิมเมจ (vault, mongo, timescaledb, redis, emqx, apisix, nginx) ถูกตรึงใน
`docker-compose.yml` หากต้องเปลี่ยน:

1. แก้ tag ใน `docker-compose.yml`
2. อ่าน release note ของอิมเมจนั้น โดยเฉพาะ MongoDB และ TimescaleDB ที่อาจต้องทำ migration
3. สำรองข้อมูลก่อน แล้ว `make up`

> ข้ามเวอร์ชัน major ของฐานข้อมูลหลายขั้นพร้อมกันไม่แนะนำ — อัปเกรดทีละขั้น

## การ rollback

การย้อนกลับด้วยมือจาก 1.5.1 ไปรุ่นเก่า: ให้เก็บข้อมูลของโบรกเกอร์ด้วย `export` และ `retire` ก่อน
(ดู "จาก 1.5.0 หรือเก่ากว่า" ด้านบน) แล้วโหลดกลับด้วย `import` หลังรุ่นเก่าขึ้นแล้ว
ส่วนการ rollback ของ `make upgrade` ทำเรื่องนี้ให้เอง

หากอัปเกรดแล้วมีปัญหา:

```bash
# 0. เฉพาะเมื่อกลับไป 1.4.4 หรือเก่ากว่า: ลบคอนเทนเนอร์ด่านหน้า MQTT ก่อน
#    ไม่เช่นนั้นจะยังถือพอร์ต 8884 และ 8084 ไว้
docker rm -f tesa-mqtt-edge

# 1. กลับไปเวอร์ชันโค้ดเดิม
git checkout v<เวอร์ชันเดิม>

# 2. สร้างไฟล์ config ใหม่ แล้ว build + up
make secrets                   # รหัสลับเดิมไม่เปลี่ยน
make build
make up
docker compose restart nginx   # ให้อ่านไฟล์ config ใหม่

# 3. ถ้าข้อมูลเสียหาย ให้กู้คืนจาก backup ก่อนอัปเกรด
make restore FILE=backups/tesaiot-community-edition-<timestamp>.tar.gz
make restart
make unseal
```

สคริปต์กู้คืนของ 1.3.9 ใช้ไม่ได้ เมื่อกลับไป 1.3.9 ให้ดึงสคริปต์จากรุ่นใหม่ก่อนกู้คืน:
`git checkout v1.4.0 -- scripts/restore.sh`

## ตรวจสอบหลังอัปเกรด

```bash
make health
make logs s=api          # ดูว่า API เริ่มได้โดยไม่มี error
cat VERSION.txt          # ยืนยันเวอร์ชัน
```

ทดสอบฟังก์ชันหลัก: login Admin UI, ดูรายการอุปกรณ์, ตรวจว่า telemetry ยังเข้าฐานข้อมูล

## ดูเพิ่มเติม

- [backup-restore.md](backup-restore.md)
- [troubleshooting.md](troubleshooting.md)
- [`CHANGELOG.md`](../../CHANGELOG.md)
