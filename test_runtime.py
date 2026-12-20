"""Behaviour tests for the API (wolf_store/api) and the Discord extension (wolf_integration) using fake objects.

fastapi / httpx / pydantic / discord.py are replaced by tiny stand-ins only when they are not installed, so this runs
anywhere.  When discord.py *is* installed the bot-side scenarios are skipped (they need the stand-ins); run the bot in
a test server for that (see README).     Run:  python test_runtime.py
"""
import asyncio
import os
import sys
import tempfile
import types
from datetime import timedelta
from types import SimpleNamespace as NS

os.environ["WOLF_DB_PATH"] = os.path.join(tempfile.mkdtemp(), "t.sqlite3")
os.environ["WOLF_CORS_ORIGINS"] = "https://dash.example"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def stub(name, **attrs):
    m = types.ModuleType(name); m.__dict__.update(attrs); sys.modules[name] = m; return m


def have(mod):
    try:
        __import__(mod); return True
    except ImportError:
        return False


# ------------------------------------------------------------------ stand-ins for missing libraries
if not have("fastapi"):
    class HTTPException(Exception):
        def __init__(self, status_code, detail=None):
            super().__init__(detail); self.status_code = status_code; self.detail = detail

    class FastAPI:
        def __init__(self, *a, **k): pass
        def add_middleware(self, *a, **k): pass
        def _route(self, *a, **k): return lambda f: f
        get = put = post = _route

    stub("fastapi", FastAPI=FastAPI, Header=lambda default=None: default, HTTPException=HTTPException)
    stub("fastapi.middleware"); stub("fastapi.middleware.cors", CORSMiddleware=object)
if not have("httpx"):
    stub("httpx", AsyncClient=object)
if not have("pydantic"):
    class BaseModel:
        def __init__(self, **kw):
            for k in getattr(type(self), "__annotations__", {}):
                setattr(self, k, kw[k] if k in kw else None)
    stub("pydantic", BaseModel=BaseModel, Field=lambda *a, **k: None)

REAL_DISCORD = have("discord")
if not REAL_DISCORD:
    class _Err(Exception): pass
    class Forbidden(_Err): pass
    class HTTPException_(_Err): pass
    class NotFound(_Err): pass
    class Member: pass

    class _Loop:
        def __init__(self, f): self.f = f
        def start(self, *a, **k): pass
        def cancel(self): pass
        def before_loop(self, f): return f

    class Cog:
        @classmethod
        def listener(cls, *a, **k): return lambda f: f

    AuditLogAction = NS(ban="ban", kick="kick", channel_create="cc", channel_delete="cd", role_create="rc",
                        role_delete="rd", webhook_create="wc", webhook_delete="wd", bot_add="bot_add")
    d = stub("discord", Forbidden=Forbidden, HTTPException=HTTPException_, NotFound=NotFound, Member=Member,
             AuditLogAction=AuditLogAction, AllowedMentions=NS(none=lambda: None), utils=NS(utcnow=None))
    ext = stub("discord.ext")
    ext.commands = stub("discord.ext.commands", Cog=Cog, Bot=object)
    ext.tasks = stub("discord.ext.tasks", loop=lambda **k: (lambda f: _Loop(f)))
    d.ext = ext

import api                       # noqa: E402
import wolf_store                # noqa: E402

wolf_store.init_db()

# ============================================================================== API
calls = []
USERS = {"mgr": ("1", "0x20"), "adm": ("2", "0x8"), "plain": ("3", "0x0")}   # token -> (user id, permissions of guild 111)

class Resp:
    def __init__(self, code, body): self.status_code = code; self._b = body
    def json(self): return self._b

async def fake_get(path, token):
    calls.append((path, token))
    if token not in USERS: return Resp(401, {})
    uid, perms = USERS[token]
    if path.startswith("/users/@me/guilds"):
        return Resp(200, [{"id": "111", "permissions": str(int(perms, 16))}, {"id": "222", "permissions": "0"}])
    return Resp(200, {"id": uid})
api._discord_get = fake_get

def run(coro): return asyncio.run(coro)
def status(coro):
    try:
        run(coro); return 200
    except api.HTTPException as e:
        return e.status_code

