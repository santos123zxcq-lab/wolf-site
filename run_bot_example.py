"""Minimal bot entrypoint that loads the Wolf integration.  Usage:  DISCORD_TOKEN=... python run_bot_example.py
Turn on "Server Members Intent" and "Message Content Intent" for the bot in the Discord Developer Portal first.
Use the same WOLF_DB_PATH for this process and for the API (uvicorn api:app)."""
import asyncio
import logging
import os

import discord
from discord.ext import commands

logging.basicConfig(level=logging.INFO)
intents = discord.Intents.default()      # includes guilds, messages and moderation (audit log events)
intents.members = True
intents.message_content = True
bot = commands.Bot(command_prefix="!", intents=intents)


async def main():
    async with bot:
        await bot.load_extension("wolf_integration")
        await bot.start(os.environ["DISCORD_TOKEN"])

if __name__ == "__main__":
    asyncio.run(main())
