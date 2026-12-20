"""Wolf Dashboard API. Run with: uvicorn api:app --host 0.0.0.0 --port 8000"""
import hashlib
import hmac
import json
import logging
import os
import time
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from wolf_store import (PAGE_IDS, init_db, connect, get_bot_guild_ids, get_bot_kinds, guild_unlock_info, get_pages, save_page, clean_page_data,
                        get_premium, grant_seat, revoke_seat, extend_seat_by_subscription, take_pending_period,
                        end_subscription, claim_event, release_event)

log = logging.getLogger("wolf.api")


@asynccontextmanager
async def lifespan(_app):
    init_db()
    yield


app = FastAPI(title="Wolf Dashboard API", version="1.1.0", lifespan=lifespan)
origins = [x.strip() for x in os.getenv("WOLF_CORS_ORIGINS", "*").split(",") if x.strip()]
if "*" in origins:
    log.warning("WOLF_CORS_ORIGINS is not set: any website may call this API. Set it to your dashboard domain.")
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=False,
                   allow_methods=["GET", "PUT", "POST", "OPTIONS"], allow_headers=["Authorization", "Content-Type"])

class PagePayload(BaseModel):
    data: dict[str, Any] = Field(default_factory=dict)

class ReviewPayload(BaseModel):
    rating: int = Field(ge=1, le=5)
    text: str = Field(min_length=1, max_length=2000)

# The dashboard saves each page ~0.6 s after a change; asking Discord twice for every save would hit its rate
# limits. Cache the answer briefly, keyed by a hash of the token (the token itself is never stored).
CACHE_SECONDS = 60
_cache: dict[str, tuple[float, dict, list]] = {}