wolf_store.save_bot_guilds([NS(id=111, name="A")])
B = lambda t: f"Bearer {t}"
assert status(api.read_settings("111", authorization=None)) == 401
assert status(api.read_settings("111", authorization=B("nobody"))) == 401
assert status(api.read_settings("111", authorization=B("plain"))) == 403, "member without Manage Server"
assert status(api.read_settings("222", authorization=B("mgr"))) == 403, "no permission on that guild"
assert status(api.read_settings("111", authorization=B("mgr"))) == 200
assert status(api.read_settings("111", authorization=B("adm"))) == 200, "Administrator"
wolf_store.save_bot_guilds([])
assert status(api.read_settings("111", authorization=B("mgr"))) == 409, "bot is not in the server"
wolf_store.save_bot_guilds([NS(id=111, name="A")])
assert run(api.bot_guilds(authorization=B("plain"))) == ["111"]

P = lambda data: api.PagePayload(data=data)
assert status(api.write_settings("111", "automod", P({"k": {"status:t0": 1}}), authorization=B("mgr"))) == 200
assert status(api.write_settings("111", "evil-page", P({}), authorization=B("mgr"))) == 400
assert status(api.write_settings("111", "automod", P({"x": "y" * 300_000}), authorization=B("mgr"))) == 413
assert status(api.write_settings("111", "automod", P({}), authorization=B("plain"))) == 403
# the raw-HTML key is never stored nor returned (stored XSS through innerHTML on other managers' browsers)
run(api.write_settings("111", "permits", P({"t": [1], "h": {"plist": "<img src=x onerror=alert(1)>"}}), authorization=B("mgr")))
got = run(api.read_settings("111", authorization=B("mgr")))
assert got["automod"] == {"k": {"status:t0": 1}} and got["permits"] == {"t": [1]}, got
import sqlite3
raw = sqlite3.connect(os.environ["WOLF_DB_PATH"]).execute("select data from settings where page_id='permits'").fetchone()[0]
assert "onerror" not in raw
# repeated saves reuse the cached Discord answer instead of calling Discord every time
calls.clear(); api._cache.clear()
for _ in range(5):
    run(api.write_settings("111", "fspam", P({"t": [1]}), authorization=B("mgr")))
assert len(calls) == 2, calls
print("API: auth, permissions, validation, XSS key dropped, Discord cache: OK")

# ============================================================================== bot extension
if REAL_DISCORD:
    print("discord.py is installed: bot-side scenarios skipped (test them in a test server)"); sys.exit(0)

import discord                   # noqa: E402  (the stand-in)
import wolf_integration as wi    # noqa: E402

class Role:
    def __init__(self, name, pos, default=False, managed=False, **perms):
        self.name, self.pos, self._d, self.managed = name, pos, default, managed
        self.permissions = NS(**{k: perms.get(k, False) for k in wi.RISKY_PERMS})
    def is_default(self): return self._d
    def __lt__(self, o): return self.pos < o.pos

class Channel:
    def __init__(self): self.sent = []
    def permissions_for(self, m): return NS(send_messages=True)
    async def send(self, text, **k): self.sent.append(text)

class Guild:
    def __init__(self, gid=111):
        self.id, self.owner_id, self.name = gid, 1, "G"
        self.bans, self._m, self.system_channel = [], {}, Channel()
        self.top = Role("Wolf", 100)
        self.me = NS(top_role=self.top, guild_permissions=NS(manage_roles=True))
    members = property(lambda s: list(s._m.values()))
    def get_member(self, uid): return self._m.get(uid)
    async def ban(self, m, **k): self.bans.append(m.id)

class Mem(discord.Member):
    def __init__(self, guild, uid, roles=(), admin=False, avatar=True, bot=False):
        self.guild, self.id, self.bot, self.roles = guild, uid, bot, list(roles)
        self.name = self.display_name = f"user{uid}"; self.nick = None; self.global_name = None
        self.avatar = object() if avatar else None; self.mention = f"<@{uid}>"
        self.guild_permissions = NS(administrator=admin, manage_guild=False)
        self.log = []; guild._m[uid] = self
        self.public_flags = NS(verified_bot=False); self.created_at = None
    async def kick(self, reason=None): self.log.append("kick")
    async def timeout(self, td, reason=None): self.log.append(("timeout", int(td.total_seconds())))
    async def send(self, text): self.log.append("dm")
    async def remove_roles(self, *r, reason=None): self.log.append(("remove", [x.name for x in r])); self.roles = [x for x in self.roles if x not in r]

