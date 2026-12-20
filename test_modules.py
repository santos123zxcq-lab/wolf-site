"""ทดสอบฝั่งบอท (wolf_integration + wolf_modules) ด้วย discord.py จำลอง — ไม่ต้องต่อ Discord จริง

รัน:  python test_modules.py        (ถ้าติดตั้ง discord.py จริงไว้ เทสต์นี้ยังใช้ตัวจำลองของตัวเอง; ลองในเซิร์ฟเวอร์ทดสอบด้วยก่อนใช้จริง)
"""
import asyncio
import os
import sys
import tempfile
import time
import types
from types import SimpleNamespace as NS

os.environ["WOLF_DB_PATH"] = os.path.join(tempfile.mkdtemp(), "t.sqlite3")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


# ============================================================================ discord.py จำลอง
def stub(name, **attrs):
    m = types.ModuleType(name); m.__dict__.update(attrs); sys.modules[name] = m; return m


class Forbidden(Exception): pass
class HTTPException(Exception): pass
class NotFound(Exception): pass
class Member: pass
class Role: pass
class TextChannel: pass
class CategoryChannel: pass


BITS = {"send_messages": 1 << 11, "connect": 1 << 20, "view_channel": 1 << 10, "add_reactions": 1 << 6, "embed_links": 1 << 14, "attach_files": 1 << 15}


class Permissions:
    def __init__(self, value=0, **flags):
        self.value = value
        for k, v in flags.items(): setattr(self, k, v)
    def __getattr__(self, n): return False
    def __eq__(self, o): return isinstance(o, Permissions) and self.value == o.value
    def __hash__(self): return hash(self.value)


class PermissionOverwrite:
    def __init__(self, **kw):
        self.__dict__["_v"] = {k: None for k in BITS}; self._v.update(kw)
    def __getattr__(self, n): return self.__dict__["_v"].get(n)
    def __setattr__(self, n, v):
        if n == "_v": self.__dict__[n] = v
        else: self._v[n] = v
    def is_empty(self): return all(v is None for v in self._v.values())
    def pair(self):
        return (Permissions(sum(BITS[k] for k, v in self._v.items() if v is True)),
                Permissions(sum(BITS[k] for k, v in self._v.items() if v is False)))
    @classmethod
    def from_pair(cls, allow, deny):
        o = cls()
        for k, b in BITS.items():
            if allow.value & b: o._v[k] = True
            elif deny.value & b: o._v[k] = False
        return o


class View:
    def __init__(self, timeout=None): self.timeout, self.items = timeout, []
    def add_item(self, i): self.items.append(i)

class DynamicItem:
    def __init_subclass__(cls, template=None, **kw): cls.template = template
    def __class_getitem__(cls, item): return cls
    def __init__(self, item): self.item = item

class Modal:
    def __init_subclass__(cls, title=None, **kw): cls.title = title
    def __init__(self, *a, **k): pass

ui = NS(View=View, DynamicItem=DynamicItem, Modal=Modal, Button=lambda **kw: NS(**kw), button=lambda **kw: (lambda f: f),
        TextInput=lambda **kw: NS(**kw))


class File:
    def __init__(self, fp, filename=None): self.fp, self.filename = fp, filename


class AllowedMentions:
    def __init__(self, **kw): self.kw = kw
    @classmethod
    def none(cls): return cls()


AuditLogAction = NS(ban="ban", kick="kick", channel_create="cc", channel_delete="cd", role_create="rc", role_update="ru",
                    role_delete="rd", member_role_update="mru", webhook_create="wc", webhook_delete="wd", bot_add="bot_add")
NOW = [None]
d = stub("discord", Forbidden=Forbidden, HTTPException=HTTPException, NotFound=NotFound, Member=Member, Role=Role,
         TextChannel=TextChannel, CategoryChannel=CategoryChannel, Permissions=Permissions, PermissionOverwrite=PermissionOverwrite,
         ui=ui, File=File, AllowedMentions=AllowedMentions, AuditLogAction=AuditLogAction, ButtonStyle=NS(success=1, primary=2),
         Object=lambda id: NS(id=id), Colour=lambda v: v, utils=NS(utcnow=lambda: NOW[0]))


class _Loop:
    def __init__(self, f): self.f = f
    def start(self, *a, **k): pass
    def cancel(self): pass
    def before_loop(self, f): return f

class Cog:
    @classmethod
    def listener(cls, *a, **k): return lambda f: f

class _Cmd:
    def __init__(self, func, **kw): self.func = func
    def command(self, **kw): return lambda f: _Cmd(f, **kw)
    group = command

ext = stub("discord.ext")
ext.commands = stub("discord.ext.commands", Cog=Cog, Bot=object, group=lambda **kw: (lambda f: _Cmd(f, **kw)))
ext.tasks = stub("discord.ext.tasks", loop=lambda **k: (lambda f: _Loop(f)))
d.ext = ext

import wolf_integration as WI       # noqa: E402
import wolf_modules as WM           # noqa: E402
import wolf_store as S              # noqa: E402
S.grant_seat("9", "111", "m")           # เซิร์ฟเวอร์ทดสอบ (id 111) มี Premium: ฉากเดิมทั้งหมดทดสอบฟีเจอร์ Premium; ฉากที่ 11 ทดสอบกรณีไม่มี
from datetime import datetime, timedelta, timezone  # noqa: E402

NOW[0] = datetime(2026, 12, 20, tzinfo=timezone.utc)
run = asyncio.run


# ============================================================================ โลกจำลอง
class FRole:
    def __init__(self, i, name, pos=1, perms=None, managed=False, default=False):
        self.id, self.name, self.position, self.managed, self._d = i, name, pos, managed, default
        self.permissions = Permissions(**(perms or {})); self.color = NS(value=0); self.hoist = self.mentionable = False
        self.mention = f"<@&{i}>"
    def is_default(self): return self._d
    async def edit(self, permissions=None, reason=None): self.permissions = permissions; self.edited = True
    async def delete(self, reason=None): self.deleted = True
    def __ge__(self, o): return self.position >= o.position
    def __lt__(self, o): return self.position < o.position
    def __hash__(self): return hash(self.id)


class FChan:
    def __init__(self, i, name, kind="text", category=None, topic=None):
        self.id, self.name, self.type, self.category, self.topic = i, name, NS(name=kind), category, topic
        self.category_id = category.id if category else None
        self.position, self.nsfw, self.slowmode_delay, self.bitrate, self.user_limit = i, False, 0, 64000, 0
        self.overwrites, self.sent, self.mention = {}, [], f"<#{i}>"
        self.parent = None; self.can_send = True
    def overwrites_for(self, t):
        cur = self.overwrites.get(t)
        return PermissionOverwrite(**cur._v) if cur else PermissionOverwrite()
    async def set_permissions(self, t, overwrite=None, reason=None):
        if overwrite is None: self.overwrites.pop(t, None)
        else: self.overwrites[t] = overwrite
    async def send(self, text=None, **kw):
        if not self.can_send: raise Forbidden()
        self.sent.append(text)
        return NS(id=len(self.sent) + 9000)
    def permissions_for(self, m): return NS(send_messages=self.can_send)


