"""ตรรกะ AutoMod (ระบบ Heat), JoinGate และตัวนับ AntiNuke — ไม่ผูกกับ discord.py เพื่อทดสอบได้ง่าย"""
import re
import time
from collections import deque
from dataclasses import dataclass, field

from cfg import Cfg

INVITE_RE = re.compile(r"(?:discord\.gg|discord(?:app)?\.com/invite)/([\w-]+)", re.I)
URL_RE = re.compile(r"https?://([^/\s?#]+)", re.I)
CUSTOM_EMOJI_RE = re.compile(r"<a?:\w+:\d+>")
UNI_EMOJI_RE = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\U0001F000-\U0001F2FF]")

# (slug ของการ์ดในหน้า Anti Spam, ชนิด)
SPAM_CARDS = (("regular-message", "regular"), ("similar-message", "similar"),
              ("characters", "chars"), ("mentions", "mentions"),
              ("emojis", "emojis"), ("attachments", "attach"))


@dataclass
class Msg:
    content: str
    mentions: int = 0
    attachments: int = 0


@dataclass
class Hit:
    name: str
    heat: float
    action: str
    duration: float
    delete: bool
    reason: str


@dataclass
class Verdict:
    hits: list = field(default_factory=list)
    heat: float = 0.0
    delete: bool = False
    punish: tuple = None  # (action, duration_seconds, reason)


def _host(h):
    h = h.lower().rsplit("@", 1)[-1].split(":")[0]
    return h[4:] if h.startswith("www.") else h


def _domain(d):
    d = d.strip().lower()
    d = re.sub(r"^https?://", "", d).lstrip("*.").split("/")[0]
    return d[4:] if d.startswith("www.") else d


def word_hit(text, strict, wild):
    low = text.lower()
    for w in strict:
        w = w.strip().lower()
        if w and re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", low):
            return w
    for w in wild:
        w = w.strip().lower()
        if w and re.search(".*?".join(re.escape(p) for p in w.split("*")), low):
            return w
    return None


class AutoMod:
    def __init__(self):
        self._heat = {}   # (gid, uid) -> (ค่า heat, เวลาล่าสุด)
        self._hist = {}   # (gid, uid) -> deque[(เวลา, ข้อความ)]

    def _add(self, key, amount, decay, now):
        v, t = self._heat.get(key, (0.0, now))
        v = max(0.0, v - decay * (now - t)) + amount
        self._heat[key] = (v, now)
        return v

    def prune(self, now=None, decay=5.0):
        now = now or time.monotonic()
        for k in [k for k, (v, t) in self._heat.items() if v - decay * (now - t) <= 0]:
            self._heat.pop(k, None)
        for k in [k for k, q in self._hist.items() if not q or now - q[-1][0] > 60]:
            self._hist.pop(k, None)

    def _hits(self, cfg, key, msg, now):
        text = msg.content or ""
        out = []
        if cfg.on("automod", "status:t1"):  # Anti Spam
            q = self._hist.setdefault(key, deque(maxlen=10))
            norm = " ".join(text.lower().split())
            for slug, kind in SPAM_CARDS:
                if not cfg.on("fspam", f"{slug}:t0"):
                    continue
                n0 = cfg.num("fspam", f"{slug}:n0")
                dur_key = f"{slug}:n2" if kind == "chars" else f"{slug}:n1"
                heat = 0.0
                if kind == "regular":
                    heat = n0
                elif kind == "similar":
                    if len(norm) >= 3 and any(n == norm and now - t <= 30 for t, n in q):
                        heat = n0
                elif kind == "chars":
                    low = sum(1 for c in text if c.islower())
                    up = sum(1 for c in text if c.isupper())
                    heat = (low * n0 + up * cfg.num("fspam", f"{slug}:n1")) / 100.0  # ต่อ 100 ตัวอักษร
                elif kind == "mentions":
                    heat = msg.mentions * n0
                elif kind == "emojis":
                    heat = (len(CUSTOM_EMOJI_RE.findall(text)) + len(UNI_EMOJI_RE.findall(text))) * n0
                elif kind == "attach":
                    heat = msg.attachments * n0
                if heat > 0:
                    out.append(Hit(slug, heat, cfg.text("fspam", f"{slug}:s0", "Warn"),
                                   cfg.seconds("fspam", dur_key), False, f"สแปม ({slug})"))
            q.append((now, norm))

        if cfg.on("finvite", "invite-links:t0"):
            allowed = {x.strip().rstrip("/").split("/")[-1].lower() for x in cfg.chips("finvite", "allowed-servers:c0")}
            if any(c.lower() not in allowed for c in INVITE_RE.findall(text)):
                out.append(Hit("invite", cfg.num("finvite", "invite-links:n0"),
                               cfg.text("finvite", "invite-links:s0", "Warn"),
                               cfg.seconds("finvite", "invite-links:n1"), True, "ลิงก์เชิญเซิร์ฟเวอร์อื่น"))

        if cfg.on("flink", "link-blacklist:t0"):
            bad = [d for d in map(_domain, cfg.chips("flink", "link-blacklist:c0")) if d]
            for h in map(_host, URL_RE.findall(text)):
                if any(h == d or h.endswith("." + d) for d in bad):
                    out.append(Hit("link", cfg.num("flink", "link-blacklist:n0"),
                                   cfg.text("flink", "link-blacklist:s0", "Warn"),
                                   cfg.seconds("flink", "link-blacklist:n1"), True, "ลิงก์ที่ถูกแบล็กลิสต์"))
                    break

        if cfg.on("fword", "word-blacklist:t0"):
            w = word_hit(text, cfg.chips("fword", "strict-words:c0"), cfg.chips("fword", "wildcard-words:c0"))
            if w:
                out.append(Hit("word", cfg.num("fword", "word-blacklist:n0"),
                               cfg.text("fword", "word-blacklist:s0", "Warn"), 0, True, "คำที่ถูกห้าม"))
        return out

    def process(self, cfg, gid, uid, msg, now=None):
        now = time.monotonic() if now is None else now
        if not cfg.on("automod", "status:t0"):
            return Verdict()
        key = (gid, uid)
        hits = self._hits(cfg, key, msg, now)
        if not hits:
            return Verdict()
        maxh = cfg.num("automod", "heat-settings:n0", 100) or 100
        decay = cfg.num("automod", "heat-settings:n1", 5)
        total = self._add(key, sum(h.heat for h in hits), decay, now)
        verdict = Verdict(hits=hits, heat=total, delete=any(h.delete for h in hits))
        if total >= maxh:
            top = max(hits, key=lambda h: h.heat)
            default = cfg.seconds("automod", "auto-timeouts:n0", 60) if cfg.on("automod", "auto-timeouts:t0") else 60
            verdict.punish = (top.action.strip().lower(), top.duration or default or 60, top.reason)
            if cfg.on("automod", "heat-settings:t0"):  # รีเซ็ต heat หลังลงโทษ
                self._heat[key] = (0.0, now)
        return verdict