def _cache_key(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def _discord_get(path: str, token: str):
    async with httpx.AsyncClient(timeout=10) as client:
        return await client.get(f"https://discord.com/api/v10{path}", headers={"Authorization": f"Bearer {token}"})


async def discord_user(token: str):
    if not token or len(token) > 4096:
        raise HTTPException(401, "Missing or invalid Discord access token")
    hit = _cache.get(_cache_key(token))
    if hit and hit[0] > time.monotonic():
        return hit[1]
    response = await _discord_get("/users/@me", token)
    if response.status_code != 200:
        raise HTTPException(401, "Discord authorization expired or invalid")
    return response.json()


async def user_guilds(token: str):
    user = await discord_user(token)
    key = _cache_key(token)
    hit = _cache.get(key)
    if hit and hit[0] > time.monotonic():
        return user, hit[2]
    response = await _discord_get("/users/@me/guilds?with_counts=false", token)
    if response.status_code != 200:
        raise HTTPException(401, "Could not verify Discord server permissions")
    guilds = response.json()
    if len(_cache) > 2000:
        _cache.clear()
    _cache[key] = (time.monotonic() + CACHE_SECONDS, user, guilds)
    return user, guilds


async def require_guild_manager(token: str, guild_id: str):
    user, guilds = await user_guilds(token)
    guild = next((g for g in guilds if str(g.get("id")) == str(guild_id)), None)
    if not guild:
        raise HTTPException(403, "You are not a member of this Discord server")
    try:
        perms = int(guild.get("permissions", "0"))
    except (TypeError, ValueError):
        perms = 0
    if not (perms & 0x8 or perms & 0x20):  # ADMINISTRATOR or MANAGE_GUILD
        raise HTTPException(403, "Manage Server permission is required")
    return user

def bearer(authorization: str | None):
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Bearer token required")
    return authorization[7:].strip()

@app.get("/health")
def health():
    return {"ok": True, "service": "wolf-dashboard-api"}

@app.get("/bot-guilds")
async def bot_guilds(authorization: str | None = Header(default=None)):
    await discord_user(bearer(authorization))
    return get_bot_guild_ids()

@app.get("/bot-guilds/kinds")
async def bot_guild_kinds(authorization: str | None = Header(default=None)):
    """{"free": [...], "premium": [...]} — บอทฟรี / บอท Premium อยู่เซิร์ฟเวอร์ไหนบ้าง"""
    await discord_user(bearer(authorization))
    return get_bot_kinds()

@app.get("/guilds/{guild_id}/premium")
async def guild_premium(guild_id: str, authorization: str | None = Header(default=None)):
    """หน้าเว็บเรียกเมื่อเลือกเซิร์ฟเวอร์: unlocked=true เมื่อมีบอท Premium อยู่ในเซิร์ฟเวอร์ *และ* เซิร์ฟเวอร์มีที่นั่งที่ใช้งานอยู่"""
    await require_guild_manager(bearer(authorization), guild_id)
    return guild_unlock_info(guild_id)

@app.get("/guilds/{guild_id}/settings")
async def read_settings(guild_id: str, authorization: str | None = Header(default=None)):
    await require_guild_manager(bearer(authorization), guild_id)
    if guild_id not in get_bot_guild_ids():
        raise HTTPException(409, "Wolf bot is not in this server yet")
    return get_pages(guild_id)

@app.put("/guilds/{guild_id}/settings/{page_id}")
async def write_settings(guild_id: str, page_id: str, payload: PagePayload,
                         authorization: str | None = Header(default=None)):
    await require_guild_manager(bearer(authorization), guild_id)
    if guild_id not in get_bot_guild_ids():
        raise HTTPException(409, "Wolf bot is not in this server yet")
    if page_id not in PAGE_IDS:
        raise HTTPException(400, "Unknown page id")
    try:
        clean_page_data(payload.data)
    except ValueError as exc:
        raise HTTPException(413 if "large" in str(exc) else 400, str(exc))
    save_page(guild_id, page_id, payload.data)
    return {"ok": True, "guild_id": guild_id, "page_id": page_id}

@app.post("/reviews")
async def create_review(payload: ReviewPayload, authorization: str | None = Header(default=None)):
    user = await discord_user(bearer(authorization))
    with connect() as db:
        cur = db.execute("INSERT INTO reviews(user_id,rating,text) VALUES(?,?,?)",
                         (str(user["id"]), payload.rating, payload.text.strip()))
        review_id = cur.lastrowid
    return {"ok": True, "id": review_id}


# ---------------- Premium ----------------
# GET  /me/premium           -> {user_id, active, plan, expires_at, seats:[...]}   (Discord Bearer token)
# POST /stripe/webhook       -> Stripe (ตั้ง event: checkout.session.completed, checkout.session.async_payment_succeeded,
#                               invoice.paid, customer.subscription.deleted, customer.subscription.updated)
# POST /admin/premium        -> ให้/ถอนสิทธิ์ด้วยมือ header X-Admin-Token (env WOLF_ADMIN_TOKEN)
#
# กติกา: จ่าย 1 ครั้ง = 1 เซิร์ฟเวอร์ (ที่นั่ง 1 ที่) client_reference_id = "<discord id>_<guild id>"
# ถ้าลิงก์ถูกแก้ให้ใส่หลายเซิร์ฟเวอร์ จะใช้เฉพาะตัวแรก ที่เหลือทิ้ง  ซื้อให้เซิร์ฟเวอร์ใหม่ = ที่นั่งใหม่
# ซื้อให้เซิร์ฟเวอร์เดิมที่ยังมีที่นั่ง = ต่ออายุที่นั่งนั้น  รายเดือนตัดซ้ำ: invoice.paid ต่ออายุให้เอง
# ยกเลิก/เก็บเงินไม่สำเร็จ: customer.subscription.deleted ปิดที่นั่ง (บอท Premium จะออกจากเซิร์ฟเวอร์เอง)
STRIPE_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "")
ADMIN_TOKEN = os.getenv("WOLF_ADMIN_TOKEN", "")
# รหัส Payment Link (plink_...) ของแพ็กเกจรายเดือน/รายปี  ใช้ตัดสินว่าจ่ายแพ็กเกจไหน (ปลอดภัยกว่าเดาจากสกุลเงิน)
PLINK_MONTHLY = os.getenv("WOLF_PLINK_MONTHLY", "")
PLINK_YEARLY = os.getenv("WOLF_PLINK_YEARLY", "")
# Channel that gets a message whenever someone buys Premium. The bot whose token is used must be in that server
# and be allowed to View Channel + Send Messages there.
NOTIFY_CHANNEL_ID = os.getenv("WOLF_NOTIFY_CHANNEL_ID", "1584081715582738513")
NOTIFY_BOT_TOKEN = os.getenv("WOLF_NOTIFY_BOT_TOKEN") or os.getenv("DISCORD_TOKEN", "")


