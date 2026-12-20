"""ตรรกะล้วนของฟีเจอร์ใหม่ (Whitelist, Verification, Lockdown, Backups, Logging, แจ้งเตือนแอดมิน)

ไฟล์นี้ไม่ import discord.py เพื่อให้ทดสอบได้ในเครื่องที่ไม่มีบอท; ส่วนที่คุยกับ Discord อยู่ใน wolf_modules.py
ทุกฟังก์ชันอ่านค่าจากหน้าเว็บผ่าน Cfg (คีย์ <slug การ์ด>:<ชนิด><ลำดับ> ตามผังใน dashboard_layout.json)
"""
import io
import random
import re
import secrets
import time
from collections import deque
from dataclasses import dataclass, field

from cfg import norm_name

ID_RE = re.compile(r"\d{15,21}")


# ------------------------------------------------------------------ ตัวช่วยหา role/channel/user จากข้อความที่เว็บส่งมา
def ref_id(text):
    """'<@123>', '<#123>', '123' -> 123 ; ไม่ใช่ตัวเลข -> None"""
    m = ID_RE.search(str(text or ""))
    return int(m.group()) if m else None


def match_ref(ref, obj_id, obj_name):
    """ref เป็น ID หรือชื่อ (ชื่อเทียบแบบตัดอีโมจิ/สัญลักษณ์ เช่น '🛡️ ・modlogs' == 'modlogs')"""
    ref = str(ref or "").strip()
    if not ref:
        return False
    rid = ref_id(ref)
    if rid is not None and rid == obj_id:
        return True
    return bool(norm_name(ref)) and norm_name(ref) == norm_name(obj_name)


def pick(ref, items):
    for it in items:
        if match_ref(ref, it.id, it.name):
            return it
    return None


# ------------------------------------------------------------------ Whitelist ของ AutoMod (หน้า amwhite)
def whitelist_entries(cfg):
    return {
        "members": {ref_id(x) for x in cfg.chips("amwhite", "members:c0")} - {None},
        "roles": cfg.text("amwhite", "roles:s0"),
        "channels": cfg.text("amwhite", "channels:s0"),
        "categories": cfg.text("amwhite", "categories:s0"),
    }


def is_whitelisted(cfg, extra, *, member_id, roles, channels):
    """roles / channels = รายการ (id, name) ; channels ควรรวมห้อง + หมวดหมู่ของห้อง (+ ห้องแม่ของ thread)

    extra = รายการที่ตั้งด้วยคำสั่ง !wolf whitelist (เก็บในฐานข้อมูล): {"members","roles","channels"} เป็นชุด ID
    """
    w = whitelist_entries(cfg)
    extra = extra or {}
    if member_id in w["members"] or member_id in set(extra.get("members", ())):
        return True
    extra_roles, extra_ch = set(extra.get("roles", ())), set(extra.get("channels", ()))
    for rid, rname in roles:
        if rid in extra_roles or match_ref(w["roles"], rid, rname):
            return True
    for cid, cname in channels:
        if cid in extra_ch or match_ref(w["channels"], cid, cname) or match_ref(w["categories"], cid, cname):
            return True
    return False


# ------------------------------------------------------------------ แจ้งเตือนแอดมิน (ไม่ลงโทษ แจ้งเตือนอย่างเดียว)
SLUG_TH = {
    "kicks-bans": "แบน/เตะสมาชิก", "channel-creations": "สร้างห้อง", "channel-deletions": "ลบห้อง",
    "role-creations": "สร้างยศ", "role-deletions": "ลบยศ",
    "webhook-creations": "สร้าง Webhook", "webhook-deletions": "ลบ Webhook",
}


def admin_alert_text(guild_name, actor_mention, actor_id, slug, minute, hour):
    what = SLUG_TH.get(slug, slug)
    return (f"🚨 **แจ้งเตือนความปลอดภัย — {guild_name}**\n"
            f"แอดมิน {actor_mention} (ID `{actor_id}`) ทำการ **{what}** ถี่ผิดปกติ: {minute} ครั้ง/นาที, {hour} ครั้ง/ชั่วโมง\n"
            "บอท **ไม่ได้ลงโทษ** แอดมินคนนี้โดยอัตโนมัติ — ถ้าบัญชีนี้อาจถูกแฮ็ก ให้แอดมินคนอื่นตรวจสอบและจัดการเอง "
            "(เช่น ถอนยศ/รีเซ็ตรหัสผ่าน/ตรวจ Audit Log) ทันที")


