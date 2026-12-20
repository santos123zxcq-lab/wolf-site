"""Wolf dashboard configuration adapter.

Reads what the dashboard (index.html) saves for each page and exposes it through the
normalized key map the bot logic uses:  <card slug>:<kind><index in card>
  t = switch, n = number {v, u}, s = select text, c = chip list, i = text input

Two payload shapes are accepted:
  * {"k": {...}}      - emitted by the current index.html (stable: does not depend on control order,
                        so it is the same for free and premium accounts). Always preferred.
  * {"t","n","s","c","u"} positional arrays - emitted by older versions of index.html. They are mapped
                        with the layout tables below, which are GENERATED from the real page by
                        tools/extract_layout.py (re-run it and test_config.py if index.html changes).
                        A premium account unlocks extra switches, which shifts positions, so there are
                        two layouts; a payload that matches neither is ignored (with a warning) instead
                        of being misread.
"""
import logging
import re

log = logging.getLogger("wolf.cfg")

UNIT_SECONDS = (1, 60, 3600, 86400)  # second, minute, hour, day (same order as the arrows in the page)


def norm_name(s):
    return re.sub(r"[^\w-]+", "", str(s or "").lower())


# ---------------------------------------------------------------- generated layout tables
LAYOUT_FREE = {
    "automod": {
        "t": [
            "status:t0", "status:t1", "status:t2", "auto-timeouts:t0", "heat-settings:t0",
            "general:t0", "mentions-lockdown:t0",
        ],
        "n": [
            "auto-timeouts:n0", "auto-timeouts:n1", "heat-settings:n0", "heat-settings:n1",
            "mentions-lockdown:n0", "mentions-lockdown:n1",
        ],
        "s": [],
        "c": [],
    },
    "antinuke": {
        "t": [
            "status:t0", "status:t2", "auto-quarantine:t0", "auto-quarantine:t2",
            "auto-quarantine:t3", "auto-quarantine:t4",
        ],
        "n": [],
        "s": [],
        "c": [
            "auto-quarantine:c0",
        ],
    },
    "joingate": {
        "t": [
            "general:t0", "general:t1", "bot-additions:t0", "unverified-bot-additions:t0",
            "no-avatar:t0", "suspicious-account:t0", "advertising-name:t0", "account-age:t0",
            "account-age:t1", "username:t0", "username:t1",
        ],
        "n": [
            "account-age:n0",
        ],
        "s": [
            "bot-additions:s0", "unverified-bot-additions:s0", "no-avatar:s0",
            "suspicious-account:s0", "advertising-name:s0", "account-age:s0", "username:s0",
        ],
        "c": [
            "username:c0", "username:c1",
        ],
    },
    "fspam": {
        "t": [
            "regular-message:t0", "similar-message:t0", "characters:t0", "mentions:t0",
            "emojis:t0", "attachments:t0",
        ],
        "n": [
            "regular-message:n0", "regular-message:n1", "similar-message:n0", "similar-message:n1",
            "characters:n0", "characters:n1", "characters:n2", "mentions:n0", "mentions:n1",
            "emojis:n0", "emojis:n1", "attachments:n0", "attachments:n1",
        ],
        "s": [
            "regular-message:s0", "similar-message:s0", "characters:s0", "mentions:s0",
            "emojis:s0", "attachments:s0",
        ],
        "c": [],
    },
    "finvite": {
        "t": [
            "invite-links:t0",
        ],
        "n": [
            "invite-links:n0", "invite-links:n1",
        ],
        "s": [
            "invite-links:s0",
        ],
        "c": [
            "allowed-servers:c0",
        ],
    },
    "flink": {
        "t": [
            "link-blacklist:t0",
        ],
        "n": [
            "link-blacklist:n0", "link-blacklist:n1",
        ],
        "s": [
            "link-blacklist:s0",
        ],
        "c": [
            "link-blacklist:c0",
        ],
    },
    "fword": {
        "t": [
            "word-blacklist:t0", "word-blacklist:t1", "word-blacklist:t2", "word-blacklist:t3",
        ],
        "n": [
            "word-blacklist:n0",
        ],
        "s": [
            "word-blacklist:s0",
        ],
        "c": [
            "strict-words:c0", "wildcard-words:c0",
        ],
    },
    "anfilters": {
        "t": [
            "kicks-bans:t0", "channel-creations:t0", "channel-deletions:t0", "role-creations:t0",
            "role-deletions:t0",
        ],
        "n": [
            "kicks-bans:n0", "kicks-bans:n1", "kicks-bans:n2", "channel-creations:n0",
            "channel-creations:n1", "channel-creations:n2", "channel-deletions:n0",
            "channel-deletions:n1", "channel-deletions:n2", "role-creations:n0",
            "role-creations:n1", "role-creations:n2", "role-deletions:n0", "role-deletions:n1",
            "role-deletions:n2", "webhook-creations:n0", "webhook-creations:n1",
            "webhook-creations:n2", "webhook-deletions:n0", "webhook-deletions:n1",
            "webhook-deletions:n2",
        ],
        "s": [],
        "c": [],
    },
}