class ActionCounter:
    """นับการกระทำของแอดมินต่อนาที/ชั่วโมง สำหรับ AntiNuke"""
    def __init__(self):
        self._d = {}

    def record(self, gid, uid, kind, now=None):
        now = time.monotonic() if now is None else now
        q = self._d.setdefault((gid, uid, kind), deque())
        q.append(now)
        while q and now - q[0] > 3600:
            q.popleft()
        return sum(1 for t in q if now - t <= 60), len(q)

    def reset(self, gid, uid, kind):
        self._d.pop((gid, uid, kind), None)


def nuke_exceeded(cfg, slug, minute, hour):
    if not (cfg.on("antinuke", "status:t0") and cfg.on("anfilters", f"{slug}:t0")):
        return False
    lm, lh = cfg.num("anfilters", f"{slug}:n0"), cfg.num("anfilters", f"{slug}:n1")
    return (lm > 0 and minute > lm) or (lh > 0 and hour > lh)


@dataclass
class JoinInfo:
    is_bot: bool = False
    verified_bot: bool = False
    has_avatar: bool = True
    names: list = field(default_factory=list)
    account_age: float = 0.0  # วินาที


def joingate_hits(cfg, j):
    """คืนรายการ (ชื่อฟิลเตอร์, action, เหตุผล) ที่สมาชิกใหม่เข้าข่าย"""
    p = "joingate"
    if not cfg.on(p, "general:t0"):
        return []
    act = lambda slug, d="Kick": cfg.text(p, f"{slug}:s0", d)
    out = []
    if j.is_bot:
        if cfg.on(p, "unverified-bot-additions:t0") and not j.verified_bot:
            out.append(("unverified-bot", act("unverified-bot-additions"), "บอทที่ Discord ไม่ได้ยืนยัน"))
        return out
    if cfg.on(p, "no-avatar:t0") and not j.has_avatar:
        out.append(("no-avatar", act("no-avatar"), "ไม่มีรูปโปรไฟล์"))
    if cfg.on(p, "advertising-name:t0") and any(INVITE_RE.search(n or "") for n in j.names):
        out.append(("advertising-name", act("advertising-name", "Timeout"), "ชื่อมีลิงก์เชิญ"))
    if cfg.on(p, "account-age:t0"):
        need = cfg.seconds(p, "account-age:n0")
        if need > 0 and j.account_age < need:
            out.append(("account-age", act("account-age"), "บัญชีอายุน้อยกว่าที่กำหนด"))
    if cfg.on(p, "username:t0"):
        strict, wild = cfg.chips(p, "username:c0"), cfg.chips(p, "username:c1")
        if any(word_hit(n or "", strict, wild) for n in j.names):
            out.append(("username", act("username", "Ban"), "ชื่อผู้ใช้ตรงกับรายการห้าม"))
    return out