class Msg:
    def __init__(self, author, text, guild):
        self.guild, self.author, self.content, self.webhook_id = guild, author, text, None
        self.mentions, self.role_mentions, self.attachments, self.deleted = [], [], [], False
    async def delete(self): self.deleted = True

PAGES = {}
wi.get_pages = lambda gid: PAGES
reads = []
wi.get_pages = lambda gid, _f=wi.get_pages: (reads.append(gid), PAGES)[1]
bot = NS(guilds=[], user=NS(id=999), dispatch=lambda *a: None, get_cog=lambda n: None)
cog = wi.WolfIntegration(bot)

# --- AutoMod: banned word -> message deleted + ban (action chosen in the dashboard)
PAGES.update({"automod": {"k": {"status:t0": 1, "heat-settings:n0": {"v": 100, "u": -1}, "heat-settings:n1": {"v": 5, "u": -1}}},
              "fword": {"k": {"word-blacklist:t0": 1, "word-blacklist:n0": {"v": 100, "u": -1}, "word-blacklist:s0": "Ban",
                              "strict-words:c0": ["badword"], "wildcard-words:c0": []}}})
g = Guild(); u = Mem(g, 50)
m = Msg(u, "hello badword", g); asyncio.run(cog.on_message(m))
assert m.deleted and g.bans == [50], (m.deleted, g.bans)
clean = Msg(Mem(g, 51), "nice day", g); asyncio.run(cog.on_message(clean))
assert not clean.deleted and 51 not in g.bans
gone = Msg(NS(bot=False, id=52), "badword", g); asyncio.run(cog.on_message(gone))       # author left: no crash, ignored
assert not gone.deleted
before = len(reads); asyncio.run(cog.on_message(Msg(Mem(g, 53), "x", g))); asyncio.run(cog.on_message(Msg(Mem(g, 54), "y", g)))
assert len(reads) == before, "settings are cached between messages"
print("bot: automod delete + ban, left-author guard, settings cache: OK")

# --- JoinGate
PAGES.clear(); cog._cfg_cache.clear()
PAGES["joingate"] = {"k": {"general:t0": 1, "no-avatar:t0": 1, "no-avatar:s0": "Kick"}}
wi.discord.utils.utcnow = lambda: __import__("datetime").datetime(2026, 1, 1)
g = Guild(); newbie = Mem(g, 60, avatar=False); newbie.created_at = __import__("datetime").datetime(2025, 12, 31)
asyncio.run(cog.on_member_join(newbie)); assert "kick" in newbie.log, newbie.log
ok = Mem(g, 61); ok.created_at = newbie.created_at; asyncio.run(cog.on_member_join(ok)); assert ok.log == []
print("bot: join gate no-avatar kick: OK")

# --- AntiNuke: limits exceeded -> risky roles removed, but never @everyone or integration-managed roles
PAGES.clear(); cog._cfg_cache.clear(); cog.counter = wi.ActionCounter()
PAGES.update({"antinuke": {"k": {"status:t0": 1}},
              "anfilters": {"k": {"channel-deletions:t0": 1, "channel-deletions:n0": {"v": 2, "u": -1}, "channel-deletions:n1": {"v": 0, "u": -1}}}})
g = Guild()
everyone = Role("@everyone", 0, default=True, manage_channels=True)
bot_role = Role("integration", 5, managed=True, manage_channels=True)
staff = Role("Staff", 10, manage_channels=True); plain = Role("Member", 1)
actor = Mem(g, 70, roles=[everyone, bot_role, staff, plain])
entry = lambda who: NS(guild=g, action=wi.discord.AuditLogAction.channel_delete, user=who)
for _ in range(3): asyncio.run(cog.on_audit_log_entry_create(entry(actor)))
assert ("remove", ["Staff"]) in actor.log and not any(isinstance(x, tuple) and x[0] == "timeout" for x in actor.log), actor.log
# admins are never punished (they only trigger an alert); a plain User object (member already left) must not crash
adm = Mem(g, 71, admin=True); cog.counter = wi.ActionCounter()
for _ in range(5): asyncio.run(cog.on_audit_log_entry_create(entry(adm)))
assert adm.log == []
for _ in range(5): asyncio.run(cog.on_audit_log_entry_create(entry(NS(id=72, bot=False))))
print("bot: anti nuke role removal (skips @everyone/managed), admin exemption, user-object guard: OK")
print("ALL RUNTIME TESTS PASSED")