LAYOUT_PREMIUM_DIFF = {
    "automod": {
        "t": [
            "status:t0", "status:t1", "status:t2", "auto-timeouts:t0", "auto-timeouts:t1",
            "heat-settings:t0", "general:t0", "mentions-lockdown:t0",
        ],
        "n": [
            "auto-timeouts:n0", "auto-timeouts:n1", "heat-settings:n0", "heat-settings:n1",
            "mentions-lockdown:n0", "mentions-lockdown:n1",
        ],
        "s": [],
        "c": [],
    },
    "antinuke": {
        "t": [
            "status:t0", "status:t1", "status:t2", "auto-quarantine:t0", "auto-quarantine:t1",
            "auto-quarantine:t2", "auto-quarantine:t3", "auto-quarantine:t4",
        ],
        "n": [],
        "s": [],
        "c": [
            "auto-quarantine:c0",
        ],
    },
    "anfilters": {
        "t": [
            "kicks-bans:t0", "channel-creations:t0", "channel-deletions:t0", "role-creations:t0",
            "role-deletions:t0", "webhook-creations:t0", "webhook-deletions:t0",
        ],
        "n": [
            "kicks-bans:n0", "kicks-bans:n1", "kicks-bans:n2", "channel-creations:n0",
            "channel-creations:n1", "channel-creations:n2", "channel-deletions:n0",
            "channel-deletions:n1", "channel-deletions:n2", "role-creations:n0",
            "role-creations:n1", "role-creations:n2", "role-deletions:n0", "role-deletions:n1",
            "role-deletions:n2", "webhook-creations:n0", "webhook-creations:n1",
            "webhook-creations:n2", "webhook-deletions:n0", "webhook-deletions:n1",
            "webhook-deletions:n2",
        ],
        "s": [],
        "c": [],
    },
}


# ---- generated for the extra pages (verification, lockdown, ...); same source: tools/extract_layout.py
LAYOUT_FREE.update({
    "verification": {
        "t": [
            "general:t0", "general:t1", "general:t2", "general:t3",
        ],
        "n": [
            "general:n0", "wolf-captcha:n0", "wolf-captcha:n1", "wolf-captcha:n2",
            "wolf-captcha:n3",
        ],
        "s": [
            "general:s0", "general:s1", "general:s2", "general:s3",
        ],
        "c": [],
    },
    "lockdown": {
        "t": [
            "_:t0", "_:t1", "_:t2", "_:t3", "lockdown-settings:t0", "lockdown-settings:t1",
            "lockdown-settings:t2",
        ],
        "n": [
            "lockdown-settings:n0",
        ],
        "s": [
            "lockdown-settings:s0",
        ],
        "c": [
            "lockdown-settings:c0",
        ],
    },
    "logging": {
        "t": [
            "wolf-logs:t0", "wolf-logs:t1", "wolf-logs:t2", "wolf-logs:t3", "wolf-logs:t4",
            "wolf-logs:t5", "wolf-logs:t6", "mod-logs:t0", "mod-logs:t1", "mod-logs:t2",
            "mod-logs:t3", "mod-logs:t4", "mod-logs:t5", "mod-logs:t6",
        ],
        "n": [],
        "s": [
            "wolf-logs:s0", "mod-logs:s0",
        ],
        "c": [],
    },
    "backups": {
        "t": [],
        "n": [],
        "s": [],
        "c": [],
    },
    "amwhite": {
        "t": [],
        "n": [],
        "s": [
            "roles:s0", "channels:s0", "categories:s0", "webhooks:s0",
        ],
        "c": [
            "members:c0",
        ],
    },
    "misc": {
        "t": [
            "general:t0", "general:t1", "general:t2", "general:t3", "general:t4",
            "moderation-commands:t0", "moderation-commands:t1", "moderation-commands:t2",
            "moderation-commands:t3",
        ],
        "n": [
            "moderation-commands:n0", "moderation-commands:n1",
        ],
        "s": [
            "statics:s0", "statics:s1", "statics:s2", "statics:s3",
        ],
        "c": [],
    },
    "jraid": {
        "t": [],
        "n": [],
        "s": [],
        "c": [],
    },
})