class FMember(Member):
    def __init__(self, guild, i, name, roles=(), admin=False, bot=False, avatar=True, created=None):
        self.guild, self.id, self.name, self.bot, self.avatar = guild, i, name, bot, avatar
        self.mention = f"<@{i}>"; self.roles = list(roles) + [guild.default_role]
        self.guild_permissions = Permissions(administrator=admin, ban_members=admin, manage_channels=admin, manage_roles=admin,
                                             kick_members=admin, moderate_members=admin, view_audit_log=admin)
        self.created_at = created or NOW[0] - timedelta(days=400); self.dms, self.kicked, self.timeout_until = [], False, None
        self.timed_out_until = None; self.global_name = self.nick = None; self.display_name = name; self.public_flags = None
    def __str__(self): return self.name
    top_role = property(lambda s: max(s.roles, key=lambda r: r.position))
    async def send(self, text, **kw): self.dms.append((text, kw))
    async def add_roles(self, *r, reason=None): self.roles += [x for x in r if x not in self.roles]
    async def remove_roles(self, *r, reason=None): self.roles = [x for x in self.roles if x not in r]
    async def edit(self, roles=None, reason=None):
        if roles is not None: self.roles = list(roles) + [self.guild.default_role]
    async def kick(self, reason=None): self.kicked = True; self.guild.removed.append(("kick", self.id))
    async def timeout(self, td, reason=None): self.timeout_until = td


class FGuild:
    def __init__(self):
        self.id, self.name, self.owner_id = 111, "TestGuild", 1
        self.default_role = FRole(111, "@everyone", 0, default=True)
        self.bot_role = FRole(900, "Wolf", 50)
        self.roles, self.channels, self._m, self.removed, self.banlist = [self.default_role, self.bot_role], [], {}, [], []
        self.me = FMember(self, 999, "Wolf", roles=[self.bot_role], admin=True, bot=True)
        self._m[999] = self.me; self.bitrate_limit = 96000; self.system_channel = None
        self._next = 5000
    # lookups
    def get_member(self, i): return self._m.get(i)
    members = property(lambda s: list(s._m.values()))
    def get_role(self, i): return next((r for r in self.roles if r.id == i), None)
    def get_channel(self, i): return next((c for c in self.channels if c.id == i), None)
    text_channels = property(lambda s: [c for c in s.channels if c.type.name == "text"])
    categories = property(lambda s: [c for c in s.channels if c.type.name == "category"])
    def add_member(self, i, name, **kw):
        m = FMember(self, i, name, **kw); self._m[i] = m; return m
    # actions
    async def ban(self, m, reason=None, delete_message_seconds=0):
        self.removed.append(("ban", m.id)); self.banlist.append(m.id)
    async def bans(self, limit=None):
        for u in self.banlist:
            yield NS(user=NS(id=u), reason="r")
    def _id(self): self._next += 1; return self._next
    async def create_role(self, name, **kw):
        r = FRole(self._id(), name, 5, perms=None); self.roles.append(r); return r
    async def create_category(self, name, overwrites=None, reason=None):
        c = FChan(self._id(), name, "category"); c.overwrites = overwrites or {}; self.channels.append(c); return c
    async def create_text_channel(self, name, category=None, overwrites=None, **kw):
        c = FChan(self._id(), name, "text", category, kw.get("topic")); c.overwrites = overwrites or {}; self.channels.append(c); return c
    async def create_voice_channel(self, name, category=None, overwrites=None, **kw):
        c = FChan(self._id(), name, "voice", category); c.overwrites = overwrites or {}; self.channels.append(c); return c


class FBot:
    def __init__(self, guild):
        self.guild, self.cogs, self.events = guild, {}, []
        self.user = NS(id=999); self.guilds = [guild]
    def get_cog(self, n): return self.cogs.get(n)
    def get_guild(self, i): return self.guild if i == self.guild.id else None
    def dispatch(self, name, *a): self.events.append((name, a))
    def add_dynamic_items(self, *a): pass
    async def wait_until_ready(self): pass


def world():
    """เซิร์ฟเวอร์ทดสอบ: เจ้าของ(1) แอดมิน(2) สมาชิก(3) และห้อง/ยศพื้นฐาน"""
    g = FGuild()
    g.owner = g.add_member(1, "owner", admin=True)
    g.admin = g.add_member(2, "admin", admin=True)
    g.member = g.add_member(3, "member")
    g.mod = g.add_member(4, "mod", admin=False)
    g.role_member = FRole(300, "Member", 5); g.role_quar = FRole(301, "Muted", 5); g.role_admin = FRole(302, "Admin", 6, perms={"administrator": True})
    g.roles += [g.role_member, g.role_quar, g.role_admin]
    g.cat = FChan(10, "Info", "category")
    g.general = FChan(11, "general", "text", g.cat); g.rules = FChan(12, "rules", "text", g.cat)
    g.voice = FChan(13, "lobby", "voice", g.cat); g.logs = FChan(14, "wolf-logs", "text"); g.modlogs = FChan(15, "modlogs", "text")
    g.verify = FChan(16, "verify", "text")
    g.channels += [g.cat, g.general, g.rules, g.voice, g.logs, g.modlogs, g.verify]
    bot = FBot(g)
    core, mods = WI.WolfIntegration(bot), WM.WolfModules(bot)
    bot.cogs.update({"WolfIntegration": core, "WolfModules": mods})
    return g, bot, core, mods


def save(g, page, **k):
    S.save_page(g.id, page, {"k": k})
    for c in (WI.WolfIntegration,):
        pass


def fresh(core, g):
    core._cfg_cache.clear(); core._wl_cache.clear()


def msg(g, author, text, channel=None):
    return NS(guild=g, author=author, content=text, mentions=[], role_mentions=[], attachments=[], webhook_id=None,
              channel=channel or g.general, deleted=[], delete=None)


async def process(core, g, m):
    m.delete = lambda: _del(m)
    await core.on_message(m)
    return m


async def _del(m): m.deleted.append(1)


INVITE = "join discord.gg/abc123"
AM = {"status:t0": 1, "status:t1": 1}
FINV = {"invite-links:t0": 1, "invite-links:n0": {"v": 100, "u": -1}, "invite-links:n1": {"v": 60, "u": 1},
        "invite-links:s0": "Kick", "allowed-servers:c0": []}


