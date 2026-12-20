"""รันบอทปกติ + บอท Premium (+ API ของเว็บ) ในไฟล์เดียว / โปรเซสเดียว

    export WOLF_FREE_TOKEN=...        # โทเค็นบอทปกติ   (หรือใช้ DISCORD_TOKEN)
    export WOLF_PREMIUM_TOKEN=...     # โทเค็นบอท Premium (หรือใช้ DISCORD_PREMIUM_TOKEN)
    export WOLF_CORS_ORIGINS=https://โดเมนเว็บของคุณ
    python run_bots.py

ใส่โทเค็นเป็นตัวแปรสภาพแวดล้อมจะปลอดภัยกว่าเขียนลงไฟล์นี้ (อย่าอัปโหลดไฟล์ที่มีโทเค็นขึ้น GitHub / แชร์ให้ใคร)
ถ้าจำเป็นต้องใส่ในไฟล์ ให้ใส่ในเครื่องหมายคำพูดสองบรรทัดด้านล่าง

ใน Discord Developer Portal ของ *ทั้งสองบอท* ต้องเปิด Server Members Intent และ Message Content Intent
"""
import asyncio
import logging
import os

# ---------------------------------------------------------------------------------------------- โทเค็น (2 ตัว)
FREE_BOT_TOKEN = os.getenv("WOLF_FREE_TOKEN") or os.getenv("DISCORD_TOKEN") or ""            # บอทปกติ
PREMIUM_BOT_TOKEN = os.getenv("WOLF_PREMIUM_TOKEN") or os.getenv("DISCORD_PREMIUM_TOKEN") or ""   # บอท Premium
# ---------------------------------------------------------------------------------------------------------------

PREFIX = os.getenv("WOLF_PREFIX", "!")
RUN_API = os.getenv("WOLF_RUN_API", "1") == "1"            # เปิด API ของเว็บในโปรเซสเดียวกัน (ตั้ง 0 ถ้ารัน uvicorn แยก)
API_HOST = os.getenv("WOLF_API_HOST", "0.0.0.0")
API_PORT = int(os.getenv("PORT") or os.getenv("WOLF_API_PORT") or "8000")

# โหมดนี้ใช้ wolf_kind ของแต่ละบอทตัดสินว่าเป็นบอทไหน: ห้ามให้ตัวแปรของโหมดบอทตัวเดียวมาปนกัน
os.environ.pop("WOLF_PREMIUM_BOT", None)
# แจ้งเตือนการซื้อ Premium เข้าห้องของคุณ ใช้โทเค็นบอทที่อยู่ในเซิร์ฟเวอร์นั้น (ตั้ง WOLF_NOTIFY_BOT_TOKEN เองได้)
os.environ.setdefault("WOLF_NOTIFY_BOT_TOKEN", FREE_BOT_TOKEN or PREMIUM_BOT_TOKEN)

import discord                                   # noqa: E402
from discord.ext import commands                 # noqa: E402

from wolf_multi import REG, should_dispatch      # noqa: E402

log = logging.getLogger("wolf.run")


class WolfBot(commands.Bot):
    """บอทที่รู้ว่าตัวเองเป็น "free" หรือ "premium" และไม่รับ event ของเซิร์ฟเวอร์ที่อีกตัวเป็นผู้ดูแลอยู่"""

    def __init__(self, kind, **kwargs):
        super().__init__(**kwargs)
        self.wolf_kind = kind
        REG.register(kind, self)

    def owns(self, guild_id):
        return REG.owns(self.wolf_kind, guild_id)

    def dispatch(self, event_name, /, *args, **kwargs):
        if should_dispatch(self.wolf_kind, event_name, args, kwargs):
            super().dispatch(event_name, *args, **kwargs)


def make_bot(kind):
    intents = discord.Intents.default()          # guilds, messages, moderation (audit log events)
    intents.members = True
    intents.message_content = True
    return WolfBot(kind, command_prefix=PREFIX, intents=intents)


async def run_bot(kind, token):
    bot = make_bot(kind)
    try:
        async with bot:
            await bot.load_extension("wolf_integration")
            log.info("starting %s bot", kind)
            await bot.start(token)
    except discord.LoginFailure:
        log.error("โทเค็นบอท %s ไม่ถูกต้อง (Invalid token) — ตรวจ WOLF_%s_TOKEN", kind, kind.upper())
    except discord.PrivilegedIntentsRequired:
        log.error("บอท %s ยังไม่ได้เปิด Server Members Intent / Message Content Intent ใน Developer Portal", kind)
    except Exception:
        log.exception("บอท %s หยุดทำงาน", kind)


async def run_api():
    import uvicorn
    from api import app
    server = uvicorn.Server(uvicorn.Config(app, host=API_HOST, port=API_PORT, log_level="info"))
    await server.serve()


async def main():
    logging.basicConfig(level=logging.INFO)
    if FREE_BOT_TOKEN and FREE_BOT_TOKEN == PREMIUM_BOT_TOKEN:
        raise SystemExit("โทเค็นบอทปกติกับบอท Premium เป็นโทเค็นเดียวกัน — ต้องเป็นบอท 2 ตัวที่ต่างกัน")
    jobs = []
    if FREE_BOT_TOKEN:
        jobs.append(run_bot("free", FREE_BOT_TOKEN))
    else:
        log.warning("ไม่มีโทเค็นบอทปกติ (WOLF_FREE_TOKEN) — บอทปกติจะไม่ทำงาน")
    if PREMIUM_BOT_TOKEN:
        jobs.append(run_bot("premium", PREMIUM_BOT_TOKEN))
    else:
        log.warning("ไม่มีโทเค็นบอท Premium (WOLF_PREMIUM_TOKEN) — ผู้ซื้อ Premium จะปลดล็อกฟีเจอร์ไม่ได้")
    if not jobs:
        raise SystemExit("ต้องมีโทเค็นอย่างน้อย 1 ตัว")
    if RUN_API:
        jobs.append(run_api())
    await asyncio.gather(*jobs)          # แต่ละงานจับ error ของตัวเอง บอทตัวหนึ่งพังไม่ล้มอีกตัว


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
