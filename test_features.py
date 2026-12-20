"""ทดสอบตรรกะล้วนของฟีเจอร์ใหม่ + ฐานข้อมูล (ไม่ต้องใช้ discord.py)   รัน:  python test_features.py"""
import json
import os
import sys
import tempfile
from types import SimpleNamespace as NS

os.environ["WOLF_DB_PATH"] = os.path.join(tempfile.mkdtemp(), "t.sqlite3")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import wolf_features as F          # noqa: E402
import wolf_store as S             # noqa: E402
from cfg import Cfg                # noqa: E402

K = lambda page, **k: Cfg({page: {"k": k}})
LAYOUT = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "dashboard_layout.json")))

# ---------------------------------------------------------------- ตัวช่วยหา role/ห้อง
assert F.ref_id("<@123456789012345678>") == 123456789012345678 and F.ref_id("abc") is None
assert F.match_ref("🛡️ ・modlogs", 5, "modlogs") and F.match_ref("555555555555555555", 555555555555555555, "x")
assert not F.match_ref("", 1, "") and not F.match_ref("general", 1, "rules")
print("ref/match: OK")

# ---------------------------------------------------------------- Whitelist
c = K("amwhite", **{"members:c0": ["111111111111111111"], "roles:s0": "Trusted", "channels:s0": "💬 ・general", "categories:s0": ""})
roles = [(1, "Member"), (2, "Trusted")]
base = dict(roles=[(1, "Member")], channels=[(10, "rules")])
assert F.is_whitelisted(c, {}, member_id=111111111111111111, **base), "member id"
assert F.is_whitelisted(c, {}, member_id=7, roles=roles, channels=[(10, "rules")]), "role by name"
assert F.is_whitelisted(c, {}, member_id=7, roles=[(1, "Member")], channels=[(11, "general")]), "channel by emoji label"
assert not F.is_whitelisted(c, {}, member_id=7, **base)
assert F.is_whitelisted(c, {"channels": {99}}, member_id=7, roles=[(1, "Member")], channels=[(10, "rules"), (99, "Staff")]), "category id by command"
assert F.is_whitelisted(c, {"roles": [1]}, member_id=7, **base) and F.is_whitelisted(c, {"members": [7]}, member_id=7, **base)
assert not F.is_whitelisted(Cfg({}), {}, member_id=7, **base), "no page -> nobody whitelisted"
print("whitelist: OK")

# ---------------------------------------------------------------- แจ้งเตือนแอดมิน
g = F.AlertGate(cooldown=300)
assert g.allow("a", 0) and not g.allow("a", 100) and g.allow("a", 301) and g.allow("b", 1)
t = F.admin_alert_text("Srv", "<@5>", 5, "channel-deletions", 4, 9)
assert "ลบห้อง" in t and "ไม่ได้ลงโทษ" in t and "4 ครั้ง/นาที" in t
print("admin alert: OK")

# ---------------------------------------------------------------- Verification settings
v = F.verify_settings(K("verification", **{
    "general:t0": 1, "general:t1": 1, "general:t2": 1, "general:t3": 1, "general:s0": "Suspicious Members",
    "general:s1": "Kick", "general:s2": "Wolf Captcha (DMs)", "general:n0": {"v": 3, "u": 1}, "general:s3": "🔒 ・verify",
    "wolf-captcha:n3": {"v": 4, "u": -1}}))
assert v.enabled and v.quarantine and v.set_roles and v.suspicious_only and v.fail_action == "kick"
assert v.mode == F.MODE_DM and v.duration == 180 and v.channel.endswith("verify") and v.length == 4 and not v.mode_fallback
d = F.verify_settings(Cfg({}))
assert not d.enabled and d.mode == F.MODE_CHANNEL and d.fail_action == "keep" and d.length == 6
assert F.verify_settings(K("verification", **{"general:s2": "Instant Access"})).mode == F.MODE_INSTANT
w = F.verify_settings(K("verification", **{"general:s2": "Website"}))
assert w.mode == F.MODE_CHANNEL and w.mode_fallback, "Website/Rucaptcha are not supported -> channel captcha, flagged"
assert F.is_suspicious(False, 10**9) and F.is_suspicious(True, 86400) and not F.is_suspicious(True, 30 * 86400)
code = F.make_code(6)
assert len(code) == 6 and not set(code) & set("0O1IL")
assert F.check_answer("AB7K", " ab7 k ") and not F.check_answer("AB7K", "AB7L") and not F.check_answer("", "")
png = F.render_captcha(code, 300, 100, 40)
assert png is None or png[:8] == b"\x89PNG\r\n\x1a\n"
q, a = F.make_math_challenge()
assert str(eval(q.replace("= ?", ""))) == a
print("verification logic (captcha image: %s): OK" % ("PNG" if png else "no Pillow -> math fallback"))