def spam_setup(g):
    save(g, "automod", **{"status:t0": 1, "status:t1": 1, "heat-settings:n0": {"v": 100, "u": -1}, "heat-settings:n1": {"v": 5, "u": -1}})
    save(g, "finvite", **FINV)


# ============================================================================ 1) AutoMod: แอดมินถูกข้าม, Whitelist ทำงาน, สมาชิกทั่วไปยังถูกลงโทษ
g, bot, core, mods = world(); spam_setup(g); fresh(core, g)
m = run(process(core, g, msg(g, g.member, INVITE)))
assert m.deleted and g.member.kicked, "regular member is still punished"
for who in (g.admin, g.owner):
    m = run(process(core, g, msg(g, who, INVITE)))
    assert not m.deleted and not who.kicked, "administrators are skipped by AutoMod"

g, bot, core, mods = world(); spam_setup(g)
save(g, "amwhite", **{"members:c0": ["3"], "roles:s0": "", "channels:s0": "", "categories:s0": ""}); fresh(core, g)
m = run(process(core, g, msg(g, g.member, INVITE)))
assert m.deleted, "tiny id (3) is not a snowflake -> must NOT whitelist"      # ref_id ต้องเป็นเลข 15+ หลัก
g.member.kicked = False
save(g, "amwhite", **{"members:c0": ["3"], "roles:s0": "Member", "channels:s0": "", "categories:s0": ""}); fresh(core, g)
g.member.roles.append(g.role_member)
m = run(process(core, g, msg(g, g.member, INVITE)))
assert not m.deleted and not g.member.kicked, "role whitelist (name from the dashboard)"
g.member.roles.remove(g.role_member); g.member.kicked = False
save(g, "amwhite", **{"members:c0": [], "roles:s0": "", "channels:s0": "", "categories:s0": "Info"}); fresh(core, g)
m = run(process(core, g, msg(g, g.member, INVITE, g.general)))
assert not m.deleted, "category whitelist covers the channels inside it"
m = run(process(core, g, msg(g, g.member, INVITE, g.logs)))
assert m.deleted, "...but not channels outside the category"
S.kv_set(g.id, "whitelist", {"channels": [g.logs.id]}); fresh(core, g)
m = run(process(core, g, msg(g, g.member, INVITE, g.logs)))
assert not m.deleted, "!wolf whitelist add #channel"
print("AutoMod: admins skipped, whitelist (web + command): OK")

# ============================================================================ 2) แอดมินทำอันตราย -> แจ้งเตือน ไม่ลงโทษ; สมาชิกทั่วไป -> ลงโทษ
def audit(g, who, action):
    return NS(guild=g, user=who, action=action)


g, bot, core, mods = world()
save(g, "antinuke", **{"status:t0": 1})
save(g, "anfilters", **{"channel-deletions:t0": 1, "channel-deletions:n0": {"v": 2, "u": -1}, "channel-deletions:n1": {"v": 0, "u": -1}})
fresh(core, g)
for _ in range(2):
    run(core.on_audit_log_entry_create(audit(g, g.admin, AuditLogAction.channel_delete)))
assert not g.logs.sent and not g.owner.dms, "within the limit: normal admin work is not noisy"
run(core.on_audit_log_entry_create(audit(g, g.admin, AuditLogAction.channel_delete)))
assert g.logs.sent and "ลบห้อง" in g.logs.sent[0] and "ไม่ได้ลงโทษ" in g.logs.sent[0], "alert in the Wolf logs channel"
assert g.owner.dms and g.admin.roles == [g.default_role] and g.admin.timeout_until is None, "owner is DMed; the admin is NOT punished"
assert not g.admin.dms, "the suspected admin is not told"
n = len(g.logs.sent)
for _ in range(3):
    run(core.on_audit_log_entry_create(audit(g, g.admin, AuditLogAction.channel_delete)))
assert len(g.logs.sent) == n, "cooldown: no alert spam"
# สมาชิกที่ไม่ใช่แอดมิน (มี Manage Channels ผ่านยศ) ยังโดนลงโทษตามเดิม
g.mod.guild_permissions = Permissions(manage_channels=True)
g.mod.roles.append(FRole(400, "Staff", 5, perms={"manage_channels": True})); g.roles.append(g.mod.roles[-1])
for _ in range(3):
    run(core.on_audit_log_entry_create(audit(g, g.mod, AuditLogAction.channel_delete)))
assert len(g.mod.roles) == 1 or g.mod.timeout_until is not None, "non-admin: AntiNuke still punishes (role removed or timeout)"
# เจ้าของไม่ถูกนับ/ไม่ถูกแจ้ง
before = len(g.logs.sent)
for _ in range(5):
    run(core.on_audit_log_entry_create(audit(g, g.owner, AuditLogAction.channel_delete)))
assert len(g.logs.sent) == before
print("admin watch (alert, no punishment, cooldown) + non-admin AntiNuke: OK")

# ============================================================================ 3) Logging
g, bot, core, mods = world()
save(g, "logging", **{"wolf-logs:t0": 1, "wolf-logs:s0": "💬 ・wolf-logs", "mod-logs:t0": 0, "mod-logs:t2": 1, "mod-logs:s0": "🛡️ ・modlogs"}); fresh(core, g)
mm = msg(g, g.member, "secret text", g.general)
run(mods.on_message_delete(mm))
assert g.logs.sent and "secret text" in g.logs.sent[0] and not g.modlogs.sent, "Wolf Logs gets message events; label with emoji resolves"
run(mods.on_message_edit(NS(content="a"), NS(guild=g, author=g.member, content="b", channel=g.general)))
assert len(g.logs.sent) == 2
run(mods.on_member_ban(g, NS(id=77, __str__=lambda s: "u")))
assert g.modlogs.sent, "ban goes to Mod Logs (its switch is on)"
run(mods.on_voice_state_update(g.member, NS(channel=None), NS(channel=g.voice)))
assert len(g.logs.sent) == 2, "voice switch is off -> nothing"
bot_msg = msg(g, NS(bot=True, mention="x"), "bot says")
run(mods.on_message_delete(bot_msg)); assert len(g.logs.sent) == 2, "bots are not logged"
g.logs.can_send = False
run(mods.on_message_delete(mm))                      # ห้องส่งไม่ได้ -> ไม่พัง
print("logging: switches, channel resolution, failures: OK")

# ============================================================================ 4) Verification
def vsetup(g, **over):
    k = {"general:t0": 1, "general:t1": 1, "general:t2": 0, "general:t3": 1, "general:s0": "Everyone", "general:s1": "Kick",
         "general:s2": "Wolf Captcha (DMs)", "general:n0": {"v": 2, "u": 1}, "general:s3": "verify"}
    k.update(over); save(g, "verification", **k)
    save(g, "misc", **{"statics:s2": "Muted", "statics:s3": "Member"})


