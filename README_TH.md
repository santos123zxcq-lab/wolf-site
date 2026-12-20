# Wolf — ชุดเชื่อมเว็บ Dashboard กับบอท (ฉบับแก้ไขและตรวจสอบแล้ว)

เว็บ (`index.html`) → API (`api.py`) → ฐานข้อมูล SQLite (`wolf_store.py`) → บอท (`wolf_integration.py` + `automod.py`)

## ไฟล์ในชุด
| ไฟล์ | หน้าที่ |
|---|---|
| `index.html` | เว็บเวอร์ชันแก้แล้ว (ดูรายการแก้ด้านล่าง) |
| `cfg.py` | อ่านค่าที่เว็บบันทึก (ทั้งแบบ `k` ใหม่และแบบ array เก่า) |
| `automod.py` | ตรรกะ AutoMod / JoinGate / AntiNuke (ไม่แก้ ตรงกับไฟล์เดิมทุกบรรทัด) |
| `api.py`, `wolf_store.py` | API (FastAPI) + ฐานข้อมูล |
| `wolf_integration.py` | extension ของ discord.py ต่อกับ event จริง |
| `run_bot_example.py` | ตัวอย่างไฟล์เริ่มบอท |
| `dashboard_layout.json`, `tools/` | ผังคอนโทรลของเว็บ + สคริปต์ตรวจ (ใช้ตอนแก้เว็บ) |
| `test_config.py`, `test_runtime.py` | เทสต์ Python ล้วน |

## ติดตั้งและเปิดใช้
```bash
pip install -r requirements.txt
export WOLF_DB_PATH=/path/to/wolf.sqlite3          # ให้ API และบอทใช้ไฟล์เดียวกัน
export WOLF_CORS_ORIGINS="https://โดเมนเว็บของคุณ"   # ห้ามเว้นไว้ใน production
uvicorn api:app --host 0.0.0.0 --port 8000          # เปิด API
DISCORD_TOKEN=... python run_bot_example.py         # เปิดบอทตัวเดียว (ต้องการ 2 บอทในไฟล์เดียว ใช้ run_bots.py) (หรือ load_extension("wolf_integration") ในไฟล์บอทเดิม)
```
1. ใน `index.html` บรรทัด 5 ใส่ `window.WOLF_CONFIG={API_BASE:"https://โดเมน-API-ของคุณ"};`
2. Discord Developer Portal: เปิด Server Members Intent และ Message Content Intent, เพิ่ม Redirect URI ของเว็บ
3. สิทธิ์บอท: Manage Messages, Moderate Members, Kick/Ban Members, View Audit Log, Manage Roles, Send Messages

## สิ่งที่แก้ในชุดนี้
**บั๊กที่ทำให้ค่าที่ตั้งในเว็บไม่ถึงบอท**
- Join Gate: ลำดับสวิตช์ผิด (เปิด No Avatar แล้วบอทอ่านเป็นปิด) → แก้ตามผังจริงของหน้าเว็บ
- Word Blacklist: คำ wildcard (`ab*cd`) ไม่เคยถูกจับ (คีย์ไม่ตรง) → แก้แล้ว
- ตัวเลือก Action (Kick/Ban/Timeout...) เว็บส่งมาเป็นคู่ `[ข้อความ, แฟลก]` บอทอ่านเป็นค่าเริ่มต้นเสมอ → แก้แล้ว
- บัญชี Premium มีสวิตช์เพิ่ม 1 ตัวในหน้า AutoMod ทำให้ตำแหน่งในลิสต์เลื่อน → เว็บส่งคีย์ `k` ที่ไม่ขึ้นกับลำดับ และ `cfg.py` รู้จักทั้ง 2 ผัง (ผังที่ไม่รู้จักจะถูกข้ามพร้อมคำเตือน ไม่อ่านผิดเงียบๆ)
- Anti Nuke แสดงเป็นเปิดแต่ไม่เคยถูกบันทึกจนกว่าจะกดอะไร → เปิดเว็บของเซิร์ฟครั้งแรก เว็บจะบันทึกค่าที่แสดงอยู่ของหน้าที่บอทใช้ (ไม่ทับหน้าที่มีอยู่แล้ว) ถ้าไม่ต้องการ ลบรายการใน `BOT_PAGES` ใน `index.html`