class AlertGate:
    """กันแจ้งเตือนซ้ำรัวๆ: key เดียวกันแจ้งได้อีกครั้งเมื่อพ้น cooldown"""
    def __init__(self, cooldown=300):
        self.cooldown, self._last = cooldown, {}

    def allow(self, key, now=None):
        now = time.monotonic() if now is None else now
        if len(self._last) > 5000:
            self._last = {k: t for k, t in self._last.items() if now - t < self.cooldown}
        if key in self._last and now - self._last[key] < self.cooldown:
            return False
        self._last[key] = now
        return True


# ------------------------------------------------------------------ Verification (หน้า verification)
MODE_INSTANT, MODE_DM, MODE_CHANNEL = "instant", "dm", "channel"


@dataclass
class VerifySettings:
    enabled: bool = False
    quarantine: bool = False
    set_roles: bool = False
    suspicious_only: bool = False
    fail_action: str = "keep"      # keep | kick | ban
    mode: str = MODE_CHANNEL
    mode_fallback: bool = False    # โหมดที่เลือก (Website / Rucaptcha) บอทยังไม่รองรับ -> ใช้ Captcha ในห้องแทน
    notes: bool = False
    duration: float = 120.0
    channel: str = ""
    width: int = 300
    height: int = 100
    font: int = 40
    length: int = 6


def verify_settings(cfg):
    p = "verification"
    mode_txt = cfg.text(p, "general:s2", "Wolf Captcha (Channel)").lower()
    fallback = False
    if "instant" in mode_txt:
        mode = MODE_INSTANT
    elif "dm" in mode_txt:
        mode = MODE_DM
    else:
        mode = MODE_CHANNEL
        fallback = "website" in mode_txt or "rucaptcha" in mode_txt
    fail = cfg.text(p, "general:s1", "Keep Unverified").lower()
    dur = cfg.seconds(p, "general:n0", 120) or 120
    clamp = lambda v, lo, hi, d: int(min(hi, max(lo, v))) if v else d
    return VerifySettings(
        enabled=cfg.on(p, "general:t0"), quarantine=cfg.on(p, "general:t1"), set_roles=cfg.on(p, "general:t2"),
        suspicious_only="suspicious" in cfg.text(p, "general:s0", "Everyone").lower(),
        fail_action="kick" if fail.startswith("kick") else "ban" if fail.startswith("ban") else "keep",
        mode=mode, mode_fallback=fallback, notes=cfg.on(p, "general:t3"),
        duration=max(15.0, min(float(dur), 7 * 86400.0)), channel=cfg.text(p, "general:s3"),
        height=clamp(cfg.num(p, "wolf-captcha:n0"), 40, 300, 100), width=clamp(cfg.num(p, "wolf-captcha:n1"), 120, 600, 300),
        font=clamp(cfg.num(p, "wolf-captcha:n2"), 16, 100, 40), length=clamp(cfg.num(p, "wolf-captcha:n3"), 3, 10, 6))


def is_suspicious(has_avatar, account_age_seconds):
    return (not has_avatar) or account_age_seconds < 7 * 86400


CAPTCHA_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"   # ไม่มี 0/O/1/I/L กันอ่านผิด


def make_code(length=6):
    return "".join(secrets.choice(CAPTCHA_ALPHABET) for _ in range(length))


def make_math_challenge():
    a, b = secrets.randbelow(9) + 2, secrets.randbelow(9) + 2
    return f"{a} + {b} = ?", str(a + b)


def check_answer(expected, given):
    norm = lambda s: re.sub(r"\s+", "", str(s or "")).upper()
    return bool(norm(expected)) and norm(expected) == norm(given)


