import os, re, json, time, asyncio
from collections import defaultdict, deque
from pathlib import Path
import discord
from discord.ext import commands
from discord import app_commands
from dotenv import load_dotenv
from db import init_db, set_bot_guild, remove_bot_guild, get_setting, get_all_settings

load_dotenv()
TOKEN = os.getenv("DISCORD_BOT_TOKEN")
if not TOKEN:
    raise RuntimeError("Set DISCORD_BOT_TOKEN in .env")
init_db()

intents = discord.Intents.default()
intents.guilds = True
intents.members = True
intents.message_content = True
bot = commands.Bot(command_prefix="!", intents=intents)
recent = defaultdict(lambda: defaultdict(deque))
warned = set()

def page(guild_id, key):
    return get_setting(guild_id, key) or {}

def enabled(data, index=0):
    # Website serializer stores switches in `t` as 1/0. Exact control-to-feature
    # mapping is intentionally not guessed until each UI control is mapped.
    vals = data.get("t", [])
    return bool(vals[index]) if len(vals) > index else False

def is_enabled(guild_id, page_id, default=False):
    data = page(guild_id, page_id)
    # Optional explicit normalized keys can be used by API/admin tooling.
    return bool(data.get("enabled", default))

def action_channel(guild, page_id):
    data = page(guild.id, page_id)
    cid = data.get("channel_id") or data.get("log_channel_id")
    return guild.get_channel(int(cid)) if str(cid or "").isdigit() else None

@bot.event
async def on_ready():
    for g in bot.guilds:
        set_bot_guild(g.id)
    try:
        await bot.tree.sync()
    except Exception as e:
        print("Slash command sync error:", e)
    print(f"Wolf online as {bot.user} in {len(bot.guilds)} servers")

@bot.event
async def on_guild_join(guild):
    set_bot_guild(guild.id)

@bot.event
async def on_guild_remove(guild):
    remove_bot_guild(guild.id)

@bot.event
async def on_message(message):
    if message.author.bot or not message.guild:
        return
    gid = str(message.guild.id)
    cfg = page(gid, "automod")
    filters = page(gid, "amfilters")
    spam_cfg = page(gid, "fspam")
    invite_cfg = page(gid, "finvite")
    link_cfg = page(gid, "flink")
    now = time.monotonic()
    q = recent[gid][message.author.id]
    q.append((now, message.content))
    while q and now - q[0][0] > 8:
        q.popleft()

    # Normalized config keys are safe to use immediately; UI array mapping requires
    # an explicit field map from the website's individual controls.
    if cfg.get("enabled", False):
        reason = None
        threshold = int(spam_cfg.get("threshold", cfg.get("spam_threshold", 5)))
        window = int(spam_cfg.get("window_seconds", cfg.get("spam_window_seconds", 8)))
        same_text = sum(1 for _, content in q if content == message.content)
        if spam_cfg.get("enabled", cfg.get("anti_spam", False)) and len(q) >= threshold:
            reason = "ส่งข้อความถี่เกินกำหนด"
        if invite_cfg.get("enabled", cfg.get("block_invites", False)) and re.search(r"(discord\.gg/|discord\.com/invite/)", message.content, re.I):
            reason = "ส่งลิงก์เชิญ Discord"
        if link_cfg.get("enabled", cfg.get("block_links", False)) and re.search(r"https?://", message.content, re.I):
            allowed = filters.get("allowed_domains", [])
            domains = re.findall(r"https?://([^/\s]+)", message.content, re.I)
            if not any(any(d.lower().endswith(x.lower()) for x in allowed) for d in domains):
                reason = "ส่งลิงก์ที่ไม่ได้รับอนุญาต"
        bad_words = filters.get("blocked_words", [])
        if any(w and w.casefold() in message.content.casefold() for w in bad_words):
            reason = "ใช้คำที่ถูกห้าม"
        if reason:
            try:
                await message.delete()
                await message.channel.send(f"{message.author.mention} ข้อความถูกลบ: {reason}", delete_after=6)
            except discord.Forbidden:
                pass
    await bot.process_commands(message)

@bot.event
async def on_member_join(member):
    gid = str(member.guild.id)
    raid = page(gid, "jraid")
    if raid.get("enabled", False):
        threshold = int(raid.get("join_threshold", 8))
        window = int(raid.get("window_seconds", 10))
        key = (gid, "joins")
        q = recent[key[0]][-1] if False else None
        # Join-rate enforcement is completed in the later full raid policy mapping.
    gate = page(gid, "joingate")
    if gate.get("enabled", False):
        role_id = gate.get("quarantine_role_id")
        role = member.guild.get_role(int(role_id)) if str(role_id or "").isdigit() else None
        if role:
            try:
                await member.add_roles(role, reason="Wolf Join Gate")
            except discord.Forbidden:
                pass