**ความปลอดภัย / เสถียรภาพ**
- API ไม่เก็บคีย์ `h` (HTML ดิบที่เว็บเขียนกลับด้วย innerHTML) กัน XSS ข้ามผู้ดูแล, จำกัดขนาด, รับเฉพาะ page id ที่รู้จัก
- แคชผลสิทธิ์จาก Discord 60 วินาที ไม่ยิง Discord ทุกครั้งที่บันทึก
- บอท: แคชค่าตั้ง 5 วินาที (ไม่อ่านฐานข้อมูลทุกข้อความ), อัปเดตรายชื่อเซิร์ฟตอนเข้า/ออก, AntiNuke ไม่พยายามถอน role @everyone / role ของบอท และไม่พังเมื่อผู้กระทำออกจากเซิร์ฟไปแล้ว
- เว็บไม่ส่งการตั้งค่าของเซิร์ฟตัวอย่าง (demo) ไปยัง API

## ทดสอบ
```bash
python test_config.py && python test_runtime.py                     # ไม่ต้องใช้เบราว์เซอร์
pip install -r requirements-dev.txt && playwright install chromium
python tools/e2e_dashboard_test.py index.html   # แก้ค่าบนหน้าเว็บจริง (free + premium) แล้วเทียบกับที่บอทอ่าน
python tools/e2e_flow_test.py index.html        # เว็บ → HTTP → ฐานข้อมูล → ตรรกะบอท
python tools/e2e_overwrite_test.py index.html   # เปิดเว็บแล้วต้องไม่ทับค่าที่เซิร์ฟเวอร์เก็บไว้
```
แก้หน้าเว็บ (เพิ่ม/ย้ายคอนโทรล) แล้วรัน `python tools/extract_layout.py index.html dashboard_layout.json` และเทสต์ทั้งหมดอีกครั้ง

## ฟีเจอร์ใหม่ในชุดนี้ (บอททำตามที่เว็บตั้งแล้ว)
ไฟล์ใหม่: `wolf_features.py` (ตรรกะล้วน), `wolf_modules.py` (ส่วนต่อ Discord — โหลดอัตโนมัติจาก `wolf_integration`), `test_features.py`, `test_modules.py`