g, bot, core, mods = world(); vsetup(g); fresh(core, g)
newbie = g.add_member(20, "newbie", avatar=True)
run(mods.on_member_join(newbie))
assert g.role_quar in newbie.roles and newbie.dms, "quarantined and DMed a captcha button"
assert S.kv_get(g.id, "verif:20")["deadline"] > time.time(), "deadline stored"
run(mods.start_verification(NS(user=newbie, response=NS(send_message=None)), g.id)) if False else None
sent = []
async def respond(m, **kw): sent.append((m, kw))
inter = NS(user=newbie, response=NS(send_message=respond))
run(mods.start_verification(inter, g.id))
assert "file" in sent[-1][1] and sent[-1][1].get("ephemeral"), "captcha image sent privately"
answer = mods.pending[(g.id, 20)]["answer"]
run(mods.submit_code(inter, g.id, "WRONG1"))
assert "ไม่ถูกต้อง" in sent[-1][0] and g.role_quar in newbie.roles
run(mods.submit_code(inter, g.id, answer.lower()))
assert "สำเร็จ" in sent[-1][0] and g.role_member in newbie.roles and g.role_quar not in newbie.roles
assert S.kv_get(g.id, "verif:20") is None, "pending record cleared"
run(mods.start_verification(inter, g.id)); assert "ยืนยันตัวตนแล้ว" in sent[-1][0], "already verified members get no new captcha"
tries = g.add_member(30, "tries"); run(mods.on_member_join(tries)); inter3 = NS(user=tries, response=NS(send_message=respond))
run(mods.start_verification(inter3, g.id))
for _ in range(3):
    run(mods.submit_code(inter3, g.id, "!!"))
assert (g.id, 30) not in mods.pending and "3 ครั้ง" in sent[-1][0] and g.role_member not in tries.roles, "3 wrong tries -> need a new captcha"

# หมดเวลา -> Kick
slow = g.add_member(21, "slow"); run(mods.on_member_join(slow))
S.kv_set(g.id, "verif:21", {"deadline": time.time() - 1})
run(WM.WolfModules.verif_sweep.f(mods))
assert slow.kicked and ("kick", 21) in g.removed and S.kv_get(g.id, "verif:21") is None
vsetup(g, **{"general:s1": "Keep Unverified"}); fresh(core, g)
keep = g.add_member(22, "keep"); run(mods.on_member_join(keep)); S.kv_set(g.id, "verif:22", {"deadline": time.time() - 1})
run(WM.WolfModules.verif_sweep.f(mods)); assert not keep.kicked and g.role_quar in keep.roles

# Instant Access / suspicious-only / ปิดระบบ / บอท
vsetup(g, **{"general:s2": "Instant Access"}); fresh(core, g)
inst = g.add_member(23, "inst"); run(mods.on_member_join(inst)); assert g.role_member in inst.roles and g.role_quar not in inst.roles
vsetup(g, **{"general:s0": "Suspicious Members"}); fresh(core, g)
ok_user = g.add_member(24, "ok"); run(mods.on_member_join(ok_user)); assert g.role_quar not in ok_user.roles, "not suspicious -> left alone"
sus = g.add_member(25, "sus", avatar=None); run(mods.on_member_join(sus)); assert g.role_quar in sus.roles
vsetup(g, **{"general:t0": 0}); fresh(core, g)
off = g.add_member(26, "off"); run(mods.on_member_join(off)); assert off.roles == [g.default_role]
# set roles instead of adding
vsetup(g, **{"general:t2": 1, "general:s2": "Instant Access"}); fresh(core, g)
st = g.add_member(27, "set", roles=[g.role_quar]); run(mods.on_member_join(st)); assert g.role_member in st.roles and g.role_quar not in st.roles
# ความปลอดภัย: ยศ Admin ห้ามถูกแจกเป็น Main Role
save(g, "misc", **{"statics:s2": "Muted", "statics:s3": "Admin"}); vsetup(g, **{"general:s2": "Instant Access"}); save(g, "misc", **{"statics:s2": "Muted", "statics:s3": "Admin"}); fresh(core, g)
evil = g.add_member(28, "evil"); run(mods.on_member_join(evil)); assert g.role_admin not in evil.roles, "never hand out a role with administrator"
# DM ปิด -> ใช้ห้องยืนยัน
vsetup(g); fresh(core, g)
async def no_dm(text, **kw): raise Forbidden()
closed = g.add_member(29, "closed"); closed.send = no_dm
run(mods.on_member_join(closed)); assert g.verify.sent and "<@29>" in g.verify.sent[-1], "closed DMs -> prompt in the verification channel"
# panel
g.verify.sent.clear(); S.kv_del(g.id, "vpanel"); vsetup(g, **{"general:s2": "Wolf Captcha (Channel)"}); fresh(core, g)
run(mods.reconcile_guild(g)); assert len(g.verify.sent) == 1 and S.kv_get(g.id, "vpanel")
run(mods.reconcile_guild(g)); assert len(g.verify.sent) == 1, "panel is posted once"
print("verification: DM/channel/instant/suspicious/fail action/safety: OK")

# ============================================================================ 5) Lockdown
g, bot, core, mods = world()
g.general.overwrites[g.default_role] = PermissionOverwrite(send_messages=True)       # เดิม: allow
g.rules.overwrites[g.default_role] = PermissionOverwrite(send_messages=False)        # เดิม: deny
trusted = FRole(310, "Trusted", 5); g.roles.append(trusted)
LK = {"_:t0": 1, "_:t1": 0, "_:t2": 0, "_:t3": 0, "lockdown-settings:t0": 1, "lockdown-settings:t1": 0, "lockdown-settings:t2": 0,
      "lockdown-settings:n0": {"v": 0, "u": 1}, "lockdown-settings:s0": "Trusted", "lockdown-settings:c0": ["modlogs", "wolf-logs", "verify"]}
save(g, "lockdown", **LK); fresh(core, g)
run(mods.reconcile_guild(g))
assert g.general.overwrites[g.default_role].send_messages is False and g.general.overwrites[trusted].send_messages is True
ov = lambda c: {k: v for k, v in c.overwrites.items() if getattr(k, "name", "") != "Quarantine"}
assert ov(g.logs) == {} and ov(g.modlogs) == {}, "ignored channels are untouched (apart from the quarantine seal)"
assert ov(g.voice) == {}, "voice not locked unless asked"
assert g.general.sent and "ล็อก" in g.general.sent[0], "announcement"
run(mods.reconcile_guild(g)); assert len(g.general.sent) == 1, "no re-lock loop"
save(g, "lockdown", **{**LK, "_:t0": 0}); fresh(core, g)
run(mods.reconcile_guild(g))
assert g.general.overwrites[g.default_role].send_messages is True, "original allow restored"
assert g.rules.overwrites[g.default_role].send_messages is False, "original deny kept"
assert trusted not in g.general.overwrites, "temporary role overwrite removed"
assert S.kv_get(g.id, "lock:state").get("locked") is None