LAYOUT_PREMIUM_DIFF.update({
    "verification": {
        "t": [
            "general:t0", "general:t1", "general:t2", "general:t3", "wolf-captcha:t0",
            "wolf-captcha:t1", "wolf-captcha:t2",
        ],
        "n": [
            "general:n0", "wolf-captcha:n0", "wolf-captcha:n1", "wolf-captcha:n2",
            "wolf-captcha:n3",
        ],
        "s": [
            "general:s0", "general:s1", "general:s2", "general:s3",
        ],
        "c": [],
    },
    "backups": {
        "t": [
            "backups:t0", "backups:t1", "backups:t2", "backups:t3",
        ],
        "n": [],
        "s": [],
        "c": [],
    },
    "jraid": {
        "t": [
            "join-raid:t0", "join-raid:t1", "join-raid:t2",
        ],
        "n": [],
        "s": [],
        "c": [],
    },
})


def _layouts(page):
    free = LAYOUT_FREE.get(page)
    if free is None:
        return []
    prem = LAYOUT_PREMIUM_DIFF.get(page)
    return [free] + ([{**free, **prem}] if prem else [])


def _matches(layout, data):
    for kind in ("t", "n", "s", "c"):
        got = data.get(kind)
        got = got if isinstance(got, list) else []
        if len(got) != len(layout[kind]):
            return False
    return True


def _text_of(v):
    """The page stores a select as [text, is_placeholder]."""
    if isinstance(v, (list, tuple)):
        return "" if len(v) > 1 and v[1] else str(v[0] if v else "")
    return v


def _legacy_to_k(page, data):
    if not isinstance(data, dict) or isinstance(data.get("k"), dict):
        return data
    layouts = _layouts(page)
    if not layouts:
        return data
    layout = next((lay for lay in layouts if _matches(lay, data)), None)
    if layout is None:
        log.warning("Dashboard page %r has a layout this version does not know; ignoring its saved values "
                    "(open the page in the dashboard and change a setting to re-save it)", page)
        return {"k": {}, "_legacy": data}
    k = {}
    units = data.get("u") if isinstance(data.get("u"), list) else []
    for kind in ("t", "n", "s", "c"):
        values = data.get(kind) if isinstance(data.get(kind), list) else []
        for index, key in enumerate(layout[kind]):
            value = values[index]
            if kind == "n":
                unit = units[index] if index < len(units) else -1
                value = {"v": value, "u": unit}
            elif kind == "s":
                value = _text_of(value)
            k[key] = value
    return {"k": k, "_legacy": data}


class Cfg:
    def __init__(self, pages=None):
        raw = pages if isinstance(pages, dict) else {}
        self.pages = {name: _legacy_to_k(name, value) for name, value in raw.items()}

    def _k(self, page, key):
        d = self.pages.get(page)
        k = d.get("k") if isinstance(d, dict) else None
        return k.get(key) if isinstance(k, dict) else None

    def has(self, page):
        d = self.pages.get(page)
        return isinstance(d, dict) and isinstance(d.get("k"), dict)

    def on(self, page, key):
        v = self._k(page, key)
        return bool(v) if isinstance(v, (bool, int, float)) else False

    def num(self, page, key, default=0.0):
        v = self._k(page, key)
        if isinstance(v, dict):
            v = v.get("v")
        try:
            return float(v)
        except (TypeError, ValueError):
            return float(default)

    def seconds(self, page, key, default=0.0):
        v = self._k(page, key)
        if not isinstance(v, dict):
            return self.num(page, key, default)
        n = self.num(page, key, default)
        try:
            u = int(v.get("u", -1))
        except (TypeError, ValueError):
            u = -1
        return n * UNIT_SECONDS[u] if 0 <= u < len(UNIT_SECONDS) else n

    def text(self, page, key, default=""):
        v = _text_of(self._k(page, key))
        return v.strip() if isinstance(v, str) and v.strip() else default

    def chips(self, page, key):
        v = self._k(page, key)
        return [str(x).strip() for x in v if str(x).strip()] if isinstance(v, list) else []