| ระบบ | สิ่งที่บอททำ |
|---|---|
| **Whitelist ของ AutoMod** | ข้ามสมาชิก (ใส่ ID) / ยศ / ห้อง / หมวดหมู่ ตามหน้า Whitelist + คำสั่ง `!wolf whitelist add/remove/list` |
| **แอดมิน** | AutoMod **ไม่ตรวจ** Administrator/เจ้าของ · AntiNuke **นับ**การกระทำของแอดมินด้วย: ถ้าเกินลิมิตที่ตั้งในเว็บ → **ไม่ลงโทษ** แต่แจ้งเตือนทันที (ห้อง Wolf Logs + DM เจ้าของ + DM แอดมินอื่นสูงสุด 5 คน), กันแจ้งซ้ำ 5 นาที · สมาชิกทั่วไปยังถูกลงโทษตามกฎเหมือนเดิม |
| **Verification** | โหมด Captcha (Channel) = ปุ่มในห้อง + ภาพ captcha, Captcha (DMs) = ส่ง DM (ปิด DM → ใช้ห้องแทน), Instant Access, Targets (Everyone/Suspicious), Quarantine, Set roles, Fail Action (Keep/Kick/Ban) เมื่อหมดเวลา · **Website และ Rucaptcha ยังไม่รองรับ** → บอทใช้ Captcha (Channel) แทนและเตือนใน log |
| **Lockdown** | ล็อกห้อง (ปิดสิทธิ์ส่งข้อความของ @everyone, คืนค่าเดิมตอนปลด), ห้อง/ยศที่ยกเว้น, ล็อกห้องเสียง, ประกาศในห้อง, หมดเวลาแล้วปิดเอง (เขียนกลับเว็บ), Kick/Ban New Members, Server Roles (ลบยศที่คนอื่นสร้าง + ย้อนการแก้สิทธิ์ยศ) |
| **Join Raid** (พื้นฐาน) | เข้าพร้อมกัน ≥8 คน/10 วิ หรือบัญชีใหม่ ≥5 คน/30 วิ → แจ้งเตือน และเปิด Lockdown ชั่วคราว 10 นาทีถ้าเปิด Auto lockdown |
| **Backups** | สำรอง ยศ/ห้อง/หมวดหมู่/สิทธิ์ห้อง (+ รายชื่อแบนถ้าเปิด) รายวันอัตโนมัติ, โหลดกลับเฉพาะของที่ **ขาด** (ไม่ลบ/ไม่แก้ของเดิม), เจ้าของเท่านั้น + ต้องพิมพ์ `confirm` · **ไม่สำรองข้อความ** |
| **Logging** | ข้อความแก้/ลบ, เข้า/ออก, แบน/เตะ/Timeout, ยศ, ห้อง, เสียง, ลิงก์เชิญ ตามสวิตช์ของ Wolf Logs / Mod Logs + เคสการลงโทษของบอท |

### คำสั่ง (เฉพาะแอดมิน/เจ้าของ; prefix ตามที่ตั้งตอนสร้างบอท ค่าเริ่มต้น `!`)
`!wolf setup` สร้างห้อง wolf-logs/modlogs/verify + ยศ Member/Unverified แล้วตั้งค่าให้ (รันซ้ำได้ ใช้ของเดิมถ้าชื่อตรง ไม่แก้สิทธิ์ห้องเดิม) · `!wolf status` ตรวจว่าแต่ละระบบพร้อมไหม · `!wolf set <logs|modlogs|verify-channel> #ห้อง` · `!wolf set <quarantine-role|main-role> @ยศ` · `!wolf verify panel` · `!wolf lock` / `unlock` · `!wolf backup create|list|load <id> confirm|delete <id>`


### ยศกักกัน (Quarantine) และการกักกันผู้ยกระดับสิทธิ์
- ยศ **Quarantine** ถูกสร้างอัตโนมัติทันทีที่บอทเข้าเซิร์ฟเวอร์ (และสร้างใหม่ถ้าถูกลบ) ไม่มีสิทธิ์ใดๆ และถูกปิดการมองเห็น/พิมพ์/เข้าห้องเสียงในทุกห้อง รวมห้องที่สร้างทีหลัง
- ถ้ามีคน **แก้สิทธิ์ @everyone ให้มีสิทธิ์เสี่ยง**, **ให้สิทธิ์ Administrator แก่ยศ**, **สร้างยศที่มี Administrator** หรือ **แอบให้ยศ Administrator แก่คนอื่น** บอทจะย้อนการเปลี่ยนแปลง → ถอดยศทั้งหมดของคนทำ (และคนที่ได้รับยศ) → ใส่ยศ Quarantine → แจ้งเจ้าของ + ห้อง Wolf Logs + แอดมินคนอื่น
- ไม่แตะ: เจ้าของเซิร์ฟเวอร์, บอท, และคนที่เจ้าของสั่ง `!wolf trust add` (กันแอดมินที่ไว้ใจถูกกักกันเพราะให้ยศแอดมินตามปกติ) · ยศที่สูงกว่ายศบอทถอดไม่ได้ บอทจะถอดเท่าที่ทำได้และแจ้งว่าไม่สมบูรณ์ → **ยศของบอทต้องอยู่สูงสุดที่ทำได้**
- ปล่อยตัว: `!wolf release @สมาชิก` (คืนยศเดิมที่จดไว้) · กักกันด้วยมือ: `!wolf quarantine @สมาชิก`
- ไม่ขัดกับกฎเดิม: แอดมินที่แบน/เตะ/ลบห้องถี่เกินลิมิต AntiNuke ยัง **แจ้งเตือนอย่างเดียว ไม่ลงโทษ**; กักกันใช้เฉพาะการยกระดับสิทธิ์ที่ผิดปกติ
- `!wolf gate on confirm` ให้ยศ Member กับสมาชิกเดิมทุกคนก่อน แล้วซ่อนห้องจาก @everyone ให้เห็นเฉพาะ Member (เก็บค่าเดิมไว้ `!wolf gate off` คืนได้ ข้ามห้อง verify/log/ห้องที่ซ่อนอยู่แล้ว) — กระทบหลายห้อง ลองในเซิร์ฟทดสอบก่อน