# ตั้งเวลา: ครบเวลาแล้วปิดสวิตช์เองและเขียนกลับเว็บ (ทั้ง k และอาเรย์ t)
web = {"t": [1, 0, 0, 0, 1, 0, 0], "n": [1], "i": [], "s": [["Trusted", 0]], "c": [[]], "l": [], "u": [1], "h": {}, "k": {**LK, "lockdown-settings:n0": {"v": 1, "u": 1}}}
S.save_page(g.id, "lockdown", web); fresh(core, g)
run(mods.reconcile_guild(g)); assert g.general.overwrites[g.default_role].send_messages is False
st = S.kv_get(g.id, "lock:state"); st["since"]["channels"] = time.time() - 120; S.kv_set(g.id, "lock:state", st); fresh(core, g)
run(mods.reconcile_guild(g))
page = S.get_pages(g.id)["lockdown"]
assert page["t"][0] == 0 and page["k"]["_:t0"] == 0, "switch turned off in the dashboard data"
fresh(core, g); run(mods.reconcile_guild(g))
assert g.general.overwrites[g.default_role].send_messages is True, "unlocked after the duration"

# Kick/Ban New Members
g2, bot2, core2, mods2 = world(); save(g2, "lockdown", **{**LK, "_:t0": 0, "_:t2": 1}); fresh(core2, g2)
j = g2.add_member(40, "joiner"); run(mods2.on_member_join(j)); assert j.kicked
save(g2, "lockdown", **{**LK, "_:t0": 0, "_:t3": 1}); fresh(core2, g2)
j2 = g2.add_member(41, "joiner2"); run(mods2.on_member_join(j2)); assert ("ban", 41) in g2.removed
# Server Roles: ยศใหม่ที่คนอื่นสร้างถูกลบ, เจ้าของไม่ถูกแตะ
save(g2, "lockdown", **{**LK, "_:t0": 0, "_:t1": 1}); fresh(core2, g2)
newr = FRole(555, "evil", 3); g2.roles.append(newr)
deleted = []
async def rdel(reason=None): deleted.append(newr.id); g2.roles.remove(newr)
newr.delete = rdel
run(mods2.on_audit_log_entry_create(NS(guild=g2, user=g2.admin, action=AuditLogAction.role_create, target=newr)))
assert deleted == [555]
newr2 = FRole(556, "mine", 3); g2.roles.append(newr2); newr2.delete = rdel
run(mods2.on_audit_log_entry_create(NS(guild=g2, user=g2.owner, action=AuditLogAction.role_create, target=newr2)))
assert deleted == [555], "the owner can still create roles"
print("lockdown: lock/restore, ignored channels/role, duration, kick/ban joins, roles: OK")

# ============================================================================ 6) Raid -> auto lockdown (+ เขียนกลับเว็บ)
g, bot, core, mods = world()
save(g, "jraid", **{"join-raid:t0": 1, "join-raid:t1": 0, "join-raid:t2": 1})
S.save_page(g.id, "lockdown", {"t": [0] * 7, "n": [30], "i": [], "s": [["", 1]], "c": [[]], "l": [], "u": [1], "h": {},
                               "k": {k: (0 if k.endswith(("t0", "t1", "t2", "t3")) else v) for k, v in LK.items()}}); fresh(core, g)
mods.raid = WM.RaidDetector(joins=3, window=10)
for i in range(3):
    run(mods.on_member_join(g.add_member(60 + i, f"r{i}")))
assert any(e[0] == "wolf_alert" for e in bot.events), "raid alert"
assert S.get_pages(g.id)["lockdown"]["k"]["_:t2"] == 1, "Kick New Members switched on in the dashboard data"
print("raid detection -> lockdown: OK")

# ============================================================================ 7) Backups
g, bot, core, mods = world()
g.general.overwrites[g.default_role] = PermissionOverwrite(send_messages=False)
g.banlist.append(777)
save(g, "backups", **{"backups:t0": 1, "backups:t1": 0, "backups:t2": 1, "backups:t3": 1}); fresh(core, g)
replies = []
class Ctx:
    def __init__(self, author): self.guild, self.author, self.channel = g, author, g.general
    async def send(self, text=None, **kw): replies.append(text)
run(WM.WolfModules.backup_create.func(mods, Ctx(g.admin)))
assert "สำรองข้อมูลแล้ว" in replies[-1]
bid = S.list_backups(g.id)[0]["id"]; snap = S.get_backup(g.id, bid)
assert snap["bans"][0]["user_id"] == 777 and any(c["name"] == "general" for c in snap["channels"])
# ทำลายเซิร์ฟเวอร์แล้วโหลดกลับ
g.channels = [c for c in g.channels if c.name not in ("general", "Info")]; g.roles.remove(g.role_member); g.banlist.clear()
run(WM.WolfModules.backup_load.func(mods, Ctx(g.admin), bid, "confirm")); assert "เจ้าของ" in replies[-1]
run(WM.WolfModules.backup_load.func(mods, Ctx(g.owner), bid, "")); assert "confirm" in replies[-1] and not [c for c in g.channels if c.name == "general"], "needs confirm"
run(WM.WolfModules.backup_load.func(mods, Ctx(g.owner), bid, "confirm"))
names = {(c.name, c.type.name) for c in g.channels}
assert ("general", "text") in names and ("Info", "category") in names and any(r.name == "Member" for r in g.roles) and 777 in g.banlist, replies[-1]
new_general = next(c for c in g.channels if c.name == "general")
assert new_general.overwrites[g.default_role].send_messages is False and new_general.category_id == next(c for c in g.channels if c.name == "Info").id
nch = len(g.channels); run(WM.WolfModules.backup_load.func(mods, Ctx(g.owner), bid, "confirm")); assert len(g.channels) == nch, "restore is additive/idempotent"
# สวิตช์ปิด -> ใช้ไม่ได้
save(g, "backups", **{"backups:t0": 0, "backups:t1": 0, "backups:t2": 0, "backups:t3": 0}); fresh(core, g)
run(WM.WolfModules.backup_create.func(mods, Ctx(g.admin))); assert "ยังไม่ได้เปิด" in replies[-1]
# รายวัน
save(g, "backups", **{"backups:t0": 0, "backups:t1": 1, "backups:t2": 0, "backups:t3": 0}); fresh(core, g)
S.kv_set(g.id, "backup:last", int(time.time()) - 90000); n0 = len(S.list_backups(g.id))
run(mods.reconcile_guild(g)); assert len(S.list_backups(g.id)) == n0 + 1
run(mods.reconcile_guild(g)); assert len(S.list_backups(g.id)) == n0 + 1, "once per day"
print("backups: create/list/restore (additive, owner+confirm)/daily: OK")