async def notify(text: str):
    if not NOTIFY_BOT_TOKEN or not NOTIFY_CHANNEL_ID:
        log.warning("Premium notification skipped: set WOLF_NOTIFY_BOT_TOKEN (or DISCORD_TOKEN)")
        return
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.post(f"https://discord.com/api/v10/channels/{NOTIFY_CHANNEL_ID}/messages",
                                  headers={"Authorization": f"Bot {NOTIFY_BOT_TOKEN}"},
                                  json={"content": text[:1900], "allowed_mentions": {"parse": []}})
        if r.status_code >= 300:
            log.warning("Premium notification failed: %s %s", r.status_code, r.text[:200])
    except Exception:  # never fail the webhook because of a notification
        log.exception("Premium notification error")


async def notify_purchase(uid: str, plan: str, obj: dict, gid: str, renewal: bool = False):
    amount = obj.get("amount_total")
    money = f"{amount / 100:.2f} {str(obj.get('currency', '')).upper()}" if isinstance(amount, int) else "-"
    await notify(f"\U0001F48E **{'ต่ออายุ' if renewal else 'มีคนซื้อ'} Premium!**\n"
                 f"ผู้ซื้อ: <@{uid}> (`{uid}`)\n"
                 f"แพ็กเกจ: {'รายปี' if plan == 'y' else 'รายเดือน'} · ยอด: {money}\n"
                 f"เซิร์ฟเวอร์: `{gid}`\n"
                 f"Stripe: `{obj.get('id', '-')}`")


@app.get("/me/premium")
async def me_premium(authorization: str | None = Header(default=None)):
    user = await discord_user(bearer(authorization))
    return {"user_id": str(user["id"]), **get_premium(str(user["id"]))}


def _verify_stripe(payload: bytes, header: str, secret: str, tolerance: int = 300) -> bool:
    try:
        parts = dict(p.split("=", 1) for p in header.split(","))
        ts, sig = parts["t"], parts["v1"]
    except (KeyError, ValueError):
        return False
    if abs(time.time() - int(ts)) > tolerance:
        return False
    expected = hmac.new(secret.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig)


def parse_reference(ref: str):
    """"<discord id>_<guild id>[-<guild id>...]" -> (uid, guild_id, ignored) ใช้ได้ *เซิร์ฟเวอร์เดียว*: ตัวแรกที่ถูกต้อง"""
    uid, _, rest = (ref or "").partition("_")
    gids = [g for g in rest.split("-") if g.isdigit() and 5 <= len(g) <= 25]
    return (uid if uid.isdigit() else ""), (gids[0] if gids else ""), max(0, len(gids) - 1)


def _plan_of(obj: dict) -> str:
    link = str(obj.get("payment_link") or "")
    if link and link == PLINK_YEARLY:
        return "y"
    if link and link == PLINK_MONTHLY:
        return "m"
    log.warning("WOLF_PLINK_MONTHLY / WOLF_PLINK_YEARLY not matched; guessing plan from currency")
    return "y" if str(obj.get("currency", "")).lower() == "thb" else "m"   # รายปีตั้งราคาเป็น THB รายเดือนเป็น USD


def _id_of(value) -> str:
    return str(value.get("id", "")) if isinstance(value, dict) else str(value or "")


def _invoice_subscription(inv: dict) -> str:
    sub = inv.get("subscription")
    if not sub:   # Stripe API เวอร์ชันใหม่ย้ายไปอยู่ใต้ parent.subscription_details
        sub = ((inv.get("parent") or {}).get("subscription_details") or {}).get("subscription")
    return _id_of(sub)


def _invoice_period_end(inv: dict) -> int:
    ends = [int((line.get("period") or {}).get("end") or 0) for line in (inv.get("lines") or {}).get("data", [])]
    return max(ends, default=0)