@app.event
async def on_audit_log_entry_create(entry):
    if not entry.guild:
        return
    cfg = page(entry.guild.id, "antinuke")
    if not cfg.get("enabled", False):
        return
    # Safe default: log suspicious admin actions; no automatic ban/kick until limits
    # and trusted-user exemptions are configured and tested.
    channel = action_channel(entry.guild, "logging")
    if channel:
        try:
            await channel.send(f"⚠️ AntiNuke: ตรวจพบ `{entry.action.name}` โดย {entry.user}")
        except discord.Forbidden:
            pass

wolf = app_commands.Group(name="wolf", description="Wolf server control")

@wolf.command(name="status", description="ตรวจสอบสถานะ Wolf")
async def wolf_status(interaction: discord.Interaction):
    await interaction.response.send_message(
        f"🐺 Wolf ออนไลน์ | เซิร์ฟเวอร์ที่เชื่อมอยู่ {len(bot.guilds)} แห่ง",
        ephemeral=True)

@wolf.command(name="config", description="ดูค่าตั้งค่าระบบ Wolf")
async def wolf_config(interaction: discord.Interaction):
    if not interaction.guild:
        return await interaction.response.send_message("ใช้คำสั่งนี้ในเซิร์ฟเวอร์เท่านั้น", ephemeral=True)
    data = get_all_settings(interaction.guild.id)
    pages = ", ".join(sorted(data)) or "ยังไม่มีการตั้งค่าจากเว็บไซต์"
    await interaction.response.send_message(f"หน้าตั้งค่าที่บันทึกแล้ว: {pages}", ephemeral=True)

@wolf.command(name="lockdown", description="ล็อกช่องข้อความในเซิร์ฟเวอร์")
@app_commands.checks.has_permissions(manage_channels=True)
async def wolf_lockdown(interaction: discord.Interaction):
    if not interaction.guild:
        return await interaction.response.send_message("ใช้ในเซิร์ฟเวอร์เท่านั้น", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    done = 0
    for channel in interaction.guild.text_channels:
        overwrite = channel.overwrites_for(interaction.guild.default_role)
        if overwrite.send_messages is not False:
            overwrite.send_messages = False
            try:
                await channel.set_permissions(interaction.guild.default_role, overwrite=overwrite,
                                              reason=f"Wolf lockdown by {interaction.user}")
                done += 1
            except discord.Forbidden:
                pass
    await interaction.followup.send(f"🔒 ล็อกช่องสำเร็จ {done} ช่อง", ephemeral=True)

@wolf.command(name="unlock", description="ปลดล็อกช่องข้อความที่ Wolf ล็อก")
@app_commands.checks.has_permissions(manage_channels=True)
async def wolf_unlock(interaction: discord.Interaction):
    if not interaction.guild:
        return await interaction.response.send_message("ใช้ในเซิร์ฟเวอร์เท่านั้น", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    done = 0
    for channel in interaction.guild.text_channels:
        overwrite = channel.overwrites_for(interaction.guild.default_role)
        if overwrite.send_messages is False:
            overwrite.send_messages = None
            try:
                await channel.set_permissions(interaction.guild.default_role, overwrite=overwrite,
                                              reason=f"Wolf unlock by {interaction.user}")
                done += 1
            except discord.Forbidden:
                pass
    await interaction.followup.send(f"🔓 ปลดล็อกช่องสำเร็จ {done} ช่อง", ephemeral=True)

@wolf.command(name="backup", description="สำรองค่าตั้งค่า Wolf เป็น JSON")
@app_commands.checks.has_permissions(manage_guild=True)
async def wolf_backup(interaction: discord.Interaction):
    if not interaction.guild:
        return await interaction.response.send_message("ใช้ในเซิร์ฟเวอร์เท่านั้น", ephemeral=True)
    data = get_all_settings(interaction.guild.id)
    path = Path("backups")
    path.mkdir(exist_ok=True)
    file = path / f"wolf-{interaction.guild.id}-{int(time.time())}.json"
    file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    await interaction.response.send_message("ไฟล์สำรองค่าตั้งค่า:", file=discord.File(file), ephemeral=True)

bot.tree.add_command(wolf)

bot.run(TOKEN)
