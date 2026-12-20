"""ทดสอบโหมดบอท 2 ตัว (ปกติ + Premium): ฐานข้อมูล, ผู้ดูแลเซิร์ฟเวอร์ (owner), การกรอง event, เงื่อนไขปลดล็อกของเว็บ
รัน: python test_multibot.py   (ไม่ต้องใช้ Discord / เบราว์เซอร์)"""
import os
import sys
import tempfile
import time
from types import SimpleNamespace as NS

os.environ["WOLF_DB_PATH"] = os.path.join(tempfile.mkdtemp(), "m.sqlite3")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import wolf_store as S           # noqa: E402
import wolf_multi as M           # noqa: E402


class FBot:
    def __init__(self, guild_ids): self.ids = set(guild_ids)
    def get_guild(self, gid): return object() if gid in self.ids else None


def G(i, n="g"): return NS(id=i, name=n)


# ---- 1) ฐานข้อมูล: บอท 2 ตัวบันทึกแยกกัน ไม่ทับกัน
S.init_db()
S.save_bot_guilds([G(1), G(2)])                                    # โหมดบอทตัวเดียวแบบเก่า
assert sorted(S.get_bot_guild_ids()) == ["1", "2"]
S.save_bot_guilds([G(1), G(2)], kind="free")                       # เข้าโหมด 2 ตัว: ตารางเก่าถูกเคลียร์
S.save_bot_guilds([G(2), G(3)], kind="premium")
assert S.get_bot_kinds() == {"free": ["1", "2"], "premium": ["2", "3"]}, S.get_bot_kinds()
assert sorted(S.get_bot_guild_ids()) == ["1", "2", "3"] and S.get_bot_guild_ids("premium") == ["2", "3"]
S.save_bot_guilds([G(1)], kind="free")                             # บอทปกติออกจากเซิร์ฟ 2 -> ไม่กระทบรายชื่อของบอท Premium
assert S.get_bot_kinds() == {"free": ["1"], "premium": ["2", "3"]}
S.save_bot_guilds([G(1), G(2)], kind="free")
try:
    S.save_bot_guilds([G(1)], kind="vip"); raise SystemExit("bad kind accepted")
except ValueError:
    pass
print("bot presence per bot (no overwrite): OK")

# ---- 2) เงื่อนไขปลดล็อกของเว็บ: ต้องมีบอท Premium *และ* ที่นั่งที่ใช้งานอยู่
S.revoke_seat(guild_id="1"); S.revoke_seat(guild_id="2"); S.revoke_seat(guild_id="3")
u = S.guild_unlock_info
assert not u("1")["unlocked"] and not u("2")["unlocked"] and not u("3")["unlocked"]
S.grant_seat("9", "1", "m")                                        # ซื้อแล้วแต่มีแต่บอทปกติ -> ยังล็อก
assert u("1") == {**u("1"), "free_bot": True, "premium_bot": False, "seat_active": True, "unlocked": False}
S.grant_seat("9", "2", "m")                                        # มีทั้ง 2 บอท + ที่นั่ง -> ปลดล็อก
assert u("2")["unlocked"] and u("2")["premium_bot"] and u("2")["free_bot"]
assert u("3")["premium_bot"] and not u("3")["seat_active"] and not u("3")["unlocked"]   # มีบอท Premium แต่ยังไม่จ่าย -> ล็อก
S.revoke_seat(guild_id="2"); assert not u("2")["unlocked"]
S.grant_seat("9", "2", "m")
print("web unlock rule (premium bot AND active seat): OK")

# ---- 3) ผู้ดูแลเซิร์ฟเวอร์ (owner) กันบอท 2 ตัวทำงานซ้ำกัน
reg = M.Registry(); reg.register("free", FBot({1, 2, 4})); reg.register("premium", FBot({2, 3, 5}))
assert reg.owner_kind(1) == "free"          # มีแต่ตัวปกติ
assert reg.owner_kind(3) == "premium"       # มีแต่ Premium (ไม่มีที่นั่ง: ยังเป็นตัวเดียวที่อยู่ ทำงานพื้นฐานได้จนกว่าจะออกเอง)
assert reg.owner_kind(2) == "premium"       # อยู่ทั้งคู่ + มีที่นั่ง -> Premium
S.revoke_seat(guild_id="2"); reg._seat.clear()
assert reg.owner_kind(2) == "free"          # อยู่ทั้งคู่ + ไม่มีที่นั่ง -> บอทปกติ
assert reg.owner_kind(99) is None and reg.owns("free", 99) and reg.owns("premium", 99)
S.grant_seat("9", "2", "m"); reg._seat.clear()
assert reg.owns("premium", 2) and not reg.owns("free", 2) and reg.owns("free", 1) and not reg.owns("premium", 1)
print("guild owner (free / premium / both): OK")

# ---- 4) กรอง event
msg = NS(guild=NS(id=2), author=NS(id=7), content="x")
assert M.event_guild_id((msg,)) == 2
assert M.event_guild_id((NS(id=2, owner_id=1, members=[]),)) == 2                 # Guild
assert M.event_guild_id((NS(guild_id=2),)) == 2                                    # raw payload
assert M.event_guild_id((NS(content="dm"),)) is None
assert M.should_dispatch("premium", "message", (msg,), registry=reg) is True
assert M.should_dispatch("free", "message", (msg,), registry=reg) is False, "บอทปกติเงียบในเซิร์ฟที่ Premium ดูแล"
for ev in ("ready", "guild_join", "guild_remove", "interaction"):
    assert M.should_dispatch("free", ev, (msg,), registry=reg) is True, ev           # วงจรชีวิตบอท/ปุ่มของตัวเอง ผ่านเสมอ
assert M.should_dispatch("free", "message", (NS(guild=None),), registry=reg) is True  # DM / ไม่มี guild
S.revoke_seat(guild_id="2"); reg._seat.clear()
assert M.should_dispatch("free", "message", (msg,), registry=reg) is True and M.should_dispatch("premium", "message", (msg,), registry=reg) is False
S.grant_seat("9", "2", "m"); reg._seat.clear()
print("event filtering: OK")
print("ALL MULTI-BOT TESTS PASSED")