async def _on_checkout(obj: dict):
    if obj.get("payment_status") not in ("paid", "no_payment_required"):
        return
    uid, gid, ignored = parse_reference(str(obj.get("client_reference_id") or ""))
    if ignored:
        log.warning("Checkout %s listed %d extra servers; only the first is used (1 payment = 1 server)", obj.get("id"), ignored)
    if not uid or not gid:
        log.warning("Stripe checkout without a valid client_reference_id: %s", obj.get("id"))
        await notify(f"⚠️ **มีการจ่ายเงินแต่ไม่ระบุเซิร์ฟเวอร์** ต้องจัดการด้วยมือ (/admin/premium หรือคืนเงิน)\n"
                     f"Stripe: `{obj.get('id', '-')}` · ref: `{str(obj.get('client_reference_id') or '-')[:80]}`")
        return
    plan = _plan_of(obj)
    sub = _id_of(obj.get("subscription")) if obj.get("mode") == "subscription" else ""
    grant_seat(uid, gid, plan, source="stripe:" + str(obj.get("id", "")), sub_id=sub)
    if sub:
        pending = take_pending_period(sub)      # invoice.paid มาก่อน checkout
        if pending:
            extend_seat_by_subscription(sub, pending)
    if ignored:
        await notify(f"⚠️ ผู้ซื้อ <@{uid}> ส่งรายชื่อเซิร์ฟเวอร์มา {ignored + 1} แห่งในการจ่าย 1 ครั้ง ระบบให้เฉพาะ `{gid}`")
    await notify_purchase(uid, plan, obj, gid)


async def _on_invoice_paid(inv: dict):
    sub, end = _invoice_subscription(inv), _invoice_period_end(inv)
    if not sub or not end:
        log.warning("invoice.paid without subscription/period (invoice %s) ignored", inv.get("id"))
        return
    extend_seat_by_subscription(sub, end)


async def _handle(event: dict):
    kind, obj = event.get("type"), (event.get("data") or {}).get("object") or {}
    if kind in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
        await _on_checkout(obj)
    elif kind == "invoice.paid":
        await _on_invoice_paid(obj)
    elif kind == "customer.subscription.deleted" or (
            kind == "customer.subscription.updated" and obj.get("status") in ("canceled", "unpaid", "incomplete_expired")):
        closed = end_subscription(str(obj.get("id", "")))
        if closed:
            await notify(f"📉 Subscription `{obj.get('id')}` สิ้นสุด — ปิด Premium {closed} เซิร์ฟเวอร์")
    elif kind == "invoice.payment_failed":
        log.warning("Subscription payment failed: invoice %s (Stripe จะลองเก็บใหม่เอง)", obj.get("id"))


@app.post("/stripe/webhook")
async def stripe_webhook(request: Request, stripe_signature: str | None = Header(default=None)):
    if not STRIPE_SECRET:
        raise HTTPException(503, "STRIPE_WEBHOOK_SECRET is not configured")
    raw = await request.body()
    if not stripe_signature or not _verify_stripe(raw, stripe_signature, STRIPE_SECRET):
        raise HTTPException(400, "Bad signature")
    try:
        event = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "Bad payload")
    event_id = str(event.get("id") or "")
    if not event_id:
        raise HTTPException(400, "Missing event id")
    if not claim_event(event_id):
        return {"ok": True, "duplicate": True}      # Stripe ส่งซ้ำ: ห้ามต่ออายุซ้ำ
    try:
        await _handle(event)
    except Exception:
        release_event(event_id)                      # ให้ Stripe ลองส่งใหม่
        log.exception("Stripe event %s failed", event_id)
        raise HTTPException(500, "Webhook handler failed")
    return {"ok": True}


class GrantPayload(BaseModel):
    user_id: str = Field(default="", pattern=r"^(\d{5,25})?$")
    guild_id: str = Field(default="", pattern=r"^(\d{5,25})?$")
    plan: str = Field(default="m", pattern="^[my]$")
    revoke: bool = False
    days: float | None = Field(default=None, gt=0, le=3660)


@app.post("/admin/premium")
def admin_premium(payload: GrantPayload, x_admin_token: str | None = Header(default=None)):
    if not ADMIN_TOKEN or not x_admin_token or not hmac.compare_digest(x_admin_token, ADMIN_TOKEN):
        raise HTTPException(403, "Forbidden")
    if payload.revoke:
        if not payload.guild_id and not payload.user_id:
            raise HTTPException(400, "guild_id or user_id required")
        revoke_seat(guild_id=payload.guild_id or None, user_id=None if payload.guild_id else payload.user_id)
    else:
        if not payload.guild_id or not payload.user_id:
            raise HTTPException(400, "user_id and guild_id are required (1 seat = 1 server)")
        grant_seat(payload.user_id, payload.guild_id, payload.plan, payload.days, source="admin")
    return {"ok": True, **(get_premium(payload.user_id) if payload.user_id else {})}