**สำคัญ — ห้อง/ยศในหน้าเว็บ:** ตัวเลือกห้อง/ยศในเว็บตอนนี้เป็นรายการตัวอย่าง (rules, general, Admin, Member...) ไม่ใช่ของเซิร์ฟเวอร์จริง บอทจับคู่ด้วย "ชื่อ" ถ้าตรงจึงใช้ได้ ไม่ตรงให้ใช้คำสั่ง `!wolf set ...` (มีผลเหนือค่าในเว็บ)
- Main Role / Quarantine Role: บอทจะ **ไม่แจก** ยศที่มีสิทธิ์ Administrator/จัดการเซิร์ฟเวอร์ ยศของบอท หรือยศสูงกว่ายศบอท
- ต้องเปิดหน้านั้นในเว็บอย่างน้อยหนึ่งครั้ง (เว็บจะบันทึกค่าเริ่มต้นให้) บอทจึงอ่านค่าได้ · Backups/Join Raid เป็นฟีเจอร์ Premium ในเว็บ สวิตช์ล็อกอยู่จนกว่าจะปลดล็อก (ดูข้อจำกัดเรื่อง Premium ด้านล่าง)
- สิทธิ์บอทเพิ่มเติม: Manage Channels, Embed Links, Attach Files · Intents เดิม (Members, Message Content) พอ · `pip install -r requirements.txt` (เพิ่ม Pillow สำหรับภาพ captcha; ไม่มีก็ใช้โจทย์เลขแทน) · ต้องใช้ discord.py ≥ 2.4

## ทดสอบ (เพิ่ม)
`python test_features.py && python test_modules.py` (ไม่ต้องใช้ Discord/เบราว์เซอร์) — ผ่านทั้งหมด ร่วมกับ `test_config.py`, `test_runtime.py` และ e2e ในเบราว์เซอร์