def render_captcha(code, width=300, height=100, font_size=40):
    """คืนไบต์ PNG ของภาพ captcha; ถ้าไม่มี Pillow คืน None (ผู้เรียกใช้โจทย์เลขแทน)"""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return None
    rnd = random.SystemRandom()
    img = Image.new("RGB", (width, height), (rnd.randint(235, 255),) * 3)
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.load_default(size=font_size)
    except TypeError:                      # Pillow เก่ามาก: ไม่รองรับ size
        font = ImageFont.load_default()
    for _ in range(6):
        d.line([(rnd.randint(0, width), rnd.randint(0, height)), (rnd.randint(0, width), rnd.randint(0, height))],
               fill=(rnd.randint(100, 190),) * 3, width=rnd.randint(1, 3))
    step = width / (len(code) + 1)
    for i, ch in enumerate(code):
        tile = Image.new("RGBA", (font_size + 20, font_size + 20), (0, 0, 0, 0))
        ImageDraw.Draw(tile).text((10, 5), ch, font=font, fill=(rnd.randint(0, 90), rnd.randint(0, 90), rnd.randint(0, 90), 255))
        tile = tile.rotate(rnd.randint(-25, 25), expand=True, resample=Image.BICUBIC)
        img.paste(tile, (int(step * (i + 1) - tile.width / 2), max(0, int((height - tile.height) / 2) + rnd.randint(-6, 6))), tile)
    for _ in range(int(width * height / 120)):
        d.point((rnd.randint(0, width - 1), rnd.randint(0, height - 1)), fill=(rnd.randint(0, 200),) * 3)
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


# ------------------------------------------------------------------ Lockdown (หน้า lockdown)
@dataclass
class LockSettings:
    channels: bool = False
    roles: bool = False
    kick: bool = False
    ban: bool = False
    announce: bool = True
    voice: bool = False
    auto_raid: bool = False
    duration: float = 0.0
    ignored_channels: list = field(default_factory=list)
    ignored_role: str = ""


def lock_settings(cfg):
    p = "lockdown"
    return LockSettings(
        channels=cfg.on(p, "_:t0"), roles=cfg.on(p, "_:t1"), kick=cfg.on(p, "_:t2"), ban=cfg.on(p, "_:t3"),
        announce=cfg.on(p, "lockdown-settings:t0"), voice=cfg.on(p, "lockdown-settings:t1"),
        auto_raid=cfg.on(p, "lockdown-settings:t2"), duration=cfg.seconds(p, "lockdown-settings:n0", 0),
        ignored_channels=cfg.chips(p, "lockdown-settings:c0"), ignored_role=cfg.text(p, "lockdown-settings:s0"))


def tri(v):
    return "allow" if v is True else "deny" if v is False else "none"


def untri(s):
    return True if s == "allow" else False if s == "deny" else None


def lockable_channels(channels, ls):
    """channels: วัตถุที่มี id, name, kind('text'|'voice'|อื่นๆ) -> [(channel, ชื่อสิทธิ์ที่จะปิด)]"""
    out = []
    for ch in channels:
        if any(match_ref(x, ch.id, ch.name) for x in ls.ignored_channels):
            continue
        if ch.kind == "text":
            out.append((ch, "send_messages"))
        elif ch.kind == "voice" and ls.voice:
            out.append((ch, "connect"))
    return out


class RaidDetector:
    """ตรวจ raid อย่างง่าย: เข้าพร้อมกันหลายคนใน 10 วินาที หรือบัญชีใหม่ (<1 วัน) หลายคนใน 30 วินาที"""
    def __init__(self, joins=8, window=10, young=5, young_window=30, cooldown=120):
        self.joins, self.window, self.young, self.young_window, self.cooldown = joins, window, young, young_window, cooldown
        self._q, self._last = {}, {}

    def record(self, gid, account_age, now=None):
        now = time.monotonic() if now is None else now
        q = self._q.setdefault(gid, deque(maxlen=200))
        q.append((now, account_age))
        while q and now - q[0][0] > max(self.window, self.young_window):
            q.popleft()
        recent = sum(1 for t, _ in q if now - t <= self.window)
        young = sum(1 for t, a in q if now - t <= self.young_window and a < 86400)
        if (recent >= self.joins or young >= self.young) and now - self._last.get(gid, -1e9) > self.cooldown:
            self._last[gid] = now
            return True
        return False