# ============================================================================ 8) คำสั่ง status + ความปลอดภัยของ !wolf set
g, bot, core, mods = world(); vsetup(g); fresh(core, g); replies.clear()
run(WM.WolfModules.status.func(mods, Ctx(g.admin)))
assert "Wolf status" in replies[-1] and "Main role: Member" in replies[-1]
assert run(mods.cog_check(Ctx(g.admin))) and not run(mods.cog_check(Ctx(g.member))), "only administrators use !wolf"
print("status command + permission check: OK")

# ============================================================================ 9) !wolf setup
g = FGuild(); g.add_member(1, "owner", admin=True)          # เซิร์ฟเวอร์เปล่า: ไม่มีห้อง/ยศเลย
bot = FBot(g); core, mods = WI.WolfIntegration(bot), WM.WolfModules(bot); bot.cogs.update({"WolfIntegration": core, "WolfModules": mods})
replies = []
class Ctx2:
    def __init__(self): self.guild, self.author, self.channel = g, g._m[1], None
    async def send(self, text=None, **kw): replies.append(text)
run(WM.WolfModules.setup_cmd.func(mods, Ctx2()))
names = {(c.name, c.type.name) for c in g.channels}
assert {("wolf-logs", "text"), ("modlogs", "text"), ("verify", "text")} <= names and {r.name for r in g.roles} >= {"Member", "Unverified"}
logs = next(c for c in g.channels if c.name == "wolf-logs")
assert logs.overwrites[g.default_role].view_channel is False and logs.overwrites[g.me].send_messages is True, "logs hidden from everyone, bot can write"
ver = next(c for c in g.channels if c.name == "verify")
mem = next(r for r in g.roles if r.name == "Member")
assert ver.overwrites[g.default_role].send_messages is False and ver.overwrites[mem].view_channel is False
assert "สร้างใหม่" in replies[-1] and "ขั้นต่อไป" in replies[-1]
assert mods.find_roles(g, "main-role", "")[0].name == "Member" and mods.find_roles(g, "quarantine-role", "")[0].name == "Unverified"
assert mods.find_channel(g, "verify-channel", "").name == "verify" and mods.log_channel(g, mods.cfg(g.id), "mod-logs").name == "modlogs"
n_ch, n_roles = len(g.channels), len(g.roles)
run(WM.WolfModules.setup_cmd.func(mods, Ctx2()))
assert len(g.channels) == n_ch and len(g.roles) == n_roles and "ใช้ของเดิม" in replies[-1], "idempotent: second run reuses everything"
g.me.guild_permissions = Permissions(manage_channels=False, manage_roles=True)
run(WM.WolfModules.setup_cmd.func(mods, Ctx2())); assert "Manage Channels" in replies[-1]
print("!wolf setup: creates, hides logs, idempotent, wires overrides, checks permissions: OK")

# ============================================================================ 10) ยศกักกัน: สร้างเองตอนบอทเข้า, ปิดทุกห้อง, กักกันคนยกระดับสิทธิ์
A = AuditLogAction
g, bot, core, mods = world()
run(mods.on_guild_join(g))
q = next(r for r in g.roles if r.name == "Quarantine")
assert S.kv_get(g.id, "qrole") == q.id and q.permissions.value == 0, "role created automatically when the bot joins, with no permissions"
assert all(c.overwrites_for(q).view_channel is False and c.overwrites_for(q).send_messages is False for c in g.channels), "denied in every channel"
late = FChan(77, "new-room"); late.guild = g; g.channels.append(late); run(mods.on_guild_channel_create(late))
assert late.overwrites_for(q).view_channel is False, "channels created later are sealed too"
g.roles.remove(q); run(mods.reconcile_guild(g)); assert any(r.name == "Quarantine" for r in g.roles), "re-created if someone deletes it"
q = next(r for r in g.roles if r.name == "Quarantine")

# (1) แฮก @everyone ให้มีสิทธิ์ Administrator
hacker = g.add_member(80, "hacker", roles=[g.role_member, g.role_quar])
before, after = Permissions(administrator=False), Permissions(administrator=True)
run(mods.on_audit_log_entry_create(NS(guild=g, user=hacker, action=A.role_update, target=g.default_role, before=NS(permissions=before), after=NS(permissions=after))))
assert g.default_role.permissions == before, "@everyone permissions reverted"
assert [r for r in hacker.roles if not r.is_default()] == [q], "all roles removed, only the quarantine role remains"
assert S.kv_get(g.id, "qrt:80")["roles"] == [g.role_member.id, g.role_quar.id]
assert any("ยกระดับสิทธิ์" in x for x in g.logs.sent) and g.owner.dms, "owner + log channel alerted"
# แก้สิทธิ์ @everyone ที่ไม่เสี่ยง ไม่ถูกแตะ
calm = g.add_member(81, "calm", roles=[g.role_member])
run(mods.on_audit_log_entry_create(NS(guild=g, user=calm, action=A.role_update, target=g.default_role, before=NS(permissions=Permissions()), after=NS(permissions=Permissions(send_messages=True)))))
assert g.role_member in calm.roles
# เจ้าของ / คนที่ไว้ใจ / บอท ไม่ถูกกักกัน
run(mods.on_audit_log_entry_create(NS(guild=g, user=g.owner, action=A.role_update, target=g.default_role, before=NS(permissions=before), after=NS(permissions=after))))
assert q not in g.owner.roles
S.kv_set(g.id, "trusted", [calm.id])
run(mods.on_audit_log_entry_create(NS(guild=g, user=calm, action=A.role_update, target=g.default_role, before=NS(permissions=before), after=NS(permissions=after))))
assert q not in calm.roles and g.role_member in calm.roles, "trusted admins are exempt"
S.kv_set(g.id, "trusted", [])

# (2) แอบให้ยศ Administrator กับคนอื่น -> ย้อนกลับ + กักกันทั้งคนให้และคนรับ
giver = g.add_member(82, "giver", roles=[g.role_member], admin=True); friend = g.add_member(83, "friend", roles=[g.role_member, g.role_admin])
run(mods.on_audit_log_entry_create(NS(guild=g, user=giver, action=A.member_role_update, target=friend, before=NS(roles=[]), after=NS(roles=[g.role_admin]))))
assert [r for r in giver.roles if not r.is_default()] == [q] and [r for r in friend.roles if not r.is_default()] == [q]
mild = g.add_member(84, "mild", roles=[g.role_member]); pal = g.add_member(85, "pal", roles=[g.role_member, g.role_quar])
run(mods.on_audit_log_entry_create(NS(guild=g, user=mild, action=A.member_role_update, target=pal, before=NS(roles=[]), after=NS(roles=[g.role_quar]))))
assert g.role_member in mild.roles, "giving an ordinary role is fine"