## ข้อจำกัดที่ควรรู้ (ยังไม่ได้ทำ ต้องตัดสินใจเอง)
- **ยังไม่ได้ลองกับ Discord จริง** — เทสต์ใช้ discord.py จำลอง (ในเครื่องที่ตรวจต่อเน็ตไม่ได้) ให้ลองในเซิร์ฟเวอร์ทดสอบก่อนใช้จริง โดยเฉพาะ Lockdown, Backups restore, ปุ่ม/Modal ของ Verification
- เจ้าของเซิร์ฟเวอร์ไม่ถูกนับ/ไม่ถูกแจ้งเตือน (ถ้าบัญชีเจ้าของโดนแฮ็กบอทไม่รู้) · แอดมินที่ถูกแฮ็กแล้วโพสต์สแปมไม่ถูกตรวจ (ข้ามตามหลักการ) — เฝ้าดูเฉพาะการลบ/แบน/เตะ/สร้างตามลิมิต AntiNuke
- Backups ไม่เก็บข้อความ · Website/Rucaptcha verification ยังไม่ทำ · Permits, Appeals, Discord AutoMod sync, Malicious/NSFW Links, Auto Quarantine ยังไม่ทำ
## บอท 2 ตัว (Free / Premium)
- บอทฟรี (`client_id=1583397660650512407`): ปุ่ม "เชิญบอท" ทั่วเว็บ และการ์ด Free ในหน้า Plans
- บอท Premium (`client_id=1584066286424428637`): แสดงเมื่อซื้อ/เปิดใช้ Premium แล้วเท่านั้น (ปุ่มในหน้า Plans, หน้า Subscriptions, และลิงก์เชิญเซิร์ฟที่ยังไม่มีบอทในหน้า Dashboard) — ต้องเชิญบอท Premium เท่านั้นเพื่อปลดล็อกคำสั่ง Premium
- ลิงก์ Support Discord: https://discord.gg/Cf9XRCByk9
- รันทั้งสองตัวจากไฟล์เดียวด้วย `python run_bots.py` (ดูหัวข้อ "รันบอท 2 ตัวในไฟล์เดียว" ด้านล่าง) ถ้าเชิญบอททั้งสองตัวเข้าเซิร์ฟเวอร์เดียวกัน ระบบเลือกให้เองว่าตัวไหนทำงาน ไม่ทำซ้ำกัน

## Premium (ตรวจฝั่งเซิร์ฟเวอร์ทั้งหมด)
**โมเดล: 1 ที่นั่ง = 1 เซิร์ฟเวอร์** จ่าย 1 ครั้งได้ 1 เซิร์ฟเวอร์ ซื้อให้เซิร์ฟเวอร์ใหม่ = ที่นั่งใหม่ (ไม่ใช่ต่ออายุอันเดิม) ซื้อให้เซิร์ฟเวอร์เดิมที่ยังมีที่นั่ง = ต่ออายุที่นั่งนั้น ตาราง `premium_seats` (guild_id → ผู้ซื้อ, แพ็กเกจ, วันหมดอายุ, subscription id)

**บอทตรวจจริง** `wolf_store.guild_premium_active(guild_id)` (ผ่านแคช 15 วินาทีใน `WolfModules.premium()`) ก่อนทำ:
- Verification: ตอนสมาชิกเข้าใหม่, ปุ่มยืนยัน, `!wolf verify panel`, โพสต์ panel อัตโนมัติ
- Lockdown: เตะ/แบนคนเข้าใหม่, ยศ, ล็อกห้อง, `!wolf lock`, ล็อกอัตโนมัติจาก Raid (`!wolf unlock` ใช้ได้เสมอ)
- Backups: `!wolf backup create/load` และสำรองรายวัน (`list`/`delete` ใช้ได้เสมอ)
- Join Raid (เว็บล็อกเป็น Premium อยู่แล้ว)
- Premium หมดตอนห้องยังล็อกอยู่ → บอทปลดล็อกให้เอง · คนที่ค้างรอยืนยัน → ปล่อยเข้า ไม่เตะ
- หมดอายุแล้วมีช่วงผ่อนผัน `WOLF_GRACE_HOURS` (ค่าเริ่มต้น 24) กัน webhook ต่ออายุมาช้า

