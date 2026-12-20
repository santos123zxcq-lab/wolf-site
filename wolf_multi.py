"""ตรรกะรัน "บอทปกติ + บอท Premium" ในโปรเซสเดียว (ไม่พึ่ง discord.py จึงเทสต์ได้ตรงๆ)

กติกาว่าเซิร์ฟเวอร์ไหน "ใครเป็นผู้ดูแล" (owner):
  - มีแค่บอทตัวเดียวในเซิร์ฟเวอร์             -> ตัวนั้น
  - มีทั้ง 2 ตัว และเซิร์ฟเวอร์มีที่นั่ง Premium  -> บอท Premium ทำงาน บอทปกติเงียบ (ไม่ทำงานซ้ำกัน)
  - มีทั้ง 2 ตัว แต่ไม่มีที่นั่ง Premium        -> บอทปกติทำงาน (ฟีเจอร์ Premium ปิด)
บอทที่ไม่ใช่ owner จะไม่ได้รับ event ของเซิร์ฟเวอร์นั้น (ดู WolfBot.dispatch ใน run_bots.py)
"""
import time

from wolf_store import guild_premium_active

KINDS = ("free", "premium")

# event ที่ต้องส่งถึงบอททุกตัวเสมอ (วงจรชีวิตของบอทเอง / ปุ่มที่บอทตัวนั้นโพสต์เอง)
PASS_THROUGH = frozenset({
    "ready", "connect", "disconnect", "resumed", "error", "shard_connect", "shard_ready", "shard_disconnect",
    "shard_resumed", "guild_join", "guild_remove", "guild_available", "guild_unavailable", "interaction",
    "socket_event_type", "socket_raw_receive", "socket_raw_send", "app_command_completion",
})


class Registry:
    """เก็บบอททั้งสองตัว (ใส่ตอนสร้างบอทใน run_bots.py)"""
    def __init__(self):
        self.bots = {"free": None, "premium": None}
        self._seat = {}                     # guild id -> (expires, bool)

    def register(self, kind, bot):
        if kind not in KINDS:
            raise ValueError("kind must be 'free' or 'premium'")
        self.bots[kind] = bot

    def reset(self):
        self.bots = {"free": None, "premium": None}
        self._seat.clear()

    def seat_active(self, guild_id, ttl=10.0):
        now = time.monotonic()
        hit = self._seat.get(guild_id)
        if hit and hit[0] > now:
            return hit[1]
        ok = bool(guild_premium_active(str(guild_id)))
        if len(self._seat) > 5000:
            self._seat.clear()
        self._seat[guild_id] = (now + ttl, ok)
        return ok

    def _in(self, kind, guild_id):
        bot = self.bots.get(kind)
        return bot is not None and bot.get_guild(int(guild_id)) is not None

    def owner_kind(self, guild_id):
        """'free' / 'premium' / None (ไม่มีบอทตัวไหนอยู่ในเซิร์ฟเวอร์นี้ที่รู้จัก)"""
        in_free, in_prem = self._in("free", guild_id), self._in("premium", guild_id)
        if in_free and in_prem:
            return "premium" if self.seat_active(int(guild_id)) else "free"
        return "premium" if in_prem else ("free" if in_free else None)

    def owns(self, kind, guild_id):
        owner = self.owner_kind(guild_id)
        return owner is None or owner == kind


REG = Registry()


def event_guild_id(args, kwargs=None):
    """หา guild id จากอาร์กิวเมนต์ของ event (Guild / Member / Message / AuditLogEntry / raw payload ...) ไม่เจอคืน None"""
    for a in list(args) + list((kwargs or {}).values()):
        if hasattr(a, "owner_id") and hasattr(a, "members") and getattr(a, "id", None):      # discord.Guild
            return a.id
    for a in list(args) + list((kwargs or {}).values()):
        g = getattr(a, "guild", None)
        gid = getattr(g, "id", None) if g is not None else None
        if gid:
            return gid
        gid = getattr(a, "guild_id", None)
        if isinstance(gid, int) and gid:
            return gid
    return None


def should_dispatch(kind, event_name, args, kwargs=None, registry=REG):
    """True ถ้าบอทชนิด kind ควรได้รับ event นี้"""
    if event_name in PASS_THROUGH:
        return True
    gid = event_guild_id(args, kwargs)
    return True if gid is None else registry.owns(kind, gid)
