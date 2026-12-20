"""ฟีเจอร์ที่หน้าเว็บมีแต่บอทยังไม่เคยทำ: Verification, Lockdown, Backups, Logging (+ Join Raid แบบพื้นฐาน, คำสั่ง !wolf)

โหลดอัตโนมัติจาก wolf_integration.setup() — ไม่ต้องโหลดแยก  ตรรกะล้วนอยู่ใน wolf_features.py
Intents: guilds, members, messages, message_content, voice_states, invites, moderation (ค่า default + members + message_content)
สิทธิ์บอทที่ต้องใช้เพิ่ม: Manage Channels (Lockdown/Backups), Manage Roles, Ban Members (ดู Bans ใน Backup), Send Messages/Embed/Attach Files
"""
import asyncio
import io
import logging
import os
import time
import typing
from datetime import datetime, timezone

import discord
from discord.ext import commands, tasks

from cfg import Cfg
from wolf_features import (
    LOG_CARDS, LOG_CHANNEL, LOG_FALLBACK_NAMES, LOG_INVITE, LOG_MEMBER, LOG_MESSAGE, LOG_MOD, LOG_ROLE, LOG_VOICE,
    MODE_CHANNEL, MODE_DM, MODE_INSTANT, RaidDetector, backup_settings, check_answer, is_suspicious, lock_settings,
    lockable_channels, log_cards_for, log_channel_ref, make_code, make_math_challenge, make_snapshot, match_ref,
    pick, plan_restore, render_captcha, tri, trim, untri, verify_settings)
from wolf_store import (delete_backup, get_backup, get_pages, guild_premium_active, guild_premium_info, kv_del, kv_get, kv_list,
                        kv_set, list_backups, save_backup, set_switch)

log = logging.getLogger("wolf.modules")
RISKY_PERMS = ("administrator", "manage_guild", "manage_roles", "manage_channels",
               "ban_members", "kick_members", "manage_webhooks")
SWITCH_KEY = {"channels": "_:t0", "roles": "_:t1", "kick": "_:t2", "ban": "_:t3"}
RAID_LOCK_SECONDS = 600
# บอท Premium (รันด้วย WOLF_PREMIUM_BOT=1): เซิร์ฟเวอร์ไหนไม่มี Premium ที่ใช้งานอยู่ บอทจะแจ้งเจ้าของแล้วออกเอง
PREMIUM_BOT = os.getenv("WOLF_PREMIUM_BOT", "") == "1"
LEAVE_AFTER = float(os.getenv("WOLF_LEAVE_AFTER_MINUTES", "60")) * 60            # หลังรู้ว่าไม่มี Premium รอกี่นาทีก่อนออก
KEEP_GUILDS = {int(x) for x in os.getenv("WOLF_KEEP_GUILDS", "").replace(" ", "").split(",") if x.isdigit()}   # ไม่ออกจากเซิร์ฟเวอร์เหล่านี้
WARN_BEFORE = 3 * 86400                                                          # เตือนเจ้าของก่อนหมดอายุกี่วัน
PREMIUM_NEEDED = ("ต้องใช้ Premium — เซิร์ฟเวอร์นี้ยังไม่มี Premium ที่ใช้งานอยู่ (ซื้อหรือต่ออายุได้ที่เว็บ แล้วเลือกเซิร์ฟเวอร์นี้ "
                  "และต้องเชิญ **บอท Premium** เข้าเซิร์ฟเวอร์ด้วย — บอทปกติใช้ฟีเจอร์ Premium ไม่ได้)")
QUARANTINE_NAME = "Quarantine"
QDENY = {"view_channel": False, "send_messages": False, "connect": False, "add_reactions": False}
HELP = ("**Wolf** — คำสั่งสำหรับแอดมิน\n"
        "`!wolf setup` สร้างห้อง wolf-logs / modlogs / verify และยศ Member / Unverified แล้วตั้งค่าให้อัตโนมัติ\n"
        "`!wolf status` ตรวจว่าแต่ละระบบพร้อมใช้งานหรือยัง\n"
        "`!wolf set <logs|modlogs|verify-channel> #ห้อง` · `!wolf set <quarantine-role|main-role> @ยศ` · `!wolf set <ชื่อ> reset`\n"
        "`!wolf whitelist add|remove|list` (สมาชิก/ยศ/ห้อง/หมวดหมู่ที่ AutoMod ข้าม)\n"
        "`!wolf verify panel` โพสต์ปุ่มยืนยันตัวตน · `!wolf lock` / `!wolf unlock`\n"
        "`!wolf quarantine @สมาชิก` กักกันเอง · `!wolf release @สมาชิก` ปล่อยและคืนยศ · `!wolf trust add|remove|list @สมาชิก`\n"
        "`!wolf gate on confirm` / `!wolf gate off` ให้ห้องมองเห็นได้เฉพาะยศ Member\n"
        "`!wolf backup create|list|load <id> confirm|delete <id>`")


class _Ch:
    """ห้องแบบย่อสำหรับตัวเลือก Lockdown"""
    def __init__(self, ch):
        t = ch.type.name
        self.obj, self.id, self.name = ch, ch.id, ch.name
        self.kind = "text" if t in ("text", "news") else "voice" if t in ("voice", "stage_voice") else t


# ------------------------------------------------------------------ ปุ่มยืนยันตัวตน (ใช้ได้ทั้งในห้องและใน DM, ทนการรีสตาร์ท)
class VerifyButton(discord.ui.DynamicItem[discord.ui.Button], template=r"wolf:verify:(?P<gid>[0-9]+)"):
    def __init__(self, gid):
        super().__init__(discord.ui.Button(label="ยืนยันตัวตน / Verify", style=discord.ButtonStyle.success,
                                           custom_id=f"wolf:verify:{gid}"))
        self.gid = int(gid)

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["gid"]))

    async def callback(self, interaction):
        cog = interaction.client.get_cog("WolfModules")
        if cog is None:
            return await interaction.response.send_message("ระบบยืนยันตัวตนยังไม่พร้อม", ephemeral=True)
        await cog.start_verification(interaction, self.gid)


class CodeModal(discord.ui.Modal, title="กรอกรหัสยืนยัน"):
    code = discord.ui.TextInput(label="รหัสในภาพ / คำตอบ", min_length=1, max_length=12)

    def __init__(self, cog, gid):
        super().__init__()
        self.cog, self.gid = cog, gid

    async def on_submit(self, interaction):
        await self.cog.submit_code(interaction, self.gid, str(self.code.value))


class EnterCodeView(discord.ui.View):
    def __init__(self, cog, gid):
        super().__init__(timeout=300)
        self.cog, self.gid = cog, gid

    @discord.ui.button(label="กรอกรหัส", style=discord.ButtonStyle.primary)
    async def enter(self, interaction, button):
        await interaction.response.send_modal(CodeModal(self.cog, self.gid))


