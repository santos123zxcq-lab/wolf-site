"""Regression tests for the dashboard <-> bot configuration path (pure Python, no browser needed).

Run:  python test_config.py
The browser-based end-to-end check lives in tools/e2e_dashboard_test.py.
"""
import json
import os
import re

from cfg import Cfg, LAYOUT_FREE, LAYOUT_PREMIUM_DIFF
from automod import AutoMod, Msg, JoinInfo, joingate_hits, nuke_exceeded, ActionCounter

HERE = os.path.dirname(os.path.abspath(__file__))
LAYOUT = json.load(open(os.path.join(HERE, "dashboard_layout.json"), encoding="utf-8"))
KIND_OF = {"on": "t", "num": "n", "seconds": "n", "text": "s", "chips": "c"}

# ---------------------------------------------------------------------------------------------
# 1. the layout tables inside cfg.py must equal what the real page produces (both account types)
for page, tables in LAYOUT_FREE.items():
    page_free = LAYOUT["free"][page]
    assert tables["t"] == page_free["t_legacy"], page
    for kind in "nsc":
        assert tables[kind] == page_free[kind], (page, kind)
    prem = {**tables, **LAYOUT_PREMIUM_DIFF.get(page, {})}
    page_prem = LAYOUT["premium"][page]
    assert prem["t"] == page_prem["t_legacy"], (page, "premium")
    for kind in "nsc":
        assert prem[kind] == page_prem[kind], (page, kind, "premium")
print("layout tables match the real dashboard (free + premium): OK")

# ---------------------------------------------------------------------------------------------
# 2. every key the bot reads must exist in the dashboard, with the right kind of control
class Recorder(Cfg):
    def __init__(self):
        super().__init__({})
        self.seen = set()

    def on(self, page, key):
        self.seen.add((page, key, "on")); return True

    def num(self, page, key, default=0.0):
        self.seen.add((page, key, "num")); return 10.0

    def seconds(self, page, key, default=0.0):
        self.seen.add((page, key, "seconds")); return 30.0

    def text(self, page, key, default=""):
        self.seen.add((page, key, "text")); return "Warn"

    def chips(self, page, key):
        self.seen.add((page, key, "chips")); return ["x.com", "bad", "b*d", "abc"]

rec = Recorder()
am = AutoMod()
msg = Msg("Hello!! https://x.com/a discord.gg/zzz bad AAAA aaaa <:e:1> \U0001F600", mentions=3, attachments=2)
am.process(rec, "g", "u", msg, now=1.0)
am.process(rec, "g", "u", msg, now=2.0)             # second identical message -> "similar message"
for j in (JoinInfo(is_bot=True), JoinInfo(has_avatar=False, names=["discord.gg/x"], account_age=1)):
    joingate_hits(rec, j)
for slug in ("kicks-bans", "channel-creations", "channel-deletions", "role-creations",
             "role-deletions", "webhook-creations", "webhook-deletions"):
    nuke_exceeded(rec, slug, 1, 1)
src = open(os.path.join(HERE, "wolf_integration.py"), encoding="utf-8").read()
for fn, page, key in re.findall(r'cfg\.(on|num|seconds|text|chips)\(\s*"(\w+)",\s*"([\w:-]+)"', src):
    rec.seen.add((page, key, fn))

problems = []
for page, key, fn in sorted(rec.seen):
    kind = KIND_OF[fn]
    for mode in ("free", "premium"):
        info = LAYOUT[mode].get(page)
        keys = (info["t_all"] if kind == "t" else info[kind]) if info else []
        if key not in keys:
            problems.append(f"{mode}: {page} {key} ({fn}) does not exist in the dashboard")
assert not problems, "\n".join(problems)
print(f"all {len(rec.seen)} keys read by the bot exist in the dashboard: OK")

# ---------------------------------------------------------------------------------------------
# 3. behaviour with payloads shaped exactly like the page saves them (select = [text, is_placeholder])
def free_payload():
    p = {}
    for page, tab in LAYOUT_FREE.items():
        p[page] = {"t": [0] * len(tab["t"]), "n": ["0"] * len(tab["n"]), "u": [-1] * len(tab["n"]),
                   "s": [["Warn", 0] for _ in tab["s"]], "c": [[] for _ in tab["c"]]}
    return p

def setv(p, page, key, value, kind=None):
    tab = LAYOUT_FREE[page]
    kind = kind or key.split(":")[1][0]
    i = tab[kind].index(key)
    p[page][kind][i] = value
    return p

