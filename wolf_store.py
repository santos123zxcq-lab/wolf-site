"""Small SQLite store shared by the Wolf API and Discord bot extension."""
import json
import os
import sqlite3
from pathlib import Path

DB_PATH = os.getenv("WOLF_DB_PATH", str(Path(__file__).with_name("wolf.sqlite3")))

def connect():
    db = sqlite3.connect(DB_PATH, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    return db

def init_db():
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS bot_guilds (guild_id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '');
        -- บอท 2 ตัว (free / premium): แต่ละตัวบันทึกเซิร์ฟเวอร์ที่ตัวเองอยู่แยกกัน (ไม่ทับกัน)
        CREATE TABLE IF NOT EXISTS bot_presence (
            guild_id TEXT NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (guild_id, kind)
        );
        CREATE TABLE IF NOT EXISTS settings (
            guild_id TEXT NOT NULL, page_id TEXT NOT NULL, data TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (guild_id, page_id)
        );
        CREATE TABLE IF NOT EXISTS reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL,
            rating INTEGER NOT NULL, text TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS kv (
            guild_id TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL,
            PRIMARY KEY (guild_id, key)
        );
        -- Premium = ที่นั่ง (seat) ต่อเซิร์ฟเวอร์ 1 ที่ ต่ออายุแยกกัน: จ่าย 1 ครั้ง = 1 เซิร์ฟเวอร์
        CREATE TABLE IF NOT EXISTS premium_seats (
            guild_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, plan TEXT NOT NULL, expires_at INTEGER NOT NULL,
            source TEXT NOT NULL DEFAULT '', sub_id TEXT NOT NULL DEFAULT '', updated_at INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS premium_seats_user ON premium_seats(user_id);
        CREATE INDEX IF NOT EXISTS premium_seats_sub ON premium_seats(sub_id);
        -- event ของ Stripe ที่ประมวลผลแล้ว (Stripe ส่งซ้ำได้ ต้องไม่ต่ออายุซ้ำ)
        CREATE TABLE IF NOT EXISTS stripe_events (id TEXT PRIMARY KEY, created_at INTEGER NOT NULL);
        -- invoice.paid ที่มาก่อน checkout.session.completed (ลำดับ event ไม่รับประกัน)
        CREATE TABLE IF NOT EXISTS stripe_pending (sub_id TEXT PRIMARY KEY, period_end INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS backups (
            id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id TEXT NOT NULL, label TEXT NOT NULL DEFAULT '',
            data TEXT NOT NULL, created_at INTEGER NOT NULL
        );
        """)

BOT_KINDS = ("free", "premium")


def save_bot_guilds(guilds, kind=None):
    """kind=None: โหมดบอทตัวเดียว (ตารางเดิม)  kind="free"/"premium": โหมดบอท 2 ตัว แต่ละตัวเขียนเฉพาะของตัวเอง"""
    init_db()
    rows = [(str(g.id), str(g.name)) for g in guilds]
    with connect() as db:
        if kind is None:
            db.execute("DELETE FROM bot_guilds")
            db.executemany("INSERT INTO bot_guilds(guild_id,name) VALUES(?,?)", rows)
            return
        if kind not in BOT_KINDS:
            raise ValueError("kind must be 'free' or 'premium'")
        db.execute("DELETE FROM bot_guilds")      # เลิกใช้ตารางโหมดบอทตัวเดียว (กันค้างรายชื่อเก่า)
        db.execute("DELETE FROM bot_presence WHERE kind=?", (kind,))
        db.executemany("INSERT INTO bot_presence(guild_id,kind,name) VALUES(?,?,?)", [(gid, kind, name) for gid, name in rows])


def get_bot_kinds():
    """{'free': [guild_id,...], 'premium': [guild_id,...]} บอทแต่ละตัวอยู่เซิร์ฟเวอร์ไหนบ้าง"""
    init_db()
    out = {k: [] for k in BOT_KINDS}
    with connect() as db:
        for gid, kind in db.execute("SELECT guild_id,kind FROM bot_presence"):
            if kind in out:
                out[kind].append(gid)
    return out


def get_bot_guild_ids(kind=None):
    """เซิร์ฟเวอร์ที่มีบอทอย่างน้อย 1 ตัว (หรือเฉพาะตัวที่ระบุด้วย kind)"""
    init_db()
    if kind is not None:
        return get_bot_kinds().get(kind, [])
    with connect() as db:
        legacy = [row[0] for row in db.execute("SELECT guild_id FROM bot_guilds")]
    kinds = get_bot_kinds()
    return list(dict.fromkeys(legacy + kinds["free"] + kinds["premium"]))


def get_pages(guild_id):
    init_db()
    with connect() as db:
        rows = db.execute("SELECT page_id,data FROM settings WHERE guild_id=?", (str(guild_id),)).fetchall()
    result = {}
    for row in rows:
        try:
            value = json.loads(row["data"])
        except (TypeError, json.JSONDecodeError):
            continue
        if isinstance(value, dict):
            value.pop("h", None)
        result[row["page_id"]] = value
    return result

# Pages the dashboard may save (the ids of the settings sections in index.html)
PAGE_IDS = frozenset("manage automod antinuke joingate verification wizard misc permits logging backups lockdown "
                     "appeals amfilters fspam finvite fmal fnsfw fword flink amdiscord amwhite ampanic anfilters "
                     "anpanic jraid".split())
MAX_PAGE_BYTES = 256 * 1024


def clean_page_data(data):
    """Validate/sanitize a page payload before it is stored.

    * must be a JSON object and at most MAX_PAGE_BYTES
    * the `h` key (raw innerHTML of user-built lists such as permits/custom logs) is dropped: the dashboard writes
      it back with innerHTML, so storing it would let one server manager inject script into every other manager's
      browser. The bot never reads it; each browser keeps its own copy locally.
    """
    if not isinstance(data, dict):
        raise ValueError("data must be an object")
    clean = {k: v for k, v in data.items() if k != "h"}
    if len(json.dumps(clean, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > MAX_PAGE_BYTES:
        raise ValueError("settings payload is too large")
    return clean


def save_page(guild_id, page_id, data):
    init_db()
    payload = json.dumps(clean_page_data(data), ensure_ascii=False, separators=(",", ":"))
    with connect() as db:
        db.execute("""INSERT INTO settings(guild_id,page_id,data,updated_at)
          VALUES(?,?,?,CURRENT_TIMESTAMP)
          ON CONFLICT(guild_id,page_id) DO UPDATE SET data=excluded.data,updated_at=CURRENT_TIMESTAMP""",
          (str(guild_id), str(page_id), payload))


# ---------------------------------------------------------------- สถานะภายในของบอท (ไม่ใช่ค่าที่ตั้งจากเว็บ)
def kv_get(guild_id, key, default=None):
    init_db()
    with connect() as db:
        row = db.execute("SELECT value FROM kv WHERE guild_id=? AND key=?", (str(guild_id), key)).fetchone()
    if row is None:
        return default
    try:
        return json.loads(row[0])
    except (TypeError, json.JSONDecodeError):
        return default


def kv_set(guild_id, key, value):
    init_db()
    with connect() as db:
        db.execute("INSERT INTO kv(guild_id,key,value) VALUES(?,?,?) ON CONFLICT(guild_id,key) DO UPDATE SET value=excluded.value",
                   (str(guild_id), key, json.dumps(value, ensure_ascii=False)))


def kv_del(guild_id, key):
    init_db()
    with connect() as db:
        db.execute("DELETE FROM kv WHERE guild_id=? AND key=?", (str(guild_id), key))


def kv_list(prefix):
    """ทุกเซิร์ฟเวอร์: [(guild_id, key, value)] ของคีย์ที่ขึ้นต้นด้วย prefix"""
    init_db()
    with connect() as db:
        rows = db.execute("SELECT guild_id,key,value FROM kv WHERE key LIKE ? ESCAPE '\\'",
                          (prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%",)).fetchall()
    out = []
    for r in rows:
        try:
            out.append((r[0], r[1], json.loads(r[2])))
        except (TypeError, json.JSONDecodeError):
            pass
    return out


def set_switch(guild_id, page_id, key, value):
    """เขียนสวิตช์เดียวของหน้าเว็บกลับ (เช่น ให้ Lockdown ปิดเองเมื่อครบเวลา) โดยไม่แตะค่าอื่น

    หน้าเว็บคืนค่าจากอาเรย์ตามลำดับ (t/n/s/c) ไม่ใช่จาก k จึงต้องแก้ทั้ง k และอาเรย์ t ให้ตรงกัน
    ถ้าเซิร์ฟเวอร์ยังไม่เคยบันทึกหน้านี้ (ยังไม่เคยเปิดหน้านั้นในเว็บ) จะไม่เขียนอะไรและคืน False
    """
    from cfg import Cfg, _layouts, _matches
    init_db()
    pages = get_pages(guild_id)
    raw = pages.get(page_id)
    if not isinstance(raw, dict) or not isinstance(raw.get("t"), list):
        return False
    k = dict((Cfg(pages).pages.get(page_id) or {}).get("k") or {})
    k[key] = value
    data = {name: v for name, v in raw.items() if name not in ("k", "_legacy")}
    layout = next((lay for lay in _layouts(page_id) if _matches(lay, data)), None)
    if layout is not None and key in layout["t"]:
        data["t"] = list(data["t"])
        data["t"][layout["t"].index(key)] = int(bool(value))
    data["k"] = k
    save_page(guild_id, page_id, data)
    return True


def save_backup(guild_id, snapshot, label="", keep=10):
    init_db()
    with connect() as db:
        cur = db.execute("INSERT INTO backups(guild_id,label,data,created_at) VALUES(?,?,?,?)",
                         (str(guild_id), label, json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")),
                          int(snapshot.get("created", 0))))
        new_id = cur.lastrowid
        old = [r[0] for r in db.execute("SELECT id FROM backups WHERE guild_id=? ORDER BY id DESC LIMIT -1 OFFSET ?",
                                        (str(guild_id), keep))]
        db.executemany("DELETE FROM backups WHERE id=?", [(i,) for i in old])
    return new_id


def list_backups(guild_id):
    init_db()
    with connect() as db:
        return [dict(r) for r in db.execute(
            "SELECT id,label,created_at,length(data) AS size FROM backups WHERE guild_id=? ORDER BY id DESC", (str(guild_id),))]


def get_backup(guild_id, backup_id):
    init_db()
    with connect() as db:
        row = db.execute("SELECT data FROM backups WHERE guild_id=? AND id=?", (str(guild_id), int(backup_id))).fetchone()
    return json.loads(row[0]) if row else None


def delete_backup(guild_id, backup_id):
    init_db()
    with connect() as db:
        return db.execute("DELETE FROM backups WHERE guild_id=? AND id=?", (str(guild_id), int(backup_id))).rowcount > 0


# ---- Premium (เซิร์ฟเวอร์เป็นแหล่งความจริง; เบราว์เซอร์แค่แสดงผล) ----
# 1 ที่นั่ง = 1 เซิร์ฟเวอร์ ต่ออายุแยกกัน  ซื้อเพิ่ม = เซิร์ฟเวอร์ใหม่ = ที่นั่งใหม่ (ไม่ใช่การต่ออายุอันเดิม)
import time as _time

PLAN_DAYS = {"m": 31, "y": 366}
# หลังหมดอายุยังใช้ได้อีกช่วงสั้นๆ กัน webhook ต่ออายุมาช้า (ตั้ง WOLF_GRACE_HOURS=0 ถ้าไม่ต้องการ)
GRACE_SECONDS = int(float(os.getenv("WOLF_GRACE_HOURS", "24")) * 3600)


def grant_seat(user_id, guild_id, plan, days=None, source="", sub_id=""):
    """ให้/ต่ออายุที่นั่งของเซิร์ฟเวอร์เดียว คืนเวลาหมดอายุใหม่ ถ้าเซิร์ฟเวอร์นี้ยังมีที่นั่งอยู่จะ *ต่อเวลา* บนของเดิม"""
    if plan not in PLAN_DAYS:
        raise ValueError("plan must be 'm' or 'y'")
    init_db()
    now = int(_time.time())
    add = int((days if days is not None else PLAN_DAYS[plan]) * 86400)
    with connect() as db:
        row = db.execute("SELECT user_id,expires_at,sub_id FROM premium_seats WHERE guild_id=?", (str(guild_id),)).fetchone()
        base = max(now, row["expires_at"]) if row else now
        owner = row["user_id"] if row and row["expires_at"] > now else str(user_id)   # คนอื่นช่วยต่อให้ ไม่ย้ายเจ้าของที่นั่งที่ยังใช้งานอยู่
        sub = sub_id or (row["sub_id"] if row else "")
        db.execute("INSERT INTO premium_seats(guild_id,user_id,plan,expires_at,source,sub_id,updated_at) VALUES(?,?,?,?,?,?,?) "
                   "ON CONFLICT(guild_id) DO UPDATE SET user_id=excluded.user_id, plan=excluded.plan, "
                   "expires_at=excluded.expires_at, source=excluded.source, sub_id=excluded.sub_id, updated_at=excluded.updated_at",
                   (str(guild_id), owner, plan, base + add, source, sub, now))
    return base + add


def extend_seat_by_subscription(sub_id, period_end):
    """invoice.paid ของ Stripe: ตั้งวันหมดอายุเป็นสิ้นรอบบิลใหม่ (ไม่ลดลงจากเดิม) คืน True ถ้าเจอที่นั่งของ subscription นี้
    ถ้ายังไม่เจอ (invoice มาก่อน checkout) เก็บไว้ใน stripe_pending แล้วให้ checkout มาหยิบไปใช้"""
    if not sub_id:
        return False
    init_db()
    now = int(_time.time())
    with connect() as db:
        cur = db.execute("UPDATE premium_seats SET expires_at=MAX(expires_at,?), updated_at=? WHERE sub_id=?",
                         (int(period_end), now, str(sub_id)))
        if cur.rowcount:
            return True
        db.execute("INSERT INTO stripe_pending(sub_id,period_end) VALUES(?,?) "
                   "ON CONFLICT(sub_id) DO UPDATE SET period_end=MAX(period_end,excluded.period_end)", (str(sub_id), int(period_end)))
    return False


def take_pending_period(sub_id):
    init_db()
    with connect() as db:
        row = db.execute("SELECT period_end FROM stripe_pending WHERE sub_id=?", (str(sub_id),)).fetchone()
        if row:
            db.execute("DELETE FROM stripe_pending WHERE sub_id=?", (str(sub_id),))
    return row["period_end"] if row else 0


def end_subscription(sub_id):
    """subscription ถูกยกเลิก/เก็บเงินไม่ได้: ที่นั่งหมดอายุทันที (ช่วง grace ยังนับต่อจากนี้) คืนจำนวนที่นั่งที่ปิด"""
    if not sub_id:
        return 0
    init_db()
    now = int(_time.time())
    with connect() as db:
        db.execute("DELETE FROM stripe_pending WHERE sub_id=?", (str(sub_id),))
        return db.execute("UPDATE premium_seats SET expires_at=MIN(expires_at,?), updated_at=? WHERE sub_id=?",
                          (now, now, str(sub_id))).rowcount


def revoke_seat(guild_id=None, user_id=None):
    """ถอนสิทธิ์ทันที (ไม่มี grace) ด้วย guild_id หรือทุกที่นั่งของ user_id"""
    init_db()
    with connect() as db:
        if guild_id:
            return db.execute("DELETE FROM premium_seats WHERE guild_id=?", (str(guild_id),)).rowcount
        if user_id:
            return db.execute("DELETE FROM premium_seats WHERE user_id=?", (str(user_id),)).rowcount
    return 0


def claim_event(event_id):
    """True ถ้าเป็น event ใหม่ (ยังไม่เคยประมวลผล) False ถ้า Stripe ส่งซ้ำ"""
    init_db()
    with connect() as db:
        return db.execute("INSERT OR IGNORE INTO stripe_events(id,created_at) VALUES(?,?)",
                          (str(event_id), int(_time.time()))).rowcount == 1


def release_event(event_id):
    init_db()
    with connect() as db:
        db.execute("DELETE FROM stripe_events WHERE id=?", (str(event_id),))


def get_premium(user_id):
    """สถานะสำหรับหน้าเว็บ: {'active','plan','expires_at','seats':[{guild_id,plan,expires_at,active}]}
    active = มีอย่างน้อย 1 ที่นั่งที่ยังไม่หมดอายุ"""
    init_db()
    now = _time.time()
    with connect() as db:
        rows = db.execute("SELECT guild_id,plan,expires_at FROM premium_seats WHERE user_id=? ORDER BY expires_at DESC",
                          (str(user_id),)).fetchall()
    seats = [{"guild_id": r["guild_id"], "plan": r["plan"], "expires_at": r["expires_at"], "active": r["expires_at"] > now} for r in rows]
    live = [s for s in seats if s["active"]]
    plan = ("y" if any(s["plan"] == "y" for s in live) else "m") if live else ""
    return {"active": bool(live), "plan": plan, "expires_at": max((s["expires_at"] for s in seats), default=0), "seats": seats}


def guild_premium_info(guild_id):
    init_db()
    with connect() as db:
        row = db.execute("SELECT user_id,plan,expires_at FROM premium_seats WHERE guild_id=?", (str(guild_id),)).fetchone()
    if not row:
        return {"active": False, "user_id": "", "plan": "", "expires_at": 0}
    return {"active": row["expires_at"] + GRACE_SECONDS > _time.time(), "user_id": row["user_id"],
            "plan": row["plan"], "expires_at": row["expires_at"]}


def guild_premium_active(guild_id):
    """บอทเรียกก่อนทำงาน Backups / Verification / Lockdown: True เมื่อเซิร์ฟเวอร์นี้มีที่นั่งที่ยังไม่หมดอายุ (รวมช่วง grace)"""
    return guild_premium_info(guild_id)["active"]


def guild_unlock_info(guild_id):
    """ใช้กับหน้าเว็บ: ปลดล็อกการตั้งค่า Premium ของเซิร์ฟเวอร์นี้ได้ก็ต่อเมื่อ (1) บอท Premium อยู่ในเซิร์ฟเวอร์ และ (2) เซิร์ฟเวอร์มีที่นั่งที่ยังไม่หมดอายุ
    มีแค่บอทฟรี หรือจ่ายเงินแล้วแต่ยังไม่เชิญบอท Premium = ยังล็อก"""
    gid = str(guild_id)
    kinds = get_bot_kinds()
    seat = guild_premium_info(gid)
    premium_bot, free_bot = gid in kinds["premium"], gid in kinds["free"]
    return {"guild_id": gid, "free_bot": free_bot, "premium_bot": premium_bot,
            "seat_active": bool(seat["active"]), "expires_at": seat["expires_at"],
            "unlocked": bool(premium_bot and seat["active"])}