**บอท Premium ออกจากเซิร์ฟเวอร์เอง** ตั้ง `WOLF_PREMIUM_BOT=1` เฉพาะโปรเซสบอท Premium: ทุก 5 นาทีเช็กทุกเซิร์ฟเวอร์ ถ้าไม่มีที่นั่งที่ใช้งานอยู่ → แจ้งเจ้าของ (DM + ห้องระบบ) → รอ `WOLF_LEAVE_AFTER_MINUTES` (ค่าเริ่มต้น 60) แล้วออก · เตือนเจ้าของล่วงหน้า 3 วันก่อนหมดอายุ · `WOLF_KEEP_GUILDS=id,id` เซิร์ฟเวอร์ที่ห้ามออก (ใส่เซิร์ฟเวอร์ซัพพอร์ตของคุณ) · ถ้าเกือบทุกเซิร์ฟเวอร์ (>50%, มี ≥4) ไม่มี Premium พร้อมกัน บอทจะไม่ออกจากใครเลยและ log error (กันกรณีชี้ `WOLF_DB_PATH` ผิดไฟล์) · ตั้งค่าที่บันทึกไว้ไม่ถูกลบ เชิญกลับมาแล้วใช้ต่อได้

**Stripe**
- ลิงก์ซื้อต่อ `?client_reference_id=<Discord ID>_<Guild ID>` ให้อัตโนมัติ (ต้องล็อกอิน Discord ก่อน ไม่มีรายชื่อตัวอย่างแล้ว) ถ้าลิงก์ถูกแก้ให้ใส่หลายเซิร์ฟเวอร์ webhook ใช้เฉพาะตัวแรก
- Stripe Dashboard → Webhooks → endpoint `{API}/stripe/webhook` เลือก event: `checkout.session.completed`, `checkout.session.async_payment_succeeded`, `invoice.paid`, `customer.subscription.deleted`, `customer.subscription.updated` แล้วตั้ง `STRIPE_WEBHOOK_SECRET=whsec_...`
- ตั้ง `WOLF_PLINK_MONTHLY=plink_...` และ `WOLF_PLINK_YEARLY=plink_...` (Stripe Dashboard → Payment Links) ใช้ตัดสินว่าจ่ายแพ็กเกจไหน ถ้าไม่ตั้งจะเดาจากสกุลเงิน (THB = รายปี)
- รายเดือนตัดซ้ำ: `invoice.paid` ต่ออายุให้ตามรอบบิลจริง · ยกเลิก/เก็บเงินไม่สำเร็จ: `customer.subscription.deleted` ปิดที่นั่ง · event ที่ Stripe ส่งซ้ำไม่ต่ออายุซ้ำ · ให้ลูกค้ายกเลิกเองผ่าน Customer Portal ของ Stripe
- จ่ายแล้วแต่ไม่มีเซิร์ฟเวอร์ในลิงก์: ไม่ให้สิทธิ์อัตโนมัติ แต่แจ้งเข้าห้อง `WOLF_NOTIFY_CHANNEL_ID` เพื่อให้คุณจัดการด้วยมือ
- ยังไม่จัดการอัตโนมัติ: การคืนเงิน (refund) และ dispute — คืนเงินแล้วต้องยกเลิก subscription หรือถอนที่นั่งเอง (`POST /admin/premium`)

**หน้าเว็บ**: ตั้ง `window.WOLF_CONFIG={API_BASE:"https://..."}` (บรรทัดที่ 5 ของ `index.html`) สถานะ Premium มาจาก `GET /me/premium` เท่านั้น ไม่เชื่อ localStorage หรือ `?paid=` และไม่มีโหมดเดโมแล้ว · แนะนำตั้ง Payment Link → After payment → Redirect เป็น `https://เว็บคุณ/?paid=1` (เว็บจะเช็กสถานะซ้ำทุก 3 วินาทีนาน ~1 นาทีเมื่อกลับมา)

**ให้/ถอนสิทธิ์ด้วยมือ**: `POST /admin/premium` header `X-Admin-Token` (env `WOLF_ADMIN_TOKEN`) body `{"user_id":"...","guild_id":"...","plan":"m","days":31}` หรือถอน `{"guild_id":"...","revoke":true}` / `{"user_id":"...","revoke":true}` (ทุกที่นั่งของผู้ใช้)