# (3) สร้างยศใหม่ที่มี Administrator
mk = g.add_member(86, "maker", roles=[g.role_member], admin=True); evil = FRole(990, "super", 3, perms={"administrator": True}); g.roles.append(evil)
run(mods.on_audit_log_entry_create(NS(guild=g, user=mk, action=A.role_create, target=evil)))
assert getattr(evil, "deleted", False) and q in mk.roles and g.role_member not in mk.roles

# (4) ปล่อยตัว: คืนยศเดิม
replies = []
class Ctx3:
    def __init__(self, author): self.guild, self.author, self.channel = g, author, g.general
    async def send(self, text=None, **kw): replies.append(text)
run(WM.WolfModules.release_cmd.func(mods, Ctx3(g.owner), hacker))
assert q not in hacker.roles and g.role_member in hacker.roles and S.kv_get(g.id, "qrt:80") is None, replies[-1]
run(WM.WolfModules.release_cmd.func(mods, Ctx3(g.owner), hacker)); assert "ไม่ได้ถูกกักกัน" in replies[-1]
# กักกันด้วยมือ / ห้ามแตะเจ้าของ / !wolf trust เฉพาะเจ้าของ
run(WM.WolfModules.quarantine_cmd.func(mods, Ctx3(g.owner), calm)); assert q in calm.roles
run(WM.WolfModules.quarantine_cmd.func(mods, Ctx3(g.admin), g.owner)); assert q not in g.owner.roles and "ไม่ได้" in replies[-1]
run(WM.WolfModules.trust_add.func(mods, Ctx3(g.admin), calm)); assert "เจ้าของ" in replies[-1] and not S.kv_get(g.id, "trusted")
run(WM.WolfModules.trust_add.func(mods, Ctx3(g.owner), calm)); assert S.kv_get(g.id, "trusted") == [calm.id]
# ยศสูงกว่าบอท: ถอดเท่าที่ทำได้ + แจ้งเตือนว่ากักกันไม่สมบูรณ์
top = FRole(991, "TopBoss", 99); g.roles.append(top); boss = g.add_member(87, "boss", roles=[top, g.role_member], admin=True)
real_edit = FMember.edit
async def deny_edit(self, roles=None, reason=None): raise Forbidden()
FMember.edit = deny_edit
run(mods.quarantine(g, boss, "test")); FMember.edit = real_edit
assert q in boss.roles and g.role_member not in boss.roles and top in boss.roles and any("ไม่สมบูรณ์" in x for x in g.logs.sent)
print("quarantine role: auto-create, sealed channels, @everyone/admin-role/role-create guard, trust, release, partial: OK")

# ============================================================================ 11) !wolf gate
g = FGuild(); owner = g.add_member(1, "owner", admin=True)
for i, n in ((10, "general"), (11, "rules")): g.channels.append(FChan(i, n))
g.channels.append(FChan(12, "staff-only"))
g.channels[-1].overwrites[g.default_role] = PermissionOverwrite(view_channel=False)
old_a, old_b = g.add_member(50, "old_a"), g.add_member(51, "old_b")
bot = FBot(g); core, mods = WI.WolfIntegration(bot), WM.WolfModules(bot); bot.cogs.update({"WolfIntegration": core, "WolfModules": mods})
replies = []
class Ctx4:
    def __init__(self): self.guild, self.author, self.channel = g, owner, g.channels[0]
    async def send(self, text=None, **kw): replies.append(text)
run(WM.WolfModules.gate_on.func(mods, Ctx4(), "confirm")); assert "setup" in replies[-1], "needs !wolf setup first"
run(WM.WolfModules.setup_cmd.func(mods, Ctx4()))
mem = next(r for r in g.roles if r.name == "Member"); verify = next(c for c in g.channels if c.name == "verify")
run(WM.WolfModules.gate_on.func(mods, Ctx4(), "")); assert "gate on confirm" in replies[-1] and g.channels[0].overwrites.get(g.default_role) is None, "preview only"
run(WM.WolfModules.gate_on.func(mods, Ctx4(), "confirm"))
assert mem in old_a.roles and mem in old_b.roles, "existing members get Member first (no lock-out)"
gen = next(c for c in g.channels if c.name == "general")
assert gen.overwrites[g.default_role].view_channel is False and gen.overwrites[mem].view_channel is True
assert verify.overwrites[g.default_role].view_channel is None and verify.overwrites[g.default_role].send_messages is False, "verify channel stays visible"
assert not any(c.name in ("wolf-logs", "modlogs") and c.overwrites[g.default_role].view_channel is not False for c in g.channels)
priv = next(c for c in g.channels if c.name == "staff-only"); assert mem not in priv.overwrites, "already-private channels are not opened up"
run(WM.WolfModules.gate_off.func(mods, Ctx4()))
assert g.default_role not in gen.overwrites and mem not in gen.overwrites, "original permissions restored"
assert priv.overwrites[g.default_role].view_channel is False and S.kv_get(g.id, "gate") is None
print("gate: members granted first, channels hidden/restored, verify+private channels respected: OK")

# ============================================================================ 11) Premium: ไม่มีที่นั่ง (ไม่ได้จ่าย/หมดอายุ) = Backups / Verification / Lockdown ใช้ไม่ได้
g, bot, core, mods = world(); vsetup(g); save(g, "lockdown", **{**LK, "_:t0": 0, "_:t2": 1}); fresh(core, g); replies.clear()
S.revoke_seat(guild_id="111"); mods._prem_cache.clear()
assert not mods.premium(g.id)
j = g.add_member(60, "freeloader"); run(mods.on_member_join(j))
assert not j.kicked and not j.dms and g.role_quar not in j.roles, "ไม่มี Premium: Lockdown เตะ/Verification กักกัน ไม่ทำงาน"
for cmd, feature in ((WM.WolfModules.backup_create, "Backups"), (WM.WolfModules.lock_cmd, "Lockdown"), (WM.WolfModules.verify_panel, "Verification")):
    before = len(replies); run(cmd.func(mods, Ctx(g.admin)))
    assert len(replies) == before + 1 and "Premium" in replies[-1] and feature in replies[-1], feature