# ---------------------------------------------------------------- Lockdown settings / เลือกห้อง
ls = F.lock_settings(K("lockdown", **{"_:t0": 1, "_:t3": 1, "lockdown-settings:t1": 1, "lockdown-settings:n0": {"v": 30, "u": 1},
                                     "lockdown-settings:c0": ["staff"], "lockdown-settings:s0": "Trusted"}))
assert ls.channels and ls.ban and not ls.kick and not ls.roles and ls.voice and ls.duration == 1800 and ls.ignored_role == "Trusted"
chs = [NS(id=1, name="general", kind="text"), NS(id=2, name="staff", kind="text"), NS(id=3, name="lobby", kind="voice"),
       NS(id=4, name="Info", kind="category")]
assert [(c_.name, p) for c_, p in F.lockable_channels(chs, ls)] == [("general", "send_messages"), ("lobby", "connect")]
ls.voice = False
assert [c_.name for c_, _ in F.lockable_channels(chs, ls)] == ["general"]
assert F.untri(F.tri(True)) is True and F.untri(F.tri(False)) is False and F.untri(F.tri(None)) is None

r = F.RaidDetector(joins=3, window=10, young=99, cooldown=60)
assert [r.record(1, 9e9, now=t_) for t_ in (0, 1, 2)] == [False, False, True]
assert r.record(1, 9e9, now=3) is False, "cooldown"
assert r.record(1, 9e9, now=100) is False and r.record(1, 9e9, now=101) is False and r.record(1, 9e9, now=102) is True
ry = F.RaidDetector(joins=99, young=2, young_window=30)
assert ry.record(1, 100, now=0) is False and ry.record(1, 100, now=5) is True, "two brand-new accounts"
assert F.RaidDetector(joins=99, young=2).record(1, 9e9, now=0) is False
print("lockdown + raid logic: OK")


# ---------------------------------------------------------------- Backups
class Perms:
    def __init__(self, value=0): self.value = value
class OW:
    def __init__(self, a, d): self._p = (Perms(a), Perms(d))
    def pair(self): return self._p
class Role:
    def __init__(self, i, n, pos, **k):
        self.id, self.name, self.position, self.hoist, self.mentionable = i, n, pos, False, False
        self.color, self.permissions, self.managed, self._d = NS(value=k.get("color", 0)), Perms(k.get("perms", 0)), k.get("managed", False), k.get("default", False)
    def is_default(self): return self._d
role = lambda i, n, pos, **k: Role(i, n, pos, **k)
everyone, mod, bot_role = role(1, "@everyone", 0, default=True), role(2, "Mod", 2, perms=8192, color=255), role(3, "BotRole", 3, managed=True)
cat = NS(id=50, name="Info", type=NS(name="category"), position=0, category_id=None, overwrites={})
gen = NS(id=51, name="general", type=NS(name="text"), position=1, category_id=50, topic="hi", nsfw=False, slowmode_delay=5,
         overwrites={everyone: OW(0, 2048), mod: OW(2048, 0)})
voice = NS(id=52, name="lobby", type=NS(name="voice"), position=2, category_id=50, bitrate=64000, user_limit=5, overwrites={})
guild = NS(id=9, name="Srv", roles=[everyone, mod, bot_role], channels=[cat, gen, voice])
snap = F.make_snapshot(guild, [(777, "spam")])
json.dumps(snap)
assert [r_["name"] for r_ in snap["roles"]] == ["@everyone", "Mod", "BotRole"] and snap["channels"][1]["overwrites"][0] == \
    {"type": "role", "id": 1, "name": "@everyone", "allow": 0, "deny": 2048}
plan = F.plan_restore(snap, {"@everyone", "mod"}, {("Info", "category")}, set())
assert plan["roles"] == [] and [c_["name"] for c_ in plan["channels"]] == ["general", "lobby"] and plan["bans"][0]["user_id"] == 777
plan = F.plan_restore(snap, set(), set(), {777})
assert [r_["name"] for r_ in plan["roles"]] == ["Mod"], "managed + @everyone roles are never recreated"
assert [c_["name"] for c_ in plan["channels"]][0] == "Info", "categories first"
assert not plan["bans"], "already-banned users are not re-banned"
print("backup snapshot/restore plan: OK")

