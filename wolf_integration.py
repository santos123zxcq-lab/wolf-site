"""discord.py 2.x extension: load with await bot.load_extension('wolf_integration').

Required bot intents: guilds, members, messages, message_content, moderation.
The bot role needs Manage Messages, Moderate Members, Kick Members, Ban Members,
View Audit Log, Manage Roles and (for optional log messages) Send Messages.
"""
import logging
import time
from datetime import timedelta, datetime, timezone

import discord
from discord.ext import commands, tasks

from cfg import Cfg
from automod import AutoMod, ActionCounter, Msg, JoinInfo, joingate_hits, nuke_exceeded
from wolf_features import AlertGate, admin_alert_text, is_whitelisted
from wolf_store import get_pages, kv_get, save_bot_guilds

log = logging.getLogger("wolf.integration")
RISKY_PERMS = ("administrator", "manage_guild", "manage_roles", "manage_channels",
               "ban_members", "kick_members", "manage_webhooks")

class WolfIntegration(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.automod = AutoMod()
        self.counter = ActionCounter()
        self._cfg_cache = {}   # guild id -> (expires, Cfg): settings are re-read from the database every few seconds
        self._wl_cache = {}    # guild id -> (expires, whitelist set by !wolf whitelist)
        self.alerts = AlertGate(cooldown=300)   # กันแจ้งเตือนแอดมินซ้ำรัวๆ
        self.sync_guilds.start()
        self.cleanup_state.start()

    def cog_unload(self):
        self.sync_guilds.cancel()
        self.cleanup_state.cancel()

    def save_guilds(self):
        # โหมดบอท 2 ตัว: แต่ละตัวบันทึกเซิร์ฟเวอร์ของตัวเองแยกกัน (bot.wolf_kind = "free" / "premium")
        save_bot_guilds(self.bot.guilds, kind=getattr(self.bot, "wolf_kind", None))

    @tasks.loop(minutes=2)
    async def sync_guilds(self):
        self.save_guilds()

    @tasks.loop(minutes=1)
    async def cleanup_state(self):
        self.automod.prune()

    @sync_guilds.before_loop
    async def before_sync(self):
        await self.bot.wait_until_ready()

    def cfg(self, guild_id):
        now = time.monotonic()
        hit = self._cfg_cache.get(guild_id)
        if hit and hit[0] > now:
            return hit[1]
        cfg = Cfg(get_pages(guild_id))
        if len(self._cfg_cache) > 5000:
            self._cfg_cache.clear()
        self._cfg_cache[guild_id] = (now + 5.0, cfg)
        return cfg

    @commands.Cog.listener()
    async def on_guild_join(self, guild):
        self.save_guilds()      # the dashboard lets the owner configure the server right away

    @commands.Cog.listener()
    async def on_guild_remove(self, guild):
        self.save_guilds()
        self._cfg_cache.pop(guild.id, None)

    async def notify(self, guild, message):
        channel = guild.system_channel
        if channel and channel.permissions_for(guild.me).send_messages:
            try:
                await channel.send(message, allowed_mentions=discord.AllowedMentions.none())
            except discord.HTTPException:
                pass

    async def punish(self, member, action, duration=60, reason="Wolf AutoMod"):
        action = (action or "Warn").strip().lower()
        reason = f"{reason} (Wolf)"
        try:
            if action == "ban":
                await member.guild.ban(member, reason=reason, delete_message_seconds=0)
            elif action == "kick":
                await member.kick(reason=reason)
            elif action in ("timeout", "mute"):
                seconds = max(1, min(int(duration or 60), 28 * 24 * 3600))
                await member.timeout(timedelta(seconds=seconds), reason=reason)
            elif action == "warn":
                try:
                    await member.send(f"Warning from **{member.guild.name}**: {reason}")
                except discord.HTTPException:
                    pass
            elif action == "log":
                await self.notify(member.guild, f"⚠️ {member.mention}: {reason}")
            self.bot.dispatch("wolf_case", member.guild, f"🛡️ Wolf **{action}** → {member} (`{member.id}`): {reason}")
        except (discord.Forbidden, discord.HTTPException) as exc:
            log.warning("Could not apply %s to %s in %s: %s", action, member.id, member.guild.id, exc)

    def whitelist_extra(self, guild_id):
        now = time.monotonic()
        hit = self._wl_cache.get(guild_id)
        if hit and hit[0] > now:
            return hit[1]
        data = kv_get(guild_id, "whitelist", {}) or {}
        if len(self._wl_cache) > 5000:
            self._wl_cache.clear()
        self._wl_cache[guild_id] = (now + 5.0, data)
        return data

    def is_whitelisted(self, cfg, message):
        """Whitelist ของ AutoMod: สมาชิก / ยศ / ห้อง / หมวดหมู่ (จากหน้าเว็บ และจากคำสั่ง !wolf whitelist)"""
        channels, cursor = [], getattr(message, "channel", None)
        for _ in range(2):                                   # ห้อง (หรือ thread -> ห้องแม่) + หมวดหมู่ของมัน
            if cursor is None:
                break
            channels.append((cursor.id, getattr(cursor, "name", "")))
            cat = getattr(cursor, "category", None)
            if cat is not None:
                channels.append((cat.id, cat.name))
            cursor = getattr(cursor, "parent", None)
        return is_whitelisted(cfg, self.whitelist_extra(message.guild.id), member_id=message.author.id,
                              roles=[(r.id, r.name) for r in getattr(message.author, "roles", [])], channels=channels)

    async def alert_admins(self, guild, actor, slug, minute, hour):
        """แอดมินทำการอันตรายถี่ผิดปกติ: ไม่ลงโทษ แต่แจ้งเจ้าของเซิร์ฟเวอร์และแอดมินคนอื่นทันที (กันกรณีบัญชีแอดมินถูกแฮ็ก)"""
        if not self.alerts.allow((guild.id, actor.id, slug)):
            return
        text = admin_alert_text(guild.name, actor.mention, actor.id, slug, minute, hour)
        mods = self.bot.get_cog("WolfModules")
        sent = await mods.send_log(guild, 0, text, cards=("wolf-logs",)) if mods else 0
        if not sent:
            await self.notify(guild, text)
        owner = guild.get_member(guild.owner_id)
        others = [m for m in guild.members if m.guild_permissions.administrator and not m.bot and m.id not in (actor.id, guild.owner_id)]
        for target in ([owner] if owner else []) + others[:5]:
            try:
                await target.send(text)
            except (discord.Forbidden, discord.HTTPException):
                pass

    @commands.Cog.listener()
    async def on_message(self, message):
        if not message.guild or message.author.bot or message.webhook_id:
            return
        if not isinstance(message.author, discord.Member):   # author already left the server
            return
        if message.author.id == message.guild.owner_id or message.author.guild_permissions.administrator:
            return      # แอดมิน/เจ้าของ: ไม่ตรวจกิจกรรมปกติ (การเฝ้าดูแอดมินทำใน on_audit_log_entry_create)
        cfg = self.cfg(message.guild.id)
        if self.is_whitelisted(cfg, message):
            return
        verdict = self.automod.process(
            cfg, str(message.guild.id), str(message.author.id),
            Msg(message.content or "", len(message.mentions) + len(message.role_mentions), len(message.attachments)))
        if not verdict.hits:
            return
        if verdict.delete:
            try:
                await message.delete()
            except (discord.Forbidden, discord.NotFound, discord.HTTPException):
                pass
        if verdict.punish:
            action, seconds, reason = verdict.punish
            await self.punish(message.author, action, seconds, reason)
        elif any(h.action.lower() in ("warn", "log") for h in verdict.hits):
            reasons = ", ".join(dict.fromkeys(h.reason for h in verdict.hits))
            await self.notify(message.guild, f"⚠️ ตรวจพบข้อความที่เข้าข่าย AutoMod จาก {message.author.mention}: {reasons}")

    @commands.Cog.listener()
    async def on_member_join(self, member):
        cfg = self.cfg(member.guild.id)
        if not cfg.on("joingate", "general:t0"):
            return
        names = [member.name, member.display_name, getattr(member, "global_name", None), member.nick]
        flags = getattr(member, "public_flags", None)
        verified = bool(getattr(flags, "verified_bot", False)) if flags else False
        info = JoinInfo(is_bot=member.bot, verified_bot=verified,
                        has_avatar=member.avatar is not None,
                        names=[x for x in names if x],
                        account_age=max(0.0, (discord.utils.utcnow() - member.created_at).total_seconds()))
        hits = joingate_hits(cfg, info)

        # Bot-addition protection: only act when audit log identifies a non-admin inviter.
        if member.bot and cfg.on("joingate", "bot-additions:t0"):
            try:
                async for entry in member.guild.audit_logs(limit=8, action=discord.AuditLogAction.bot_add):
                    if entry.target and entry.target.id == member.id:
                        actor = entry.user
                        authorized = bool(actor and (actor.id == member.guild.owner_id or
                                          (getattr(actor, "guild_permissions", None) and
                                           (actor.guild_permissions.administrator or actor.guild_permissions.manage_guild))))
                        if not authorized:
                            hits.append(("bot-additions", cfg.text("joingate", "bot-additions:s0", "Kick"),
                                          "เพิ่มบอทโดยผู้ที่ไม่มีสิทธิ์ผู้ดูแล"))
                        break
            except (discord.Forbidden, discord.HTTPException):
                log.info("Cannot read bot-add audit log in guild %s", member.guild.id)

        for slug, action, reason in hits:
            if cfg.on("joingate", "general:t1"):
                try:
                    await member.send(f"You were flagged by **{member.guild.name}** Join Gate: {reason}")
                except discord.HTTPException:
                    pass
            await self.punish(member, action, 600, reason)
            if action.lower() in ("kick", "ban"):
                break

    async def protect_actor(self, guild, actor, reason):
        if actor.id in (guild.owner_id, self.bot.user.id):
            return
        me = guild.me
        if not me.guild_permissions.manage_roles:
            log.warning("Missing Manage Roles permission in %s", guild.id)
            return
        removable = [role for role in actor.roles
                     if not role.is_default() and not role.managed and role < me.top_role and
                     any(getattr(role.permissions, p, False) for p in RISKY_PERMS)]
        if removable:
            try:
                await actor.remove_roles(*removable, reason=f"Wolf AntiNuke: {reason}")
                await self.notify(guild, f"🛡️ AntiNuke: ถอนบทบาทเสี่ยงของ {actor.mention} แล้ว ({reason})")
                return
            except (discord.Forbidden, discord.HTTPException) as exc:
                log.warning("Could not remove risky roles: %s", exc)
        try:
            await actor.timeout(timedelta(minutes=10), reason=f"Wolf AntiNuke: {reason}")
            await self.notify(guild, f"🛡️ AntiNuke: Timeout {actor.mention} 10 นาที ({reason})")
        except (discord.Forbidden, discord.HTTPException):
            await self.notify(guild, f"⚠️ AntiNuke ตรวจพบการกระทำผิดปกติจาก {actor.mention} แต่บอทไม่มีสิทธิ์ลงโทษ")

    @commands.Cog.listener()
    async def on_audit_log_entry_create(self, entry):
        guild = entry.guild
        cfg = self.cfg(guild.id)
        if not cfg.on("antinuke", "status:t0"):
            return
        action_map = {
            discord.AuditLogAction.ban: "kicks-bans",
            discord.AuditLogAction.kick: "kicks-bans",
            discord.AuditLogAction.channel_create: "channel-creations",
            discord.AuditLogAction.channel_delete: "channel-deletions",
            discord.AuditLogAction.role_create: "role-creations",
            discord.AuditLogAction.role_delete: "role-deletions",
            discord.AuditLogAction.webhook_create: "webhook-creations",
            discord.AuditLogAction.webhook_delete: "webhook-deletions",
        }
        slug = action_map.get(entry.action)
        actor = entry.user
        if not slug or actor is None or actor.bot or actor.id == guild.owner_id or actor.id == self.bot.user.id:
            return
        actor = guild.get_member(actor.id)    # audit entries can carry a plain User; permissions need a Member
        if actor is None:
            return
        minute, hour = self.counter.record(str(guild.id), str(actor.id), slug)
        if nuke_exceeded(cfg, slug, minute, hour):
            if actor.guild_permissions.administrator:
                await self.alert_admins(guild, actor, slug, minute, hour)       # แอดมิน: ไม่ลงโทษ แจ้งเตือนอย่างเดียว
            else:
                await self.protect_actor(guild, actor, f"{slug}: {minute}/min, {hour}/hour")
            self.counter.reset(str(guild.id), str(actor.id), slug)

async def setup(bot):
    await bot.add_cog(WolfIntegration(bot))
    from wolf_modules import WolfModules      # Verification / Lockdown / Backups / Logging / คำสั่ง !wolf
    await bot.add_cog(WolfModules(bot))