run(WM.WolfModules.backup_load.func(mods, Ctx(g.owner), 1, "confirm")); assert "Premium" in replies[-1]
n0 = len(S.list_backups(g.id)); save(g, "backups", **{"backups:t0": 1, "backups:t1": 1, "backups:t2": 1, "backups:t3": 1}); fresh(core, g)
S.kv_set(g.id, "backup:last", int(time.time()) - 90000); run(mods.reconcile_guild(g)); assert len(S.list_backups(g.id)) == n0, "สำรองรายวันไม่ทำงานเมื่อไม่มี Premium"
newr = FRole(556, "evil2", 3); g.roles.append(newr); newr.deleted = False
run(mods.lockdown_roles(NS(guild=g, action=d.AuditLogAction.role_create, user=g.member, target=newr))) if hasattr(d, "AuditLogAction") else None
assert not newr.deleted, "Lockdown (Server Roles) ไม่ทำงานเมื่อไม่มี Premium"
# คนที่ค้างรอยืนยันตอน Premium หมด: กดปุ่มแล้วถูกปล่อยเข้า / sweep ไม่เตะ
S.kv_set(g.id, "verif:60", {"deadline": time.time() - 1}); S.kv_set(g.id, "verif:61", {"deadline": time.time() + 600})
p2 = g.add_member(61, "pending2"); sent = []
async def respond2(m, **kw): sent.append(m)
run(mods.start_verification(NS(user=p2, response=NS(send_message=respond2)), g.id))
assert S.kv_get(g.id, "verif:61") is None and "Premium" in sent[-1], "กดปุ่มตอนไม่มี Premium = ปล่อยเข้า"
run(mods.verif_sweep.f(mods)); assert not j.kicked and S.kv_get(g.id, "verif:60") is None, "sweep ไม่เตะคนที่ยังไม่ยืนยันเมื่อไม่มี Premium"
run(WM.WolfModules.status.func(mods, Ctx(g.admin))); assert "Premium: ไม่มี" in replies[-1]
# จ่ายแล้ว (ที่นั่งเกิดขึ้น) -> ใช้ได้ทันทีที่แคชหมด
S.grant_seat("9", "111", "m"); mods._prem_cache.clear(); assert mods.premium(g.id)
run(WM.WolfModules.status.func(mods, Ctx(g.admin))); assert "Premium: ใช้งานอยู่" in replies[-1]

# Premium หมดตอนห้องยังล็อกอยู่ -> บอทปลดล็อกให้ ไม่ค้าง
g, bot, core, mods = world(); save(g, "lockdown", **LK); fresh(core, g)
run(mods.reconcile_guild(g)); assert g.general.overwrites[g.default_role].send_messages is False, "ล็อกตอนมี Premium"
S.revoke_seat(guild_id="111"); mods._prem_cache.clear(); fresh(core, g)
run(mods.reconcile_guild(g)); assert g.default_role not in g.general.overwrites or g.general.overwrites[g.default_role].send_messages is not False, "หมด Premium -> ปลดล็อกห้อง"
assert S.kv_get(g.id, "lock:state").get("locked") is None

# บอท Premium: ไม่มี Premium -> แจ้งเจ้าของ แล้วออกหลังครบเวลา; มีที่นั่งอยู่ไม่ออก
g, bot, core, mods = world(); left = []
async def leave(): left.append(g.id)
g.leave = leave; replies.clear()
run(mods.premium_sweep.f(mods)); assert not left and g.owner.dms and S.kv_get(g.id, "prem:lapsed"), "รอบแรก: เตือนเจ้าของ ยังไม่ออก"
S.kv_set(g.id, "prem:lapsed", time.time() - 3 * 3600); run(mods.premium_sweep.f(mods)); assert left == [g.id], "ครบเวลา: ออก"
left.clear(); S.grant_seat("9", "111", "m"); S.kv_set(g.id, "prem:lapsed", time.time() - 3 * 3600); run(mods.premium_sweep.f(mods))
assert not left and S.kv_get(g.id, "prem:lapsed") is None, "จ่ายแล้ว ไม่ออก และล้างสถานะ"
S.revoke_seat(guild_id="111"); S.kv_set(g.id, "prem:lapsed", time.time() - 3 * 3600); WM.KEEP_GUILDS.add(g.id); run(mods.premium_sweep.f(mods))
assert not left, "เซิร์ฟเวอร์ใน WOLF_KEEP_GUILDS ไม่ออก"; WM.KEEP_GUILDS.discard(g.id)
print("premium gating: no seat = Backups/Verification/Lockdown off, lapse unlocks, bot leaves after grace: OK")

# ============================================================================ 12) บอท 2 ตัว: บอทปกติไม่เคยปลดล็อก Premium / ไม่ทำงานซ้ำกับบอท Premium
g, bot, core, mods = world(); S.grant_seat("9", "111", "m"); mods._prem_cache.clear()
assert mods.premium(g.id), "โหมดบอทตัวเดียวแบบเดิม: มีที่นั่ง = ใช้ Premium ได้"
mods.kind = "free"; mods._prem_cache.clear()
assert not mods.premium(g.id), "บอทปกติ: แม้เซิร์ฟเวอร์มีที่นั่ง ก็ใช้ฟีเจอร์ Premium ไม่ได้"
j = g.add_member(70, "viaFree"); run(mods.on_member_join(j))
assert not j.kicked and g.role_quar not in j.roles, "บอทปกติ: Lockdown/Verification ไม่ทำงาน"
before = len(replies); run(WM.WolfModules.backup_create.func(mods, Ctx(g.admin)))
assert len(replies) == before + 1 and "บอท Premium" in replies[-1], "บอทปกติ: คำสั่งฟีเจอร์ Premium บอกให้เชิญบอท Premium"
seen = []
async def fake_reconcile(guild): seen.append(guild.id)
mods.reconcile_guild = fake_reconcile
bot.owns = lambda gid: False; run(mods.reconcile.coro(mods) if hasattr(mods.reconcile, "coro") else mods.reconcile.f(mods))
assert not seen, "อีกตัวเป็นผู้ดูแลเซิร์ฟเวอร์นี้ -> ไม่ reconcile ซ้ำ"
bot.owns = lambda gid: True; run(mods.reconcile.coro(mods) if hasattr(mods.reconcile, "coro") else mods.reconcile.f(mods))
assert seen == [g.id], "เป็นผู้ดูแล -> reconcile ตามปกติ"
mods.kind = "premium"; mods._prem_cache.clear(); assert mods.premium(g.id), "บอท Premium + มีที่นั่ง = ใช้ได้"
S.revoke_seat(guild_id="111"); mods._prem_cache.clear(); assert not mods.premium(g.id)
print("two bots: free bot never unlocks Premium, owner split avoids duplicate work: OK")
print("ALL BOT-SIDE TESTS PASSED")