# ---------------------------------------------------------------- Logging
lc = K("logging", **{"wolf-logs:t0": 1, "mod-logs:t0": 1, "mod-logs:t2": 1, "wolf-logs:s0": "", "mod-logs:s0": "🛡️ ・modlogs"})
assert F.log_cards_for(lc, F.LOG_MESSAGE) == ["wolf-logs", "mod-logs"] and F.log_cards_for(lc, F.LOG_MOD) == ["mod-logs"]
assert F.log_cards_for(lc, F.LOG_VOICE) == []
both = Cfg({"logging": {"k": {"wolf-logs:s0": ""}}, "misc": {"k": {"statics:s0": "logs-x", "statics:s1": "mods-x"}}})
assert F.log_channel_ref(both, "wolf-logs") == "logs-x" and F.log_channel_ref(both, "mod-logs") == "mods-x"
assert len(F.trim("x" * 999, 300)) == 300 and "`" not in F.trim("a`b")
print("logging helpers: OK")

# ---------------------------------------------------------------- legacy (positional) payloads of the new pages are understood
def legacy(page, mode="free", **over):
    lay = LAYOUT[mode][page]
    data = {"t": [0] * len(lay["t_legacy"]), "n": [1] * len(lay["n"]), "s": [["", 1]] * len(lay["s"]), "c": [[]] * len(lay["c"]),
            "u": [1] * len(lay["n"])}
    data.update(over)
    return data
for page in ("verification", "lockdown", "logging", "backups", "amwhite", "misc", "jraid"):
    for mode in ("free", "premium"):
        k = Cfg({page: legacy(page, mode)}).pages[page]
        assert k["k"] or not (LAYOUT[mode][page]["t_legacy"] + LAYOUT[mode][page]["n"] + LAYOUT[mode][page]["s"] + LAYOUT[mode][page]["c"]), (page, mode)
lt = legacy("lockdown", t=[1, 0, 0, 1, 1, 0, 1], n=[45], s=[["Trusted", 0]], c=[["staff"]], u=[1])
c2 = Cfg({"lockdown": lt})
assert c2.on("lockdown", "_:t0") and c2.on("lockdown", "_:t3") and not c2.on("lockdown", "_:t1") and c2.on("lockdown", "lockdown-settings:t2")
assert c2.seconds("lockdown", "lockdown-settings:n0") == 2700 and c2.text("lockdown", "lockdown-settings:s0") == "Trusted"
assert Cfg({"backups": legacy("backups", "premium", t=[1, 1, 0, 1])}).on("backups", "backups:t1")
assert Cfg({"backups": legacy("backups", "free", t=[])}).pages["backups"]["k"] == {}, "all backup switches are locked for free accounts"
print("legacy payload mapping of new pages: OK")

# ---------------------------------------------------------------- ฐานข้อมูล: kv / backups / set_switch
S.kv_set(1, "verif:5", {"deadline": 1}); S.kv_set(2, "verif:6", {"deadline": 2}); S.kv_set(1, "ve_rif:x", 1)
assert [(g_, k_) for g_, k_, _ in S.kv_list("verif:")] == [("1", "verif:5"), ("2", "verif:6")]
S.kv_del(1, "verif:5")
assert S.kv_get(1, "verif:5") is None and S.kv_get(1, "nope", "d") == "d"
for i in range(13):
    S.save_backup(1, {"created": i, "n": i}, keep=10)
ids = [b["id"] for b in S.list_backups(1)]
assert len(ids) == 10 and ids == sorted(ids, reverse=True) and S.get_backup(1, ids[0])["n"] == 12
assert S.delete_backup(1, ids[0]) and S.get_backup(1, ids[0]) is None and S.get_backup(2, ids[1]) is None, "backups are per guild"

assert S.set_switch(5, "lockdown", "_:t0", 1) is False, "page never saved -> do not invent one"
web = {"t": [0, 0, 0, 0, 1, 0, 0], "n": [30], "i": [], "s": [["", 1]], "c": [[]], "l": [], "u": [1], "h": {},
       "k": {"_:t0": 0, "_:t1": 0, "_:t2": 0, "_:t3": 0, "lockdown-settings:t0": 1, "lockdown-settings:t1": 0, "lockdown-settings:t2": 0,
             "lockdown-settings:n0": {"v": 30, "u": 1}, "lockdown-settings:s0": "", "lockdown-settings:c0": []}}
S.save_page(5, "lockdown", web)
assert S.set_switch(5, "lockdown", "_:t2", 1) is True
got = S.get_pages(5)["lockdown"]
assert got["t"] == [0, 0, 1, 0, 1, 0, 0], "the arrays the dashboard restores from must change too"
assert got["k"]["_:t2"] == 1 and got["k"]["lockdown-settings:n0"] == {"v": 30, "u": 1} and got["n"] == [30]
S.set_switch(5, "lockdown", "_:t2", 0)
assert S.get_pages(5)["lockdown"]["t"] == [0, 0, 0, 0, 1, 0, 0] and Cfg(S.get_pages(5)).on("lockdown", "_:t2") is False
print("store (kv, backups, set_switch keeps dashboard arrays in sync): OK")
print("ALL FEATURE TESTS PASSED")