# ------------------------------------------------------------------ Backups (หน้า backups)
@dataclass
class BackupSettings:
    create: bool = False
    daily: bool = False
    load: bool = False
    bans: bool = False


def backup_settings(cfg):
    return BackupSettings(*(cfg.on("backups", f"backups:t{i}") for i in range(4)))


def role_to_dict(role):
    return {"id": role.id, "name": role.name, "color": role.color.value if hasattr(role.color, "value") else int(role.color),
            "hoist": bool(role.hoist), "mentionable": bool(role.mentionable), "permissions": role.permissions.value,
            "position": role.position, "managed": bool(role.managed), "default": bool(role.is_default())}


def overwrite_to_dict(target, ow):
    allow, deny = ow.pair()
    kind = "role" if hasattr(target, "is_default") else "member"
    return {"type": kind, "id": target.id, "name": getattr(target, "name", ""), "allow": allow.value, "deny": deny.value}


def channel_to_dict(ch):
    return {"id": ch.id, "name": ch.name, "type": ch.type.name, "position": ch.position,
            "parent_id": getattr(ch, "category_id", None), "topic": getattr(ch, "topic", None),
            "nsfw": bool(getattr(ch, "nsfw", False)), "slowmode": getattr(ch, "slowmode_delay", 0) or 0,
            "bitrate": getattr(ch, "bitrate", None), "user_limit": getattr(ch, "user_limit", None),
            "overwrites": [overwrite_to_dict(t, o) for t, o in ch.overwrites.items()]}


def make_snapshot(guild, bans=None):
    return {"v": 1, "guild": {"id": guild.id, "name": guild.name}, "created": int(time.time()),
            "roles": [role_to_dict(r) for r in guild.roles],
            "channels": [channel_to_dict(c) for c in guild.channels],
            "bans": [{"user_id": u, "reason": r} for u, r in (bans or [])]}


def plan_restore(snap, role_names, channel_keys, banned_ids):
    """เทียบ snapshot กับเซิร์ฟเวอร์ตอนนี้ -> สิ่งที่ 'ขาด' เท่านั้น (ไม่ลบ/ไม่แก้ของเดิม)

    role_names: ชื่อยศที่มีอยู่ (ตัวพิมพ์เล็ก) ; channel_keys: ชุด (ชื่อ, ชนิด) ; banned_ids: ชุด user id ที่ถูกแบนอยู่
    """
    have_roles = set(role_names)
    roles = [r for r in sorted(snap.get("roles", []), key=lambda r: r["position"])
             if not r["managed"] and not r["default"] and r["name"].lower() not in have_roles]
    chans = [c for c in snap.get("channels", []) if (c["name"], c["type"]) not in channel_keys]
    chans.sort(key=lambda c: (c["type"] != "category", c["position"]))
    bans = [b for b in snap.get("bans", []) if b["user_id"] not in banned_ids]
    return {"roles": roles, "channels": chans, "bans": bans}


# ------------------------------------------------------------------ Logging (หน้า logging)
LOG_MESSAGE, LOG_MEMBER, LOG_MOD, LOG_ROLE, LOG_CHANNEL, LOG_VOICE, LOG_INVITE = range(7)
LOG_CARDS = ("wolf-logs", "mod-logs")
LOG_FALLBACK_NAMES = {"wolf-logs": ("wolf-logs", "wolflogs", "logs", "modlogs"), "mod-logs": ("modlogs", "mod-logs", "wolf-logs", "logs")}


def log_cards_for(cfg, idx):
    return [c for c in LOG_CARDS if cfg.on("logging", f"{c}:t{idx}")]


def log_channel_ref(cfg, card):
    own = cfg.text("logging", f"{card}:s0")
    return own or cfg.text("misc", "statics:s1" if card == "mod-logs" else "statics:s0")


def trim(text, n=300):
    text = str(text or "").replace("`", "'")
    return text if len(text) <= n else text[: n - 1] + "…"