class WolfModules(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.raid = RaidDetector()
        self.pending = {}          # (gid, uid) -> {"answer", "expires", "tries"}
        self._warned = set()
        self._prem_cache = {}      # guild id -> (expires, bool)
        # โหมดบอท 2 ตัว: bot.wolf_kind = "free" | "premium" (ไม่มี = โหมดบอทตัวเดียวแบบเดิม ใช้ WOLF_PREMIUM_BOT)
        self.kind = getattr(bot, "wolf_kind", None)
        self.is_premium_bot = (self.kind == "premium") if self.kind else PREMIUM_BOT
        self.reconcile.start()
        self.verif_sweep.start()
        if self.is_premium_bot:
            self.premium_sweep.start()

    async def cog_load(self):
        self.bot.add_dynamic_items(VerifyButton)

    def cog_unload(self):
        self.reconcile.cancel()
        self.verif_sweep.cancel()
        if self.is_premium_bot:
            self.premium_sweep.cancel()

    # ---------------------------------------------------------------- ตัวช่วยกลาง
    @property
    def core(self):
        return self.bot.get_cog("WolfIntegration")

    def cfg(self, guild_id):
        core = self.core
        return core.cfg(guild_id) if core else Cfg(get_pages(guild_id))

    def owns(self, guild_id):
        """โหมดบอท 2 ตัว: เซิร์ฟเวอร์นี้เป็นหน้าที่ของบอทตัวนี้ไหม (ถ้าอยู่ทั้ง 2 ตัวและมี Premium = บอท Premium)"""
        check = getattr(self.bot, "owns", None)
        return True if check is None else bool(check(int(guild_id)))

    def drop_cfg_cache(self, guild_id):
        core = self.core
        if core:
            core._cfg_cache.pop(guild_id, None)

    def premium(self, guild_id):
        """เซิร์ฟเวอร์นี้มี Premium ที่ใช้งานอยู่ไหม (อ่านจากฐานข้อมูลที่ Stripe webhook เขียน แคช 15 วินาที)
        Backups / Verification / Lockdown / Join Raid ต้องผ่านตรงนี้ก่อนทำงานทุกครั้ง
        บอทปกติ (wolf_kind="free") ไม่มีวันผ่าน: ฟีเจอร์ Premium ใช้ได้เฉพาะบอท Premium"""
        if self.kind == "free":
            return False
        key, now = int(guild_id), time.monotonic()
        hit = self._prem_cache.get(key)
        if hit and hit[0] > now:
            return hit[1]
        ok = guild_premium_active(str(key))
        if len(self._prem_cache) > 5000:
            self._prem_cache.clear()
        self._prem_cache[key] = (now + 15.0, ok)
        return ok

    async def need_premium(self, ctx, feature):
        if self.premium(ctx.guild.id):
            return True
        await ctx.send(f"ฟีเจอร์ {feature} {PREMIUM_NEEDED}")
        return False

    def warn_once(self, key, msg, *args):
        if key not in self._warned:
            self._warned.add(key)
            log.warning(msg, *args)

    def override_ids(self, gid, name):
        v = kv_get(gid, f"ov:{name}", [])
        return [int(x) for x in v] if isinstance(v, list) else []

    def find_channel(self, guild, ov_name, ref):
        for cid in self.override_ids(guild.id, ov_name):
            ch = guild.get_channel(cid)
            if ch is not None:
                return ch
        return pick(ref, guild.text_channels) if ref else None

    def find_roles(self, guild, ov_name, ref):
        roles = [r for r in (guild.get_role(i) for i in self.override_ids(guild.id, ov_name)) if r is not None]
        if not roles and ref:
            r = pick(ref, guild.roles)
            roles = [r] if r is not None else []
        return roles

    def safe_role(self, guild, role):
        """ไม่แจก/ไม่ถอนยศที่เป็น @everyone, ยศของบอท/อินทิเกรชัน, ยศสูงกว่าบอท หรือยศที่มีสิทธิ์เสี่ยง (กันตั้งยศ Admin เป็น Main Role โดยพลาด)"""
        if role is None or role.is_default() or role.managed or role >= guild.me.top_role:
            return False
        if any(getattr(role.permissions, p, False) for p in RISKY_PERMS):
            self.warn_once(("risky", role.id), "Wolf will not hand out role %s: it has moderation permissions", role.id)
            return False
        return True

    def is_staff(self, member):
        return member.id == member.guild.owner_id or member.guild_permissions.administrator

    # ---------------------------------------------------------------- Logging
    def log_channel(self, guild, cfg, card):
        ov = "logs" if card == "wolf-logs" else "modlogs"
        ch = self.find_channel(guild, ov, log_channel_ref(cfg, card))
        if ch is None:
            for name in LOG_FALLBACK_NAMES[card]:
                ch = pick(name, guild.text_channels)
                if ch is not None:
                    break
        if ch is not None and not ch.permissions_for(guild.me).send_messages:
            return None
        return ch

    async def send_log(self, guild, idx, text, cards=None):
        """idx = ชนิดเหตุการณ์ (LOG_*) ; cards=None -> ดูสวิตช์ในหน้า Logging ; cards=(...) -> ส่งเสมอ (เช่น แจ้งเตือนความปลอดภัย)"""
        cfg = self.cfg(guild.id)
        sent = set()
        for card in (cards or log_cards_for(cfg, idx)):
            ch = self.log_channel(guild, cfg, card)
            if ch is None or ch.id in sent:
                continue
            try:
                await ch.send(text, allowed_mentions=discord.AllowedMentions.none())
                sent.add(ch.id)
            except (discord.Forbidden, discord.HTTPException):
                pass
        return len(sent)

    @commands.Cog.listener()
    async def on_wolf_case(self, guild, text):          # ส่งจาก WolfIntegration.punish (เคสการลงโทษของบอท)
        await self.send_log(guild, LOG_MOD, text)

    @commands.Cog.listener()
    async def on_wolf_alert(self, guild, text):         # แจ้งเตือนความปลอดภัย: ส่งเสมอ
        await self.send_log(guild, LOG_MOD, text, cards=("wolf-logs",))

    @commands.Cog.listener()
    async def on_message_edit(self, before, after):
        if not after.guild or after.author.bot or before.content == after.content:
            return
        await self.send_log(after.guild, LOG_MESSAGE,
                            f"✏️ {after.author.mention} แก้ข้อความใน {after.channel.mention}\nก่อน: {trim(before.content)}\nหลัง: {trim(after.content)}")

    @commands.Cog.listener()
    async def on_message_delete(self, message):
        if not message.guild or message.author.bot:
            return
        await self.send_log(message.guild, LOG_MESSAGE,
                            f"🗑️ ข้อความของ {message.author.mention} ถูกลบใน {message.channel.mention}\n{trim(message.content) or '(ไม่มีข้อความ)'}")

    @commands.Cog.listener()
    async def on_member_remove(self, member):
        await self.send_log(member.guild, LOG_MEMBER, f"📤 {member} (`{member.id}`) ออกจากเซิร์ฟเวอร์")

    @commands.Cog.listener()
    async def on_member_ban(self, guild, user):
        await self.send_log(guild, LOG_MOD, f"🔨 {user} (`{user.id}`) ถูกแบน")

    @commands.Cog.listener()
    async def on_member_unban(self, guild, user):
        await self.send_log(guild, LOG_MOD, f"♻️ {user} (`{user.id}`) ถูกปลดแบน")

    @commands.Cog.listener()
    async def on_member_update(self, before, after):
        if before.timed_out_until != after.timed_out_until:
            msg = (f"⏳ {after.mention} ถูก Timeout ถึง {after.timed_out_until:%Y-%m-%d %H:%M} UTC" if after.timed_out_until
                   else f"✅ {after.mention} ถูกปลด Timeout")
            await self.send_log(after.guild, LOG_MOD, msg)
        added = [r.name for r in after.roles if r not in before.roles]
        removed = [r.name for r in before.roles if r not in after.roles]
        if added or removed:
            await self.send_log(after.guild, LOG_ROLE, f"🎭 ยศของ {after.mention}: +{', '.join(added) or '-'} / -{', '.join(removed) or '-'}")

    @commands.Cog.listener()
    async def on_guild_role_create(self, role):
        await self.send_log(role.guild, LOG_ROLE, f"🆕 สร้างยศ **{role.name}**")

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role):
        await self.send_log(role.guild, LOG_ROLE, f"❌ ลบยศ **{role.name}**")

    @commands.Cog.listener()
    async def on_guild_role_update(self, before, after):
        if before.name != after.name or before.permissions != after.permissions:
            await self.send_log(after.guild, LOG_ROLE, f"🛠️ แก้ยศ **{before.name}** → **{after.name}**"
                                + (" (สิทธิ์เปลี่ยน)" if before.permissions != after.permissions else ""))

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel):
        await self.send_log(channel.guild, LOG_CHANNEL, f"🆕 สร้างห้อง **{channel.name}**")
        role = await self.ensure_quarantine(channel.guild)        # ห้องใหม่ปิดไว้สำหรับยศกักกันทันที
        if role is not None:
            try:
                await self.seal_channel(role, channel)
            except (discord.Forbidden, discord.HTTPException):
                pass

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        await self.send_log(channel.guild, LOG_CHANNEL, f"❌ ลบห้อง **{channel.name}**")

    @commands.Cog.listener()
    async def on_guild_channel_update(self, before, after):
        if before.name != after.name:
            await self.send_log(after.guild, LOG_CHANNEL, f"🛠️ เปลี่ยนชื่อห้อง **{before.name}** → **{after.name}**")

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        if before.channel == after.channel:
            return
        what = (f"เข้า {after.channel.name}" if before.channel is None else
                f"ออกจาก {before.channel.name}" if after.channel is None else f"ย้าย {before.channel.name} → {after.channel.name}")
        await self.send_log(member.guild, LOG_VOICE, f"🔊 {member.mention} {what}")

    @commands.Cog.listener()
    async def on_invite_create(self, invite):
        guild = getattr(invite, "guild", None)
        if guild is None or not hasattr(guild, "text_channels"):
            return
        who = invite.inviter.mention if invite.inviter else "ไม่ทราบ"
        await self.send_log(guild, LOG_INVITE, f"🔗 {who} สร้างลิงก์เชิญ `{invite.code}`")

    # ---------------------------------------------------------------- สมาชิกเข้าใหม่: Lockdown (kick/ban) -> Raid -> Verification
    @commands.Cog.listener()
    async def on_member_join(self, member):
        guild, cfg = member.guild, self.cfg(member.guild.id)
        age = max(0.0, (discord.utils.utcnow() - member.created_at).total_seconds())
        await self.send_log(guild, LOG_MEMBER, f"📥 {member.mention} เข้าร่วม (บัญชีอายุ {int(age // 86400)} วัน)")

        prem = self.premium(guild.id)
        if prem and cfg.on("jraid", "join-raid:t0") and not member.bot and self.raid.record(guild.id, age):
            await self.handle_raid(guild, cfg)
            cfg = self.cfg(guild.id)

        ls = lock_settings(cfg)
        if prem and (ls.ban or ls.kick) and not member.bot:
            try:
                if ls.ban:
                    await guild.ban(member, reason="Wolf Lockdown: Ban New Members", delete_message_seconds=0)
                else:
                    await member.kick(reason="Wolf Lockdown: Kick New Members")
                self.bot.dispatch("wolf_case", guild, f"🔒 Lockdown {'แบน' if ls.ban else 'เตะ'} {member} (`{member.id}`) ที่เข้าใหม่")
                return
            except (discord.Forbidden, discord.HTTPException) as exc:
                log.warning("Lockdown could not remove %s in %s: %s", member.id, guild.id, exc)
        if prem:
            await self.verify_on_join(member, cfg, age)

    async def handle_raid(self, guild, cfg):
        lock_joins, lock_channels = cfg.on("jraid", "join-raid:t2"), lock_settings(cfg).auto_raid
        acted = []
        if lock_joins and set_switch(guild.id, "lockdown", SWITCH_KEY["kick"], 1):
            acted.append("เตะสมาชิกใหม่")
        if lock_channels and set_switch(guild.id, "lockdown", SWITCH_KEY["channels"], 1):
            acted.append("ล็อกห้อง")
        if acted:
            st = kv_get(guild.id, "lock:state", {}) or {}
            st["raid_until"] = time.time() + RAID_LOCK_SECONDS
            kv_set(guild.id, "lock:state", st)
        self.drop_cfg_cache(guild.id)
        self.bot.dispatch("wolf_alert", guild, "🚨 **ตรวจพบ Raid** — มีสมาชิกเข้าพร้อมกันผิดปกติ"
                          + (f" · บอทเปิด Lockdown ({', '.join(acted)}) {RAID_LOCK_SECONDS // 60} นาที" if acted
                             else " · (ยังไม่ได้เปิด Auto lockdown ในหน้า Join Raid / Lockdown Settings)"))

    # ---------------------------------------------------------------- Lockdown: ยศ (ลบยศที่สร้างใหม่ / ย้อนการแก้สิทธิ์) 
    @commands.Cog.listener()
    async def on_audit_log_entry_create(self, entry):
        await self.guard_privilege(entry)
        await self.lockdown_roles(entry)

    async def lockdown_roles(self, entry):
        guild = entry.guild
        if entry.action not in (discord.AuditLogAction.role_create, discord.AuditLogAction.role_update):
            return
        actor = entry.user
        if actor is None or actor.id in (guild.owner_id, self.bot.user.id):
            return
        if not self.premium(guild.id) or not lock_settings(self.cfg(guild.id)).roles:
            return
        role = guild.get_role(getattr(entry.target, "id", 0))
        if role is None:
            return
        try:
            if entry.action == discord.AuditLogAction.role_create:
                await role.delete(reason="Wolf Lockdown: Server Roles")
                self.bot.dispatch("wolf_case", guild, f"🔒 Lockdown ลบยศ **{role.name}** ที่ {actor} สร้าง")
            else:
                before = getattr(entry.before, "permissions", None)
                after = getattr(entry.after, "permissions", None)
                if before is not None and after is not None and before != after:
                    await role.edit(permissions=before, reason="Wolf Lockdown: Server Roles")
                    self.bot.dispatch("wolf_case", guild, f"🔒 Lockdown ย้อนสิทธิ์ยศ **{role.name}** ที่ {actor} แก้")
        except (discord.Forbidden, discord.HTTPException) as exc:
            log.warning("Lockdown role revert failed in %s: %s", guild.id, exc)

    # ---------------------------------------------------------------- ยศกักกัน (Quarantine): สร้างเอง ปิดทุกห้อง ใช้กับคนที่ยกระดับสิทธิ์แบบผิดปกติ
    def exempt(self, guild, uid):
        return uid in (guild.owner_id, self.bot.user.id) or uid in set(kv_get(guild.id, "trusted", []) or [])

    async def ensure_quarantine(self, guild):
        role = guild.get_role(kv_get(guild.id, "qrole", 0) or 0)
        if role is None:
            role = next((r for r in guild.roles if r.name == QUARANTINE_NAME and not r.is_default()), None)
        if role is None:
            if not guild.me.guild_permissions.manage_roles:
                self.warn_once(("qperm", guild.id), "Cannot create the Quarantine role in %s: missing Manage Roles", guild.id)
                return None
            try:
                role = await guild.create_role(name=QUARANTINE_NAME, permissions=discord.Permissions(0), reason="Wolf: quarantine role")
            except (discord.Forbidden, discord.HTTPException) as exc:
                self.warn_once(("qmake", guild.id), "Cannot create the Quarantine role in %s: %s", guild.id, exc)
                return None
        kv_set(guild.id, "qrole", role.id)
        return role

    async def seal_channel(self, role, ch):
        """ปิดการมองเห็น/พิมพ์/เข้าห้องเสียงของยศกักกัน (คืน True ถ้าแก้จริง)"""
        ow = ch.overwrites_for(role)
        if all(getattr(ow, k) is v for k, v in QDENY.items()):
            return False
        for k, v in QDENY.items():
            setattr(ow, k, v)
        await ch.set_permissions(role, overwrite=ow, reason="Wolf: quarantine role")
        return True

    async def seal_some(self, guild, role, limit=15):
        fixed = 0
        for ch in list(guild.channels):
            if fixed >= limit:
                break
            if ("seal", ch.id) in self._warned:
                continue
            try:
                if await self.seal_channel(role, ch):
                    fixed += 1
                    await asyncio.sleep(0.3)
            except (discord.Forbidden, discord.HTTPException) as exc:
                self.warn_once(("seal", ch.id), "Cannot seal channel %s for the quarantine role: %s", ch.id, exc)

    @commands.Cog.listener()
    async def on_guild_join(self, guild):
        role = await self.ensure_quarantine(guild)         # เชิญบอทเสร็จ สร้างยศกักกันทันที
        if role is not None:
            await self.seal_some(guild, role, limit=1000)

    async def security_alert(self, guild, text):
        sent = await self.send_log(guild, LOG_MOD, text, cards=("wolf-logs",))
        if not sent and guild.system_channel is not None:
            try:
                await guild.system_channel.send(text, allowed_mentions=discord.AllowedMentions.none())
            except (discord.Forbidden, discord.HTTPException):
                pass
        owner = guild.get_member(guild.owner_id)
        others = [m for m in guild.members if m.guild_permissions.administrator and not m.bot and m.id != guild.owner_id][:5]
        for target in ([owner] if owner else []) + others:
            try:
                await target.send(text)
            except (discord.Forbidden, discord.HTTPException):
                pass

    async def quarantine(self, guild, member, reason):
        """ถอดยศทั้งหมดที่ถอดได้ แล้วใส่ยศกักกัน (จดยศเดิมไว้ให้ !wolf release คืนได้) คืน True ถ้ากักกันสำเร็จ"""
        if self.exempt(guild, member.id):
            return False
        role = await self.ensure_quarantine(guild)
        if role is None:
            return False
        await self.seal_some(guild, role, limit=1000)
        old = [r for r in member.roles if not r.is_default() and not r.managed and r != role]
        kv_set(guild.id, f"qrt:{member.id}", {"roles": [r.id for r in old], "reason": reason, "at": int(time.time())})
        try:
            await member.edit(roles=[r for r in member.roles if r.managed] + [role], reason=f"Wolf quarantine: {reason}")
        except (discord.Forbidden, discord.HTTPException):
            for r in old:                                       # ยศที่สูงกว่าบอทเอาออกไม่ได้ -> ถอดเท่าที่ทำได้
                try:
                    if r < guild.me.top_role:
                        await member.remove_roles(r, reason=f"Wolf quarantine: {reason}")
                except (discord.Forbidden, discord.HTTPException):
                    pass
            try:
                await member.add_roles(role, reason=f"Wolf quarantine: {reason}")
            except (discord.Forbidden, discord.HTTPException):
                return False
        left = [r.name for r in member.roles if not r.is_default() and not r.managed and r != role]
        if left:
            await self.security_alert(guild, f"⚠️ กักกัน {member.mention} ได้ไม่สมบูรณ์: ยังเหลือยศ {', '.join(left)} "
                                      "(ยศสูงกว่ายศของบอท) — ย้ายยศบอทให้สูงขึ้น หรือถอดยศเอง")
        return True

    async def guard_privilege(self, entry):
        """แฮ็ก @everyone / แอบให้ยศที่มีสิทธิ์ Administrator -> ย้อนกลับ + กักกันคนที่ทำ (เจ้าของและคนที่ !wolf trust ไม่ถูกแตะ)"""
        guild, actor, act = entry.guild, entry.user, entry.action
        if actor is None or self.exempt(guild, actor.id):
            return
        A = discord.AuditLogAction
        culprits, why = [], None
        try:
            if act == A.role_update:
                role = guild.get_role(getattr(entry.target, "id", 0))
                before, after = getattr(entry.before, "permissions", None), getattr(entry.after, "permissions", None)
                if role is None or before is None or after is None:
                    return
                if role.is_default():
                    gained = [p for p in RISKY_PERMS if getattr(after, p, False) and not getattr(before, p, False)]
                    if not gained:
                        return
                    why = f"แก้สิทธิ์ @everyone ให้มี {', '.join(gained)}"
                elif getattr(after, "administrator", False) and not getattr(before, "administrator", False):
                    why = f"ให้สิทธิ์ Administrator แก่ยศ {role.name}"
                else:
                    return
                await role.edit(permissions=before, reason="Wolf: revert privilege escalation")
                culprits = [actor.id]
            elif act == A.role_create:
                role = guild.get_role(getattr(entry.target, "id", 0))
                if role is None or not role.permissions.administrator:
                    return
                why = f"สร้างยศ {role.name} ที่มีสิทธิ์ Administrator"
                await role.delete(reason="Wolf: privilege escalation")
                culprits = [actor.id]
            elif act == A.member_role_update:
                target = guild.get_member(getattr(entry.target, "id", 0))
                added = [guild.get_role(getattr(r, "id", 0)) for r in getattr(entry.after, "roles", None) or []]
                bad = [r for r in added if r is not None and r.permissions.administrator]
                if target is None or not bad:
                    return
                why = f"ให้ยศที่มีสิทธิ์ Administrator ({', '.join(r.name for r in bad)}) แก่ {target}"
                await target.remove_roles(*bad, reason="Wolf: privilege escalation")
                culprits = [actor.id, target.id]
            else:
                return
        except (discord.Forbidden, discord.HTTPException) as exc:
            log.warning("Could not revert privilege escalation in %s: %s", guild.id, exc)
        if not why:
            return
        done = []
        for uid in dict.fromkeys(culprits):
            m = guild.get_member(uid)
            if m is not None and await self.quarantine(guild, m, why):
                done.append(m.mention)
        await self.security_alert(guild, f"🚨 **ตรวจพบการยกระดับสิทธิ์ผิดปกติ — {guild.name}**\n{actor.mention} {why}\n"
                                  f"บอทย้อนการเปลี่ยนแปลงแล้ว และ{'กักกัน ' + ', '.join(done) + ' (ถอดยศทั้งหมด ใส่ยศ ' + QUARANTINE_NAME + ')' if done else 'ไม่ได้กักกันใคร (เจ้าของ/คนที่ไว้ใจ หรือบอทขาดสิทธิ์)'}\n"
                                  "ตรวจสอบแล้วใช้ `!wolf release @สมาชิก` เพื่อปล่อยและคืนยศเดิม")

    # ---------------------------------------------------------------- Verification
    def quarantine_role(self, guild, cfg):
        roles = self.find_roles(guild, "quarantine-role", cfg.text("misc", "statics:s2"))
        return roles[0] if roles else None

    def main_roles(self, guild, cfg):
        return self.find_roles(guild, "main-role", cfg.text("misc", "statics:s3"))

    def verify_channel(self, guild, v):
        return self.find_channel(guild, "verify-channel", v.channel)

    async def verify_on_join(self, member, cfg, age):
        v = verify_settings(cfg)
        guild = member.guild
        if not self.premium(guild.id) or not v.enabled or member.bot:
            return
        if v.suspicious_only and not is_suspicious(member.avatar is not None, age):
            return
        if v.mode_fallback:
            self.warn_once(("mode", guild.id), "Verification mode Website/Rucaptcha is not supported by the bot; using Wolf Captcha (Channel) in %s", guild.id)
        if v.mode == MODE_INSTANT:
            return await self.grant_verified(member, v, cfg)
        q = self.quarantine_role(guild, cfg)
        if v.quarantine:
            if q is not None and self.safe_role(guild, q):
                try:
                    await member.add_roles(q, reason="Wolf Verification: quarantine")
                except (discord.Forbidden, discord.HTTPException) as exc:
                    log.warning("Cannot quarantine %s: %s", member.id, exc)
            else:
                self.warn_once(("noq", guild.id), "Verification quarantine is on but no usable Quarantine Role in %s (use !wolf set quarantine-role @role)", guild.id)
        kv_set(guild.id, f"verif:{member.id}", {"deadline": time.time() + v.duration})
        ch = self.verify_channel(guild, v)
        prompt = (f"👋 ยินดีต้อนรับสู่ **{guild.name}** — กรุณายืนยันตัวตนภายใน {int(v.duration // 60) or 1} นาที "
                  "กดปุ่มด้านล่างเพื่อรับโจทย์")
        view = discord.ui.View(timeout=None)
        view.add_item(VerifyButton(guild.id))
        if v.mode == MODE_DM:
            try:
                await member.send(prompt, view=view)
                return
            except (discord.Forbidden, discord.HTTPException):
                pass                                     # ปิด DM อยู่ -> ใช้ห้องยืนยันแทน
        if ch is not None and v.notes:
            try:
                await ch.send(f"{member.mention} {prompt}", view=view, delete_after=min(v.duration, 600),
                              allowed_mentions=discord.AllowedMentions(users=[member]))
            except (discord.Forbidden, discord.HTTPException):
                pass

    async def grant_verified(self, member, v, cfg):
        guild = member.guild
        kv_del(guild.id, f"verif:{member.id}")
        mains = [r for r in self.main_roles(guild, cfg) if self.safe_role(guild, r)]
        q = self.quarantine_role(guild, cfg)
        try:
            if v.set_roles and mains:
                keep = [r for r in member.roles if r.managed]
                await member.edit(roles=keep + mains, reason="Wolf Verification: set roles")
            else:
                if q is not None and q in member.roles:
                    await member.remove_roles(q, reason="Wolf Verification: passed")
                add = [r for r in mains if r not in member.roles]
                if add:
                    await member.add_roles(*add, reason="Wolf Verification: passed")
        except (discord.Forbidden, discord.HTTPException) as exc:
            log.warning("Could not finish verification for %s in %s: %s", member.id, guild.id, exc)
            return False
        if not mains:
            self.warn_once(("nomain", guild.id), "Verification passed but no Main Role is set in %s (use !wolf set main-role @role)", guild.id)
        self.bot.dispatch("wolf_case", guild, f"✅ {member.mention} ยืนยันตัวตนสำเร็จ")
        return True

    async def start_verification(self, interaction, gid):
        guild = self.bot.get_guild(gid)
        member = guild.get_member(interaction.user.id) if guild else None
        say = lambda m, **kw: interaction.response.send_message(m, ephemeral=True, **kw)
        if member is None:
            return await say("ไม่พบคุณในเซิร์ฟเวอร์นี้")
        cfg = self.cfg(gid)
        v = verify_settings(cfg)
        if not self.premium(gid):
            if kv_get(gid, f"verif:{member.id}") is not None:     # ค้างรอยืนยันตอนที่ Premium หมด: ปล่อยเข้า ไม่ให้ติดกักกันตลอดไป
                await self.grant_verified(member, v, cfg)
                return await say("ระบบยืนยันตัวตนหยุดทำงานเพราะเซิร์ฟเวอร์นี้ไม่มี Premium — ปล่อยคุณเข้าแล้ว ✅")
            return await say("ระบบยืนยันตัวตนปิดอยู่")
        if not v.enabled:
            return await say("ระบบยืนยันตัวตนปิดอยู่")
        mains = self.main_roles(guild, cfg)
        if kv_get(gid, f"verif:{member.id}") is None and mains and all(r in member.roles for r in mains):
            return await say("คุณยืนยันตัวตนแล้ว ✅")
        code = make_code(v.length)
        img = render_captcha(code, v.width, v.height, v.font)
        if img:
            self.pending[(gid, member.id)] = {"answer": code, "expires": time.time() + 300, "tries": 0}
            await say("พิมพ์ตัวอักษร/ตัวเลขในภาพ (ไม่สนตัวพิมพ์เล็ก-ใหญ่) แล้วกดปุ่มด้านล่าง",
                      file=discord.File(io.BytesIO(img), filename="captcha.png"), view=EnterCodeView(self, gid))
        else:
            question, answer = make_math_challenge()
            self.pending[(gid, member.id)] = {"answer": answer, "expires": time.time() + 300, "tries": 0}
            await say(f"ตอบโจทย์นี้: **{question}**", view=EnterCodeView(self, gid))

    async def submit_code(self, interaction, gid, text):
        uid = interaction.user.id
        p = self.pending.get((gid, uid))
        say = lambda m: interaction.response.send_message(m, ephemeral=True)
        if not p or p["expires"] < time.time():
            self.pending.pop((gid, uid), None)
            return await say("โจทย์หมดอายุ กดปุ่มยืนยันตัวตนอีกครั้งเพื่อรับโจทย์ใหม่")
        p["tries"] += 1
        if check_answer(p["answer"], text):
            self.pending.pop((gid, uid), None)
            guild = self.bot.get_guild(gid)
            member = guild.get_member(uid) if guild else None
            if member is None:
                return await say("ไม่พบคุณในเซิร์ฟเวอร์นี้")
            cfg = self.cfg(gid)
            ok = await self.grant_verified(member, verify_settings(cfg), cfg)
            return await say("✅ ยืนยันตัวตนสำเร็จ" if ok else "ตอบถูก แต่บอทให้ยศไม่ได้ (สิทธิ์ไม่พอ) — แจ้งแอดมิน")
        if p["tries"] >= 3:
            self.pending.pop((gid, uid), None)
            return await say("ผิดครบ 3 ครั้ง กดปุ่มยืนยันตัวตนอีกครั้งเพื่อรับโจทย์ใหม่")
        await say(f"❌ ไม่ถูกต้อง ลองใหม่ (เหลือ {3 - p['tries']} ครั้ง)")

    @tasks.loop(seconds=15)
    async def verif_sweep(self):
        now = time.time()
        for key in [k for k in self.pending if self.pending[k]["expires"] < now]:
            self.pending.pop(key, None)
        for gid, key, val in kv_list("verif:"):
            if not isinstance(val, dict) or not self.owns(gid):
                continue
            lapsed = not self.premium(gid)
            if not lapsed and val.get("deadline", 0) > now:
                continue
            kv_del(gid, key)
            guild = self.bot.get_guild(int(gid))
            member = guild.get_member(int(key.split(":", 1)[1])) if guild else None
            if member is None:
                continue
            if lapsed:                                   # Premium หมด: ไม่เตะ/แบนคนที่ยังไม่ทันยืนยัน แค่ปล่อยเข้า
                cfg = self.cfg(guild.id)
                await self.grant_verified(member, verify_settings(cfg), cfg)
                continue
            v = verify_settings(self.cfg(guild.id))
            if v.fail_action == "keep":
                continue
            try:
                if v.fail_action == "ban":
                    await guild.ban(member, reason="Wolf Verification: ไม่ยืนยันตัวตนทันเวลา", delete_message_seconds=0)
                else:
                    await member.kick(reason="Wolf Verification: ไม่ยืนยันตัวตนทันเวลา")
                self.bot.dispatch("wolf_case", guild, f"⏰ {member} ไม่ยืนยันตัวตนทันเวลา → {v.fail_action}")
            except (discord.Forbidden, discord.HTTPException) as exc:
                log.warning("Verification fail action failed for %s: %s", member.id, exc)

    @verif_sweep.before_loop
    async def before_sweep(self):
        await self.bot.wait_until_ready()

    async def post_panel(self, guild, v, channel):
        view = discord.ui.View(timeout=None)
        view.add_item(VerifyButton(guild.id))
        msg = await channel.send("✅ **ยืนยันตัวตน** — กดปุ่มด้านล่างเพื่อรับโจทย์ captcha แล้วกรอกรหัสให้ถูกต้องเพื่อเข้าถึงเซิร์ฟเวอร์", view=view)
        kv_set(guild.id, "vpanel", {"channel": channel.id, "message": msg.id})
        return msg

    # ---------------------------------------------------------------- Lockdown: ล็อกห้องและหมดเวลาอัตโนมัติ
    async def reconcile_lockdown(self, guild, cfg):
        gid = guild.id
        state = kv_get(gid, "lock:state", {}) or {}
        ls = lock_settings(cfg)
        now = time.time()
        since = state.setdefault("since", {})
        changed = False
        for mode, key in SWITCH_KEY.items():
            on = getattr(ls, mode)
            if on and mode not in since:
                since[mode], changed = now, True
            elif not on and mode in since:
                del since[mode]; changed = True
            elif on:
                limit = ls.duration
                raid_until = state.get("raid_until")
                if raid_until and mode in ("kick", "channels") and not limit:
                    limit = max(0.0, raid_until - since[mode])
                if limit and now - since[mode] > limit:
                    set_switch(gid, "lockdown", key, 0)
                    del since[mode]; changed = True
                    setattr(ls, mode, False)
                    self.drop_cfg_cache(gid)
                    self.bot.dispatch("wolf_case", guild, f"🔓 Lockdown ({mode}) หมดเวลา ปิดให้อัตโนมัติ")
        if state.get("raid_until") and now > state["raid_until"]:
            state.pop("raid_until"); changed = True
        if ls.channels and "locked" not in state:
            state["locked"] = {}
            kv_set(gid, "lock:state", state)
            await self.lock_channels(guild, ls, state)
            changed = True
        elif not ls.channels and "locked" in state:
            await self.unlock_channels(guild, state)
            state.pop("locked", None); changed = True
        if changed:
            kv_set(gid, "lock:state", state)

    async def lock_channels(self, guild, ls, state):
        everyone = guild.default_role
        role = pick(ls.ignored_role, guild.roles) if ls.ignored_role else None
        done = state["locked"]
        failed = 0
        for ch, perm in lockable_channels([_Ch(c) for c in guild.channels], ls):
            c = ch.obj
            try:
                if ls.announce and perm == "send_messages":
                    try:
                        await c.send("🔒 ช่องนี้ถูกล็อกชั่วคราว (Lockdown)")
                    except (discord.Forbidden, discord.HTTPException):
                        pass
                ow = c.overwrites_for(everyone)
                rec = {"perm": perm, "default": tri(getattr(ow, perm)), "roles": {}}
                done[str(c.id)] = rec
                setattr(ow, perm, False)
                await c.set_permissions(everyone, overwrite=ow, reason="Wolf Lockdown")
                if role is not None and role != everyone:
                    ow_r = c.overwrites_for(role)
                    rec["roles"][str(role.id)] = tri(getattr(ow_r, perm))
                    setattr(ow_r, perm, True)
                    await c.set_permissions(role, overwrite=ow_r, reason="Wolf Lockdown (ignored role)")
            except (discord.Forbidden, discord.HTTPException) as exc:
                failed += 1
                log.warning("Lockdown could not lock %s: %s", c.id, exc)
            if len(done) % 10 == 0:
                kv_set(guild.id, "lock:state", state)     # เก็บความคืบหน้า ถ้าบอทดับกลางทางยังรู้ว่าต้องคืนห้องไหน
            await asyncio.sleep(0.3)
        if failed:
            self.bot.dispatch("wolf_alert", guild, f"⚠️ Lockdown ล็อกไม่ได้ {failed} ห้อง (บอทขาดสิทธิ์ Manage Channels/Roles)")

    async def unlock_channels(self, guild, state):
        everyone = guild.default_role
        for cid, rec in (state.get("locked") or {}).items():
            c = guild.get_channel(int(cid))
            if c is None:
                continue
            try:
                for target, value in [(everyone, rec["default"])] + [(guild.get_role(int(r)), v) for r, v in rec.get("roles", {}).items()]:
                    if target is None:
                        continue
                    ow = c.overwrites_for(target)
                    setattr(ow, rec["perm"], untri(value))
                    await c.set_permissions(target, overwrite=None if ow.is_empty() else ow, reason="Wolf Lockdown ended")
            except (discord.Forbidden, discord.HTTPException) as exc:
                log.warning("Lockdown could not unlock %s: %s", cid, exc)
            await asyncio.sleep(0.3)

    # ---------------------------------------------------------------- Backups
    async def create_backup(self, guild, cfg, label="manual"):
        bs = backup_settings(cfg)
        bans = []
        if bs.bans and guild.me.guild_permissions.ban_members:
            try:
                bans = [(e.user.id, e.reason) async for e in guild.bans(limit=None)]
            except (discord.Forbidden, discord.HTTPException):
                pass
        snap = make_snapshot(guild, bans)
        bid = save_backup(guild.id, snap, label)
        kv_set(guild.id, "backup:last", int(time.time()))
        return bid, snap

    async def restore_backup(self, guild, snap):
        banned = set()
        if snap.get("bans"):
            try:
                banned = {e.user.id async for e in guild.bans(limit=None)}
            except (discord.Forbidden, discord.HTTPException):
                pass
        plan = plan_restore(snap, {r.name.lower() for r in guild.roles}, {(c.name, c.type.name) for c in guild.channels}, banned)
        out = {"roles": 0, "channels": 0, "bans": 0, "failed": 0}
        by_name = {r.name.lower(): r for r in guild.roles}
        for r in plan["roles"]:
            try:
                by_name[r["name"].lower()] = await guild.create_role(
                    name=r["name"], permissions=discord.Permissions(r["permissions"]), colour=discord.Colour(r["color"]),
                    hoist=r["hoist"], mentionable=r["mentionable"], reason="Wolf backup restore")
                out["roles"] += 1
            except (discord.Forbidden, discord.HTTPException):
                out["failed"] += 1
            await asyncio.sleep(0.4)
        cats = {c.name: c for c in guild.categories}
        saved_cat = {c["id"]: c["name"] for c in snap.get("channels", []) if c["type"] == "category"}

        def overwrites(ch):
            res = {}
            for o in ch["overwrites"]:
                target = (guild.default_role if o["name"] == "@everyone" else by_name.get(o["name"].lower())) if o["type"] == "role" else guild.get_member(o["id"])
                if target is not None:
                    res[target] = discord.PermissionOverwrite.from_pair(discord.Permissions(o["allow"]), discord.Permissions(o["deny"]))
            return res

        for ch in plan["channels"]:
            kind, parent = ch["type"], cats.get(saved_cat.get(ch["parent_id"]))
            try:
                ow = overwrites(ch)
                if kind == "category":
                    cats[ch["name"]] = await guild.create_category(ch["name"], overwrites=ow, reason="Wolf backup restore")
                elif kind in ("text", "news"):
                    await guild.create_text_channel(ch["name"], category=parent, topic=ch["topic"], nsfw=ch["nsfw"],
                                                    slowmode_delay=ch["slowmode"], overwrites=ow, reason="Wolf backup restore")
                elif kind == "voice":
                    await guild.create_voice_channel(ch["name"], category=parent, user_limit=ch["user_limit"] or 0,
                                                     bitrate=min(ch["bitrate"] or 64000, guild.bitrate_limit), overwrites=ow, reason="Wolf backup restore")
                else:
                    out["failed"] += 1
                    continue
                out["channels"] += kind != "category"
            except (discord.Forbidden, discord.HTTPException):
                out["failed"] += 1
            await asyncio.sleep(0.4)
        for b in plan["bans"][:500]:
            try:
                await guild.ban(discord.Object(id=b["user_id"]), reason="Wolf backup restore", delete_message_seconds=0)
                out["bans"] += 1
            except (discord.Forbidden, discord.HTTPException):
                out["failed"] += 1
            await asyncio.sleep(0.4)
        return out

    # ---------------------------------------------------------------- งานเบื้องหลัง
    @tasks.loop(seconds=20)
    async def reconcile(self):
        for guild in list(self.bot.guilds):
            if not self.owns(guild.id):
                continue                                           # อีกตัวดูแลเซิร์ฟเวอร์นี้อยู่ (กันทำซ้ำ)
            try:
                await self.reconcile_guild(guild)
            except Exception:                                      # งานของเซิร์ฟเวอร์หนึ่งพังต้องไม่ล้มทั้งลูป
                log.exception("Wolf reconcile failed for guild %s", guild.id)

    @reconcile.before_loop
    async def before_reconcile(self):
        await self.bot.wait_until_ready()

    async def reconcile_guild(self, guild):
        cfg = self.cfg(guild.id)
        prem = self.premium(guild.id)
        state = kv_get(guild.id, "lock:state")
        if not prem:
            if isinstance(state, dict) and "locked" in state:   # Premium หมดตอนห้องยังล็อกอยู่: ปลดล็อกให้ ไม่ปล่อยให้ค้าง
                await self.unlock_channels(guild, state)
                state.pop("locked", None)
                kv_set(guild.id, "lock:state", state)
        elif state is not None or cfg.has("lockdown"):
            await self.reconcile_lockdown(guild, cfg)
        v = verify_settings(cfg)
        if prem and v.enabled and v.mode != MODE_INSTANT and v.mode != MODE_DM and kv_get(guild.id, "vpanel") is None:
            ch = self.verify_channel(guild, v)
            if ch is not None and ch.permissions_for(guild.me).send_messages:
                await self.post_panel(guild, v, ch)
        if guild.me.guild_permissions.manage_roles:
            qrole = await self.ensure_quarantine(guild)
            if qrole is not None:
                await self.seal_some(guild, qrole)
        bs = backup_settings(cfg)
        if prem and bs.daily and time.time() - (kv_get(guild.id, "backup:last", 0) or 0) > 86400:
            await self.create_backup(guild, cfg, label="auto")

    # ---------------------------------------------------------------- Premium หมดอายุ: แจ้งเจ้าของแล้วออกจากเซิร์ฟเวอร์ (เฉพาะบอท Premium)
    async def tell_owner(self, guild, text):
        core = self.core
        if core:
            await core.notify(guild, text)
        try:
            owner = guild.owner or await self.bot.fetch_user(guild.owner_id)
            await owner.send(text)
        except (discord.Forbidden, discord.HTTPException):
            pass

    @tasks.loop(minutes=5)
    async def premium_sweep(self):
        now, guilds, lapsed = time.time(), list(self.bot.guilds), []
        for g in guilds:
            if g.id in KEEP_GUILDS:
                continue
            info = guild_premium_info(g.id)
            if info["active"]:
                if kv_get(g.id, "prem:lapsed") is not None:
                    kv_del(g.id, "prem:lapsed")
                left = info["expires_at"] - now
                if 0 < left < WARN_BEFORE and kv_get(g.id, "prem:warned") != info["expires_at"]:
                    kv_set(g.id, "prem:warned", info["expires_at"])
                    await self.tell_owner(g, f"⏳ Premium ของ **{g.name}** จะหมดอายุ <t:{int(info['expires_at'])}:R> — ถ้าเป็นแบบตัดเงินรายเดือนไม่ต้องทำอะไร "
                                             "ถ้าไม่ต่อ บอทจะออกจากเซิร์ฟเวอร์อัตโนมัติ")
                continue
            lapsed.append(g)
        # กันพลาด: ถ้า "เกือบทุกเซิร์ฟเวอร์" หมด Premium พร้อมกัน ส่วนมากคือฐานข้อมูลผิดไฟล์/ว่าง ไม่ใช่ลูกค้าเลิกพร้อมกัน — ไม่ออกจากใครเลย
        if len(guilds) >= 4 and len(lapsed) > len(guilds) / 2:
            log.error("Premium sweep: %d/%d servers have no Premium — check WOLF_DB_PATH. Not leaving any server.", len(lapsed), len(guilds))
            return
        for g in lapsed:
            since = kv_get(g.id, "prem:lapsed")
            if since is None:
                kv_set(g.id, "prem:lapsed", now)
                await self.tell_owner(g, f"⚠️ **{g.name}** ไม่มี Premium ที่ใช้งานอยู่ บอทจะออกจากเซิร์ฟเวอร์ภายใน {int(LEAVE_AFTER // 60)} นาที "
                                         "ถ้าเพิ่งชำระเงิน รอสักครู่ ระบบจะเปิดให้อัตโนมัติ · ต่ออายุที่เว็บแล้วเชิญบอทใหม่ได้ การตั้งค่าที่บันทึกไว้ยังอยู่")
            elif now - since >= LEAVE_AFTER:
                await self.tell_owner(g, f"👋 Premium ของ **{g.name}** หมดอายุ บอทออกจากเซิร์ฟเวอร์แล้ว ต่ออายุที่เว็บแล้วเชิญบอทกลับมาได้ การตั้งค่าที่บันทึกไว้ยังอยู่")
                try:
                    await g.leave()
                    kv_del(g.id, "prem:lapsed")
                    log.info("Left guild %s (%s): no active Premium", g.id, g.name)
                except discord.HTTPException as exc:
                    log.warning("Could not leave guild %s: %s", g.id, exc)

    @premium_sweep.before_loop
    async def before_premium_sweep(self):
        await self.bot.wait_until_ready()

    # ---------------------------------------------------------------- คำสั่ง !wolf (แอดมิน/เจ้าของเซิร์ฟเวอร์เท่านั้น)
    async def cog_check(self, ctx):
        return bool(ctx.guild) and self.is_staff(ctx.author)

    @commands.group(name="wolf", invoke_without_command=True)
    async def wolf(self, ctx):
        await ctx.send(HELP)

    async def run_setup(self, guild):
        """สร้าง (หรือใช้ของเดิมถ้ามีชื่อตรงกัน) ห้องและยศพื้นฐาน แล้วจดค่าไว้ให้ Logging/Verification ใช้"""
        res = {"created": [], "reused": [], "failed": []}
        me = guild.me
        why = "Wolf setup"

        async def get_role(name):
            r = pick(name, guild.roles)
            if r is not None and not r.is_default():
                res["reused"].append(f"ยศ {name}")
                return r
            try:
                r = await guild.create_role(name=name, permissions=discord.Permissions(0), reason=why)
                res["created"].append(f"ยศ {name}")
                return r
            except (discord.Forbidden, discord.HTTPException):
                res["failed"].append(f"ยศ {name}")
                return None

        async def get_channel(name, overwrites):
            c = pick(name, guild.text_channels)
            if c is not None:
                res["reused"].append(f"ห้อง #{name}")
                return c
            try:
                c = await guild.create_text_channel(name, overwrites=overwrites, reason=why)
                res["created"].append(f"ห้อง #{name}")
                return c
            except (discord.Forbidden, discord.HTTPException):
                res["failed"].append(f"ห้อง #{name}")
                return None

        member_role = await get_role("Member")
        quarantine = await get_role("Unverified")
        punish = await self.ensure_quarantine(guild)            # ยศกักกันสำหรับคนทำผิด (สร้างอัตโนมัติอยู่แล้วตอนบอทเข้า)
        if punish is not None:
            await self.seal_some(guild, punish, limit=1000)
        botow = discord.PermissionOverwrite(view_channel=True, send_messages=True, embed_links=True, attach_files=True)
        hidden = {guild.default_role: discord.PermissionOverwrite(view_channel=False), me: botow}
        logs = await get_channel("wolf-logs", hidden)
        modlogs = await get_channel("modlogs", dict(hidden))
        vow = {guild.default_role: discord.PermissionOverwrite(send_messages=False), me: botow}
        if member_role is not None:
            vow[member_role] = discord.PermissionOverwrite(view_channel=False)     # ยืนยันแล้ว ไม่ต้องเห็นห้องนี้อีก
        verify = await get_channel("verify", vow)
        for name, obj in (("logs", logs), ("modlogs", modlogs), ("verify-channel", verify),
                          ("main-role", member_role), ("quarantine-role", quarantine)):
            if obj is not None:
                kv_set(guild.id, f"ov:{name}", [obj.id])
        return res

    @wolf.command(name="setup")
    async def setup_cmd(self, ctx):
        perms = ctx.guild.me.guild_permissions
        if not (perms.manage_channels and perms.manage_roles):
            return await ctx.send("บอทต้องมีสิทธิ์ Manage Channels และ Manage Roles ก่อน แล้วรัน `!wolf setup` อีกครั้ง")
        await ctx.send("กำลังตั้งค่า...")
        res = await self.run_setup(ctx.guild)
        lines = ["**ตั้งค่าเสร็จแล้ว**"]
        if res["created"]:
            lines.append("สร้างใหม่: " + ", ".join(res["created"]))
        if res["reused"]:
            lines.append("ใช้ของเดิม (ไม่แก้ไข): " + ", ".join(res["reused"]))
        if res["failed"]:
            lines.append("⚠️ สร้างไม่ได้: " + ", ".join(res["failed"]) + " (ตรวจสิทธิ์บอท)")
        lines += ["",
                  "บอทจะส่งบันทึกไปที่ #wolf-logs / #modlogs (ซ่อนจากสมาชิกทั่วไป) ยศ Member ไม่มีสิทธิ์พิเศษ",
                  f"ยศกักกัน **{QUARANTINE_NAME}** พร้อมแล้ว (ปิดทุกห้อง) — ใครแฮก @everyone หรือแอบให้ยศแอดมิน จะถูกถอดยศทั้งหมดแล้วใส่ยศนี้",
                  "**ขั้นต่อไป:** เปิดระบบที่ต้องการในหน้าเว็บ (Logging, Verification ฯลฯ) แล้วพิมพ์ `!wolf status` เพื่อตรวจ",
                  "ถ้าเปิด Verification: ตั้งให้ห้องต่างๆ มองเห็นได้เฉพาะยศ Member เองตามที่ต้องการ (บอทไม่แก้สิทธิ์ห้องเดิมของคุณ)"]
        await ctx.send("\n".join(lines))

    @wolf.command(name="quarantine")
    async def quarantine_cmd(self, ctx, member: discord.Member):
        ok = await self.quarantine(ctx.guild, member, f"สั่งโดย {ctx.author}")
        await ctx.send(f"🔒 กักกัน {member.mention} แล้ว (ถอดยศทั้งหมด) · ปล่อยด้วย `!wolf release @สมาชิก`" if ok else
                       "กักกันไม่ได้: เป็นเจ้าของ/บอท/คนที่ไว้ใจ หรือบอทขาดสิทธิ์ Manage Roles", allowed_mentions=discord.AllowedMentions.none())

    @wolf.command(name="release")
    async def release_cmd(self, ctx, member: discord.Member):
        guild = ctx.guild
        data = kv_get(guild.id, f"qrt:{member.id}")
        role = guild.get_role(kv_get(guild.id, "qrole", 0) or 0)
        if data is None and (role is None or role not in member.roles):
            return await ctx.send("สมาชิกคนนี้ไม่ได้ถูกกักกัน")
        back = [r for r in (guild.get_role(i) for i in (data or {}).get("roles", [])) if r is not None and not r.managed and r < guild.me.top_role]
        try:
            if role is not None and role in member.roles:
                await member.remove_roles(role, reason="Wolf: release")
            if back:
                await member.add_roles(*back, reason="Wolf: release (restore roles)")
        except (discord.Forbidden, discord.HTTPException):
            return await ctx.send("ปล่อยไม่สำเร็จ (บอทขาดสิทธิ์/ยศบอทต่ำกว่า)")
        kv_del(guild.id, f"qrt:{member.id}")
        await ctx.send(f"ปล่อย {member.mention} แล้ว คืนยศ {len(back)} ยศ", allowed_mentions=discord.AllowedMentions.none())

    @wolf.group(name="trust", invoke_without_command=True)
    async def trust(self, ctx):
        await ctx.send("`!wolf trust add|remove @สมาชิก` — แอดมินที่ไว้ใจ ให้สิทธิ์/ยศแอดมินได้โดยไม่ถูกกักกัน · `!wolf trust list`")

    @trust.command(name="add")
    async def trust_add(self, ctx, member: discord.Member):
        if ctx.author.id != ctx.guild.owner_id:
            return await ctx.send("เฉพาะเจ้าของเซิร์ฟเวอร์เท่านั้น")
        ids = kv_get(ctx.guild.id, "trusted", []) or []
        if member.id not in ids:
            ids.append(member.id)
        kv_set(ctx.guild.id, "trusted", ids)
        await ctx.send(f"ไว้ใจ {member.mention} แล้ว", allowed_mentions=discord.AllowedMentions.none())

    @trust.command(name="remove")
    async def trust_remove(self, ctx, member: discord.Member):
        if ctx.author.id != ctx.guild.owner_id:
            return await ctx.send("เฉพาะเจ้าของเซิร์ฟเวอร์เท่านั้น")
        kv_set(ctx.guild.id, "trusted", [i for i in (kv_get(ctx.guild.id, "trusted", []) or []) if i != member.id])
        await ctx.send("เลิกไว้ใจแล้ว")

    @trust.command(name="list")
    async def trust_list(self, ctx):
        ids = kv_get(ctx.guild.id, "trusted", []) or []
        await ctx.send(", ".join(f"<@{i}>" for i in ids) or "ยังไม่มี (เจ้าของเซิร์ฟเวอร์ไว้ใจเสมออยู่แล้ว)", allowed_mentions=discord.AllowedMentions.none())

    @wolf.group(name="gate", invoke_without_command=True)
    async def gate(self, ctx):
        await ctx.send("`!wolf gate on confirm` — ซ่อนห้องจาก @everyone และให้เห็นเฉพาะยศ Member (ให้ยศ Member กับสมาชิกเดิมทุกคนก่อน กันถูกล็อกออก) · "
                       "`!wolf gate off` — คืนสิทธิ์ห้องเดิม · ต้องรัน `!wolf setup` ก่อน")

    def gate_member_role(self, guild):
        roles = self.find_roles(guild, "main-role", "")
        return roles[0] if roles else None

    @gate.command(name="on")
    async def gate_on(self, ctx, confirm: str = ""):
        guild = ctx.guild
        member_role = self.gate_member_role(guild)
        if member_role is None or not self.safe_role(guild, member_role):
            return await ctx.send("ยังไม่มียศ Member — รัน `!wolf setup` ก่อน")
        if kv_get(guild.id, "gate") is not None:
            return await ctx.send("เปิด gate อยู่แล้ว (`!wolf gate off` เพื่อคืนค่า)")
        skip = {c.id for c in (self.verify_channel(guild, verify_settings(self.cfg(guild.id))), self.log_channel(guild, self.cfg(guild.id), "wolf-logs"),
                               self.log_channel(guild, self.cfg(guild.id), "mod-logs")) if c is not None}
        qrole = guild.get_role(kv_get(guild.id, "qrole", 0) or 0)
        todo = [c for c in guild.channels if c.id not in skip and c.overwrites_for(guild.default_role).view_channel is not False]
        needs = [m for m in guild.members if not m.bot and member_role not in m.roles and (qrole is None or qrole not in m.roles)
                 and not any(r.name == "Unverified" for r in m.roles)]
        if confirm.lower() != "confirm":
            return await ctx.send(f"จะทำ 2 อย่าง: (1) ให้ยศ **{member_role.name}** กับสมาชิกเดิม {len(needs)} คน (2) ซ่อน {len(todo)} ห้องจาก @everyone "
                                  f"และให้เฉพาะ {member_role.name} เห็น (ข้ามห้องยืนยัน/ห้อง log และห้องที่ซ่อนอยู่แล้ว) · คืนค่าเดิมได้ด้วย `!wolf gate off` "
                                  "· ใช้เวลาหลายนาทีในเซิร์ฟใหญ่ · ยืนยันด้วย `!wolf gate on confirm`")
        await ctx.send("กำลังตั้งค่า gate...")
        state = {"channels": {}, "granted": []}
        kv_set(guild.id, "gate", state)
        for m in needs:                                         # ให้ยศก่อน เพื่อไม่มีใครถูกล็อกออก
            try:
                await m.add_roles(member_role, reason="Wolf gate")
                state["granted"].append(m.id)
            except (discord.Forbidden, discord.HTTPException):
                pass
            await asyncio.sleep(0.3)
        failed = 0
        for c in todo:
            try:
                ev, mw = c.overwrites_for(guild.default_role), c.overwrites_for(member_role)
                state["channels"][str(c.id)] = {"everyone": tri(ev.view_channel), "member": tri(mw.view_channel)}
                ev.view_channel, mw.view_channel = False, True
                await c.set_permissions(guild.default_role, overwrite=ev, reason="Wolf gate")
                await c.set_permissions(member_role, overwrite=mw, reason="Wolf gate")
            except (discord.Forbidden, discord.HTTPException):
                failed += 1
            await asyncio.sleep(0.3)
        kv_set(guild.id, "gate", state)
        await ctx.send(f"เสร็จแล้ว: ให้ยศ {len(state['granted'])} คน, ซ่อน {len(todo) - failed} ห้อง" + (f", ทำไม่ได้ {failed} ห้อง (สิทธิ์บอท)" if failed else "")
                       + " · สมาชิกใหม่จะเห็นเฉพาะห้อง verify จนกว่าจะยืนยันแล้วได้ยศ Member")

    @gate.command(name="off")
    async def gate_off(self, ctx):
        guild, state = ctx.guild, kv_get(ctx.guild.id, "gate")
        if state is None:
            return await ctx.send("gate ไม่ได้เปิดอยู่")
        member_role = self.gate_member_role(guild)
        for cid, rec in state.get("channels", {}).items():
            c = guild.get_channel(int(cid))
            if c is None:
                continue
            try:
                for target, val in ((guild.default_role, rec["everyone"]), (member_role, rec["member"])):
                    if target is None:
                        continue
                    ow = c.overwrites_for(target)
                    ow.view_channel = untri(val)
                    await c.set_permissions(target, overwrite=None if ow.is_empty() else ow, reason="Wolf gate off")
            except (discord.Forbidden, discord.HTTPException):
                pass
            await asyncio.sleep(0.3)
        kv_del(guild.id, "gate")
        await ctx.send("คืนสิทธิ์ห้องเดิมแล้ว (ยศ Member ที่ให้ไปแล้วไม่ถูกถอน)")

    @wolf.command(name="status")
    async def status(self, ctx):
        guild, cfg = ctx.guild, self.cfg(ctx.guild.id)
        v, ls, bs = verify_settings(cfg), lock_settings(cfg), backup_settings(cfg)
        ok = lambda b: "✅" if b else "⚠️"
        lines = [f"**Wolf status — {guild.name}**"]
        wl, ml = self.log_channel(guild, cfg, "wolf-logs"), self.log_channel(guild, cfg, "mod-logs")
        info = guild_premium_info(guild.id)
        lines.append(f"💎 Premium: ใช้งานอยู่ ถึง {datetime.fromtimestamp(info['expires_at'], timezone.utc):%Y-%m-%d} UTC" if info["active"]
                     else "➖ Premium: ไม่มี — Backups / Verification / Lockdown / Join Raid ถูกปิดไว้")
        lines.append(f"{ok(wl)} Wolf logs → {wl.mention if wl else 'ไม่พบห้อง (ใช้ !wolf set logs #ห้อง)'} · Mod logs → {ml.mention if ml else 'ไม่พบห้อง (!wolf set modlogs #ห้อง)'}")
        if v.enabled:
            q, mains, ch = self.quarantine_role(guild, cfg), self.main_roles(guild, cfg), self.verify_channel(guild, v)
            lines.append(f"{ok(mains)} Verification เปิด (โหมด {v.mode}) · Main role: {', '.join(r.name for r in mains) or 'ยังไม่ตั้ง (!wolf set main-role @ยศ)'}"
                         f" · Quarantine: {q.name if q else 'ยังไม่ตั้ง'} · ห้อง: {ch.mention if ch else 'ยังไม่ตั้ง (!wolf set verify-channel #ห้อง)'}")
        else:
            lines.append("➖ Verification ปิดอยู่")
        active = [m for m in ("channels", "roles", "kick", "ban") if getattr(ls, m)]
        qrole = guild.get_role(kv_get(guild.id, "qrole", 0) or 0)
        lines.append(f"{ok(qrole)} ยศกักกัน: {qrole.name if qrole else 'ยังไม่ได้สร้าง (บอทต้องมีสิทธิ์ Manage Roles)'}")
        lines.append(f"{'🔒' if active else '➖'} Lockdown: {', '.join(active) or 'ไม่ได้เปิด'}")
        lines.append(f"{ok(bs.create or bs.daily or bs.load)} Backups: สร้างเอง={'เปิด' if bs.create else 'ปิด'} · รายวัน={'เปิด' if bs.daily else 'ปิด'} · โหลด={'เปิด' if bs.load else 'ปิด'} · มี {len(list_backups(guild.id))} ชุด")
        me = guild.me.guild_permissions
        missing = [n for n in ("manage_channels", "manage_roles", "kick_members", "ban_members", "moderate_members", "view_audit_log") if not getattr(me, n)]
        lines.append(f"{ok(not missing)} สิทธิ์บอท: {'ครบ' if not missing else 'ขาด ' + ', '.join(missing)}")
        await ctx.send("\n".join(lines), allowed_mentions=discord.AllowedMentions.none())

    @wolf.command(name="set")
    async def set_override(self, ctx, name: str, *targets: typing.Union[discord.TextChannel, discord.Role, str]):
        """ตั้งห้อง/ยศจริงของเซิร์ฟเวอร์ (หน้าเว็บเลือกได้เฉพาะรายการตัวอย่าง จึงมีคำสั่งนี้เป็นตัวเลือกที่ชัดเจนกว่า)"""
        name = name.lower()
        chans, roles = ("logs", "modlogs", "verify-channel"), ("quarantine-role", "main-role")
        if name not in chans + roles:
            return await ctx.send("ชื่อที่ตั้งได้: " + ", ".join(chans + roles))
        if targets and isinstance(targets[0], str) and targets[0].lower() == "reset":
            kv_del(ctx.guild.id, f"ov:{name}")
            return await ctx.send(f"ล้างค่า `{name}` แล้ว (กลับไปใช้ค่าจากหน้าเว็บ)")
        want = discord.TextChannel if name in chans else discord.Role
        picked = [t for t in targets if isinstance(t, want)]
        if not picked or (name in chans and len(picked) > 1):
            return await ctx.send("ระบุ " + ("ห้อง 1 ห้อง เช่น #logs" if name in chans else "ยศ เช่น @Member") + " หรือ `reset`")
        if name in roles and not all(self.safe_role(ctx.guild, r) for r in picked):
            return await ctx.send("ยศนี้ตั้งไม่ได้: เป็นยศของบอท/สูงกว่ายศบอท/มีสิทธิ์จัดการเซิร์ฟเวอร์ (กันแจกสิทธิ์แอดมินโดยไม่ตั้งใจ)")
        kv_set(ctx.guild.id, f"ov:{name}", [t.id for t in picked])
        await ctx.send(f"ตั้ง `{name}` = {', '.join(t.mention for t in picked)} แล้ว", allowed_mentions=discord.AllowedMentions.none())

    @wolf.group(name="whitelist", invoke_without_command=True)
    async def whitelist(self, ctx):
        await ctx.send("`!wolf whitelist add|remove <@สมาชิก|@ยศ|#ห้อง|หมวดหมู่>` · `!wolf whitelist list`")

    @staticmethod
    def wl_kind(t):
        return "members" if isinstance(t, discord.Member) else "roles" if isinstance(t, discord.Role) else "channels"

    @whitelist.command(name="add")
    async def wl_add(self, ctx, target: typing.Union[discord.Member, discord.Role, discord.TextChannel, discord.CategoryChannel]):
        data = kv_get(ctx.guild.id, "whitelist", {}) or {}
        ids = data.setdefault(self.wl_kind(target), [])
        if target.id not in ids:
            ids.append(target.id)
        kv_set(ctx.guild.id, "whitelist", data)
        await ctx.send(f"เพิ่ม {target.mention if hasattr(target, 'mention') else target.name} ใน Whitelist ของ AutoMod แล้ว", allowed_mentions=discord.AllowedMentions.none())

    @whitelist.command(name="remove")
    async def wl_remove(self, ctx, target: typing.Union[discord.Member, discord.Role, discord.TextChannel, discord.CategoryChannel]):
        data = kv_get(ctx.guild.id, "whitelist", {}) or {}
        ids = data.get(self.wl_kind(target), [])
        if target.id in ids:
            ids.remove(target.id)
        kv_set(ctx.guild.id, "whitelist", data)
        await ctx.send("นำออกจาก Whitelist แล้ว")

    @whitelist.command(name="list")
    async def wl_list(self, ctx):
        data, cfg = kv_get(ctx.guild.id, "whitelist", {}) or {}, self.cfg(ctx.guild.id)
        web = {k: cfg.chips("amwhite", "members:c0") if k == "members" else [cfg.text("amwhite", f"{k}:s0")] for k in ("members", "roles", "channels", "categories")}
        txt = "\n".join(f"**{k}** — คำสั่ง: {', '.join(map(str, data.get(k, []))) or '-'} · เว็บ: {', '.join(x for x in web[k] if x) or '-'}"
                        for k in ("members", "roles", "channels", "categories") if k in data or any(web[k]))
        await ctx.send(txt or "Whitelist ว่าง", allowed_mentions=discord.AllowedMentions.none())

    @wolf.group(name="verify", invoke_without_command=True)
    async def verify_group(self, ctx):
        await ctx.send("`!wolf verify panel` — โพสต์ปุ่มยืนยันตัวตนในห้องที่ตั้งไว้ (หรือห้องนี้)")

    @verify_group.command(name="panel")
    async def verify_panel(self, ctx):
        if not await self.need_premium(ctx, "Verification"):
            return
        cfg = self.cfg(ctx.guild.id)
        v = verify_settings(cfg)
        if not v.enabled:
            return await ctx.send("เปิด Verification ในหน้าเว็บก่อน (Verification Status)")
        await self.post_panel(ctx.guild, v, self.verify_channel(ctx.guild, v) or ctx.channel)
        await ctx.send("โพสต์ปุ่มยืนยันตัวตนแล้ว ✅")

    @wolf.command(name="lock")
    async def lock_cmd(self, ctx):
        if not await self.need_premium(ctx, "Lockdown"):
            return
        if not set_switch(ctx.guild.id, "lockdown", SWITCH_KEY["channels"], 1):
            return await ctx.send("เซิร์ฟเวอร์นี้ยังไม่เคยบันทึกหน้า Lockdown — เปิดหน้า Lockdown ในเว็บหนึ่งครั้งก่อน แล้วลองใหม่")
        self.drop_cfg_cache(ctx.guild.id)
        await ctx.send("🔒 เปิด Lockdown (ล็อกห้อง) — บอทจะล็อกภายใน ~20 วินาที (หน้าเว็บจะแสดงสวิตช์เปิดเมื่อรีเฟรช)")

    @wolf.command(name="unlock")
    async def unlock_cmd(self, ctx):
        for key in SWITCH_KEY.values():
            set_switch(ctx.guild.id, "lockdown", key, 0)
        self.drop_cfg_cache(ctx.guild.id)
        await ctx.send("🔓 ปิด Lockdown ทุกโหมดแล้ว — บอทจะปลดล็อกภายใน ~20 วินาที")

    @wolf.group(name="backup", invoke_without_command=True)
    async def backup(self, ctx):
        await ctx.send("`!wolf backup create` · `list` · `load <id> confirm` (เจ้าของเซิร์ฟเวอร์เท่านั้น) · `delete <id>`")

    @backup.command(name="create")
    async def backup_create(self, ctx):
        if not await self.need_premium(ctx, "Backups"):
            return
        cfg = self.cfg(ctx.guild.id)
        if not backup_settings(cfg).create:
            return await ctx.send("ยังไม่ได้เปิด 'Create a backup of this server.' ในหน้า Backups (ฟีเจอร์ Premium)")
        bid, snap = await self.create_backup(ctx.guild, cfg)
        await ctx.send(f"✅ สำรองข้อมูลแล้ว id `{bid}`: ยศ {len(snap['roles'])}, ห้อง {len(snap['channels'])}, แบน {len(snap['bans'])}")

    @backup.command(name="list")
    async def backup_list(self, ctx):
        rows = list_backups(ctx.guild.id)
        await ctx.send("\n".join(f"`{r['id']}` · {datetime.fromtimestamp(r['created_at'], timezone.utc):%Y-%m-%d %H:%M} UTC · {r['label']} · {r['size'] // 1024} KB"
                                 for r in rows) or "ยังไม่มีข้อมูลสำรอง")

    @backup.command(name="delete")
    async def backup_delete(self, ctx, backup_id: int):
        await ctx.send("ลบแล้ว" if delete_backup(ctx.guild.id, backup_id) else "ไม่พบ id นี้")

    @backup.command(name="load")
    async def backup_load(self, ctx, backup_id: int, confirm: str = ""):
        if ctx.author.id != ctx.guild.owner_id:
            return await ctx.send("เฉพาะเจ้าของเซิร์ฟเวอร์เท่านั้นที่โหลดข้อมูลสำรองได้")
        if not await self.need_premium(ctx, "Backups"):
            return
        if not backup_settings(self.cfg(ctx.guild.id)).load:
            return await ctx.send("ยังไม่ได้เปิด 'Load a saved backup.' ในหน้า Backups (ฟีเจอร์ Premium)")
        snap = get_backup(ctx.guild.id, backup_id)
        if snap is None:
            return await ctx.send("ไม่พบ id นี้ (`!wolf backup list`)")
        if confirm.lower() != "confirm":
            return await ctx.send("การโหลดจะ **สร้างเฉพาะยศ/ห้อง/แบนที่ขาดหายไป** (ไม่ลบหรือแก้ของเดิม และไม่คืนข้อความ) "
                                  f"พิมพ์ `!wolf backup load {backup_id} confirm` เพื่อยืนยัน")
        await ctx.send("กำลังโหลด... (อาจใช้เวลาหลายนาทีเพราะข้อจำกัดของ Discord)")
        res = await self.restore_backup(ctx.guild, snap)
        await ctx.send(f"เสร็จแล้ว: สร้างยศ {res['roles']}, ห้อง {res['channels']}, แบน {res['bans']} · ล้มเหลว {res['failed']}")


async def setup(bot):
    await bot.add_cog(WolfModules(bot))
