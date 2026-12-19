import os
import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from db import init_db, get_all_settings, put_setting, list_bot_guilds, add_review

load_dotenv()
init_db()
app = FastAPI(title="Wolf Control API", version="1.0.0")
# Set WOLF_WEB_ORIGIN to your exact website origin in production.
origin = os.getenv("WOLF_WEB_ORIGIN", "*")
app.add_middleware(CORSMiddleware, allow_origins=[origin] if origin != "*" else ["*"],
                   allow_credentials=False, allow_methods=["GET","PUT","POST","OPTIONS"],
                   allow_headers=["Authorization","Content-Type"])

ALLOWED_PAGES = {
 "manage","automod","antinuke","joingate","verification","wizard","misc","permits",
 "logging","backups","lockdown","appeals","amfilters","fspam","finvite","fmal",
 "fnsfw","fword","flink","amdiscord","amwhite","ampanic","anfilters","anpanic","jraid"
}

async def discord_user(token: str):
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get("https://discord.com/api/v10/users/@me",
                             headers={"Authorization": f"Bearer {token}"})
    if r.status_code != 200:
        raise HTTPException(401, "Discord login expired. Please sign in again.")
    return r.json()

async def authorized_guilds(token: str):
    async with httpx.AsyncClient(timeout=10) as client:
        me = await client.get("https://discord.com/api/v10/users/@me",
                              headers={"Authorization": f"Bearer {token}"})
        if me.status_code != 200:
            raise HTTPException(401, "Invalid Discord access token")
        guilds = await client.get("https://discord.com/api/v10/users/@me/guilds",
                                  headers={"Authorization": f"Bearer {token}"})
    if guilds.status_code != 200:
        raise HTTPException(502, "Could not load Discord servers")
    bot_ids = set(list_bot_guilds())
    result = []
    for g in guilds.json():
        perms = int(g.get("permissions", "0"))
        if (perms & 0x20) or (perms & 0x8):  # Manage Guild or Administrator
            if g["id"] in bot_ids:
                result.append(g)
    return result

async def require_guild(guild_id: str, authorization: str | None):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Missing Discord bearer token")
    token = authorization[7:].strip()
    if not token:
        raise HTTPException(401, "Missing token")
    guilds = await authorized_guilds(token)
    if guild_id not in {g["id"] for g in guilds}:
        raise HTTPException(403, "You must manage this server and Wolf must be in it")
    return token

@app.get("/health")
async def health():
    return {"ok": True, "service": "wolf-api"}

@app.get("/bot-guilds")
async def bot_guilds(authorization: str | None = Header(default=None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Missing Discord bearer token")
    guilds = await authorized_guilds(authorization[7:].strip())
    return [g["id"] for g in guilds]

@app.get("/guilds/{guild_id}/settings")
async def read_settings(guild_id: str, authorization: str | None = Header(default=None)):
    await require_guild(guild_id, authorization)
    return get_all_settings(guild_id)

class SettingBody(BaseModel):
    data: dict = Field(default_factory=dict)

@app.put("/guilds/{guild_id}/settings/{page_id}")
async def save_settings(guild_id: str, page_id: str, body: SettingBody,
                        authorization: str | None = Header(default=None)):
    await require_guild(guild_id, authorization)
    if page_id not in ALLOWED_PAGES:
        raise HTTPException(404, "Unknown Wolf settings page")
    # Preserve the website's serialized controls exactly; bot reads normalized keys too.
    put_setting(guild_id, page_id, body.data)
    return {"ok": True, "guild_id": guild_id, "page_id": page_id}

class ReviewBody(BaseModel):
    rating: int = Field(ge=1, le=5)
    text: str = Field(min_length=1, max_length=1500)

@app.post("/reviews")
async def reviews(body: ReviewBody, authorization: str | None = Header(default=None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Login required")
    await discord_user(authorization[7:].strip())
    add_review(body.rating, body.text.strip())
    return {"ok": True}