# 3a. Join Gate: turning on "No Avatar" (and only that) must act on avatar-less members
p = free_payload()
setv(p, "joingate", "general:t0", 1); setv(p, "joingate", "no-avatar:t0", 1)
setv(p, "joingate", "no-avatar:s0", ["Ban", 0])
c = Cfg(p)
assert [h[0] for h in joingate_hits(c, JoinInfo(has_avatar=False, names=["x"], account_age=1e9))] == ["no-avatar"]
assert joingate_hits(c, JoinInfo(has_avatar=False, names=["x"], account_age=1e9))[0][1] == "Ban"
assert joingate_hits(c, JoinInfo(has_avatar=True, names=["x"], account_age=1e9)) == []
assert not c.on("joingate", "unverified-bot-additions:t0")
# account age: minimum 7 days (unit index 3)
setv(p, "joingate", "account-age:t0", 1); setv(p, "joingate", "account-age:n0", "7")
p["joingate"]["u"][0] = 3
c = Cfg(p)
assert c.seconds("joingate", "account-age:n0") == 7 * 86400
assert any(h[0] == "account-age" for h in joingate_hits(c, JoinInfo(account_age=86400, names=["x"])))
assert not any(h[0] == "account-age" for h in joingate_hits(c, JoinInfo(account_age=8 * 86400, names=["x"])))
print("join gate through the page's payload format: OK")

# 3b. word blacklist: strict + wildcard words, action read from the [text, placeholder] pair
p = free_payload()
setv(p, "automod", "status:t0", 1); setv(p, "fword", "word-blacklist:t0", 1)
setv(p, "fword", "word-blacklist:n0", "100"); setv(p, "fword", "word-blacklist:s0", ["Ban", 0])
setv(p, "fword", "strict-words:c0", ["badword"]); setv(p, "fword", "wildcard-words:c0", ["foo*bar"])
setv(p, "automod", "heat-settings:n0", "100"); setv(p, "automod", "heat-settings:n1", "5")
c = Cfg(p)
v = AutoMod().process(c, "g", "u1", Msg("this has badword inside"), now=1.0)
assert [h.name for h in v.hits] == ["word"] and v.delete and v.punish and v.punish[0] == "ban", v
v = AutoMod().process(c, "g", "u2", Msg("fooXXbar here"), now=1.0)
assert [h.name for h in v.hits] == ["word"], "wildcard word must be detected"
assert AutoMod().process(c, "g", "u3", Msg("clean text"), now=1.0).hits == []
print("word blacklist (strict + wildcard, action from select): OK")

# 3c. similar-message spam accumulates heat and times out with the configured duration (2 minutes)
p = free_payload()
setv(p, "automod", "status:t0", 1); setv(p, "automod", "status:t1", 1)
setv(p, "automod", "heat-settings:n0", "100"); setv(p, "automod", "heat-settings:n1", "0")
setv(p, "fspam", "similar-message:t0", 1); setv(p, "fspam", "similar-message:n0", "60")
setv(p, "fspam", "similar-message:n1", "2"); p["fspam"]["u"][LAYOUT_FREE["fspam"]["n"].index("similar-message:n1")] = 1
setv(p, "fspam", "similar-message:s0", ["Timeout", 0])
c = Cfg(p); am = AutoMod(); out = []
for i in range(4):
    out.append(am.process(c, "g", "spammer", Msg("buy cheap stuff now"), now=float(i)))
assert out[0].punish is None and out[1].punish is None and out[2].punish is not None, [o.heat for o in out]
assert out[2].punish[0] == "timeout" and out[2].punish[1] == 120, out[2].punish
print("anti spam heat + timeout duration: OK")

# 3d. anti nuke limits (webhook cards are premium-locked in the free layout -> they are simply off)
p = free_payload()
setv(p, "antinuke", "status:t0", 1); setv(p, "anfilters", "channel-deletions:t0", 1)
setv(p, "anfilters", "channel-deletions:n0", "3"); setv(p, "anfilters", "channel-deletions:n1", "8")
c = Cfg(p)
assert not nuke_exceeded(c, "channel-deletions", 3, 3) and nuke_exceeded(c, "channel-deletions", 4, 4)
assert not nuke_exceeded(c, "webhook-deletions", 99, 99)
print("anti nuke limits: OK")

# 3e. premium account: the extra "Multiply timeouts" switch shifts the positions; still read correctly
pp = free_payload()
t = [0] * 8
pp["automod"] = {"t": t, "n": ["1", "11", "100", "5", "50", "3"], "u": [1, 1, -1, -1, -1, 0], "s": [], "c": []}
t[0] = 1; t[5] = 1            # automod on, heat reset on  (premium positions)
c = Cfg(pp)
assert c.on("automod", "status:t0") and c.on("automod", "heat-settings:t0") and not c.on("automod", "general:t0")
assert c.seconds("automod", "auto-timeouts:n0") == 60 and c.num("automod", "heat-settings:n0") == 100
print("premium layout positions: OK")

# 3f. an unknown layout is ignored instead of being misread
c = Cfg({"joingate": {"t": [1, 1, 1], "n": [], "s": [], "c": []}})
assert not c.on("joingate", "general:t0") and joingate_hits(c, JoinInfo(has_avatar=False)) == []
print("unknown legacy layout ignored safely: OK")

# 3g. the normalized k map (what the current page emits) is used as-is
c = Cfg({"joingate": {"k": {"general:t0": 1, "no-avatar:t0": 1, "no-avatar:s0": "Kick"}}})
assert [h[0] for h in joingate_hits(c, JoinInfo(has_avatar=False, names=["x"], account_age=1e9))] == ["no-avatar"]
print("normalized k payload: OK")
print("ALL CONFIG TESTS PASSED")