**แจ้งเตือนเมื่อซื้อ/ต่ออายุ**: webhook ส่งข้อความเข้าห้อง `1584081715582738513` (เปลี่ยนด้วย `WOLF_NOTIFY_CHANNEL_ID`) ด้วยบอทจาก `WOLF_NOTIFY_BOT_TOKEN` (หรือ `DISCORD_TOKEN`) บอทต้องอยู่ในเซิร์ฟนั้นและมีสิทธิ์ View Channel + Send Messages

**ก่อนเปิดขายรัน**: `python tools/check_release.py index.html` (เช็ก API_BASE, ข้อความโฆษณา, env ที่ต้องมี) · ทดสอบ: `python test_premium.py` (Stripe/ที่นั่ง) · `python test_modules.py` (บอทล็อก Premium) · `python tools/e2e_purchase_test.py index.html` (หน้าซื้อ)

## รันบอท 2 ตัวในไฟล์เดียว (`run_bots.py`)
```bash
pip install -r requirements.txt
export WOLF_FREE_TOKEN=...        # โทเค็นบอทปกติ   (client_id 1583397660650512407)
export WOLF_PREMIUM_TOKEN=...     # โทเค็นบอท Premium (client_id 1584066286424428637)
export WOLF_DB_PATH=/data/wolf.sqlite3
export WOLF_CORS_ORIGINS="https://โดเมนเว็บของคุณ"
python run_bots.py                # บอทปกติ + บอท Premium + API (พอร์ต $PORT หรือ 8000) ในโปรเซสเดียว
```
- ตั้ง `WOLF_RUN_API=0` ถ้าอยากรัน API แยก (`uvicorn api:app`) — ต้องใช้ `WOLF_DB_PATH` ไฟล์เดียวกัน
- โทเค็นใส่เป็นตัวแปรสภาพแวดล้อมจะปลอดภัยกว่าเขียนลงไฟล์ (ถ้าโทเค็นเคยหลุด/วางในแชท/อัปขึ้น GitHub ให้กด Reset Token ใน Developer Portal)
- **Developer Portal ของ *ทั้งสองบอท***: เปิด Server Members Intent + Message Content Intent, เปิด Public Bot (ไม่งั้นลูกค้าเชิญไม่ได้)

**พฤติกรรม**
| สถานการณ์ในเซิร์ฟเวอร์ | ใครทำงาน | หน้าเว็บ |
|---|---|---|
| มีแต่บอทปกติ | บอทปกติ (ฟีเจอร์พื้นฐาน) | การตั้งค่า Premium **ล็อก** |
| ซื้อ Premium แล้ว แต่ยังไม่เชิญบอท Premium | บอทปกติ | ยังล็อก + มีแถบ "เชิญบอท Premium" |
| เชิญบอท Premium + มีที่นั่งที่ใช้งานอยู่ | **บอท Premium** (บอทปกติเงียบ ไม่ทำซ้ำ) | **ปลดล็อก** |
| มีบอท Premium แต่ไม่มีที่นั่ง/หมดอายุ | บอทปกติถ้ามี (ถ้าไม่มี บอท Premium ทำงานพื้นฐานแล้วออกเองตามเวลาที่ตั้ง) | ล็อก |

- ฟีเจอร์ Premium (Verification / Lockdown / Backups / Join Raid) บอทปกติไม่ทำเลย **ต่อให้เซิร์ฟเวอร์มีที่นั่ง** ต้องเป็นบอท Premium เท่านั้น
- เว็บปลดล็อกรายเซิร์ฟเวอร์ผ่าน `GET /guilds/{id}/premium` (ต้องมีบอท Premium อยู่ในเซิร์ฟเวอร์ *และ* มีที่นั่ง) — ไม่ได้ดูแค่ว่าผู้ใช้เคยซื้อ
- `GET /bot-guilds/kinds` → `{"free":[...],"premium":[...]}`
- ทดสอบ: `python test_multibot.py && python test_modules.py` · เว็บ: `python tools/e2e_guild_unlock_test.py index.html`
