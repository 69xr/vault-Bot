import os
import sqlite3
import asyncio
from datetime import datetime, timezone

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks
from dotenv import load_dotenv; load_dotenv()


# ---------- Config ----------
DISCORD_TOKEN = os.environ["DISCORD_TOKEN"]
OWNER_ID = int(os.environ["OWNER_ID"])

DB_PATH = "vault.db"
REVEAL_TTL = 30
HEALTH_INTERVAL_MIN = 60

# ---------- DB ----------
def init_db():
    if not os.path.exists(DB_PATH):
        open(DB_PATH, "w").close()
        try:
            os.chmod(DB_PATH, 0o600)  # owner read/write only
        except Exception:
            pass
    con = sqlite3.connect(DB_PATH)
    con.execute("""
        CREATE TABLE IF NOT EXISTS bots (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            name          TEXT UNIQUE NOT NULL,
            token         TEXT,
            client_id     TEXT,
            client_secret TEXT,
            permissions   TEXT DEFAULT '8',
            notes         TEXT,
            invite_notes  TEXT,
            created_at    TEXT NOT NULL,
            updated_at    TEXT NOT NULL
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS status_history (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            bot_name   TEXT NOT NULL,
            alive      INTEGER NOT NULL,
            http_code  INTEGER,
            checked_at TEXT NOT NULL
        )
    """)
    cols = [r[1] for r in con.execute("PRAGMA table_info(bots)").fetchall()]
    if "invite_notes" not in cols:
        con.execute("ALTER TABLE bots ADD COLUMN invite_notes TEXT")
    con.commit()
    con.close()

def db():
    return sqlite3.connect(DB_PATH)

def upsert_bot(name, token=None, client_id=None, client_secret=None,
               permissions=None, notes=None, invite_notes=None):
    now = datetime.now(timezone.utc).isoformat()
    con = db()
    try:
        existing = con.execute(
            "SELECT token, client_id, client_secret, permissions, notes, invite_notes "
            "FROM bots WHERE name = ?", (name,)
        ).fetchone()
        if existing:
            tok = token if token else existing[0]
            cid = client_id if client_id is not None else existing[1]
            sec = client_secret if client_secret else existing[2]
            perms = permissions if permissions is not None else existing[3]
            nts = notes if notes is not None else existing[4]
            inv = invite_notes if invite_notes is not None else existing[5]
        else:
            tok = token or None
            cid = client_id
            sec = client_secret or None
            perms = permissions or "8"
            nts = notes
            inv = invite_notes
        con.execute("""
            INSERT INTO bots (name, token, client_id, client_secret,
                              permissions, notes, invite_notes, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(name) DO UPDATE SET
                token = excluded.token,
                client_id = excluded.client_id,
                client_secret = excluded.client_secret,
                permissions = excluded.permissions,
                notes = excluded.notes,
                invite_notes = excluded.invite_notes,
                updated_at = excluded.updated_at
        """, (name, tok, cid, sec, perms, nts, inv, now, now))
        con.commit()
    finally:
        con.close()

def get_bot(name):
    con = db()
    try:
        row = con.execute(
            "SELECT name, token, client_id, client_secret, permissions, "
            "notes, invite_notes, updated_at FROM bots WHERE name = ?", (name,)
        ).fetchone()
    finally:
        con.close()
    if not row:
        return None
    return {
        "name": row[0], "token": row[1] or "", "client_id": row[2] or "",
        "client_secret": row[3] or "", "permissions": row[4] or "8",
        "notes": row[5] or "", "invite_notes": row[6] or "",
        "updated_at": row[7],
    }

def list_bots():
    con = db()
    try:
        return con.execute(
            "SELECT name, client_id, notes, updated_at FROM bots ORDER BY name"
        ).fetchall()
    finally:
        con.close()

def search_bots(q):
    like = f"%{q}%"
    con = db()
    try:
        return con.execute(
            "SELECT name, client_id, notes, updated_at FROM bots "
            "WHERE name LIKE ? OR notes LIKE ? OR invite_notes LIKE ? "
            "OR client_id LIKE ? ORDER BY name", (like, like, like, like)
        ).fetchall()
    finally:
        con.close()

def delete_bot(name):
    con = db()
    try:
        cur = con.execute("DELETE FROM bots WHERE name = ?", (name,))
        con.commit()
        return cur.rowcount
    finally:
        con.close()

def record_status(bot_name, alive, http_code):
    now = datetime.now(timezone.utc).isoformat()
    con = db()
    try:
        con.execute(
            "INSERT INTO status_history (bot_name, alive, http_code, checked_at) "
            "VALUES (?, ?, ?, ?)", (bot_name, int(alive), http_code, now)
        )
        con.commit()
    finally:
        con.close()

def get_history(bot_name, limit=10):
    con = db()
    try:
        return con.execute(
            "SELECT alive, http_code, checked_at FROM status_history "
            "WHERE bot_name = ? ORDER BY id DESC LIMIT ?", (bot_name, limit)
        ).fetchall()
    finally:
        con.close()

def get_last_status(bot_name):
    h = get_history(bot_name, 1)
    return h[0] if h else None

# ---------- Discord API ----------
async def bot_api(token, method, path, **kwargs):
    async with aiohttp.ClientSession() as s:
        headers = {"Authorization": f"Bot {token}"}
        async with s.request(method, f"https://discord.com/api/v10{path}",
                             headers=headers, **kwargs) as r:
            try:
                data = await r.json()
            except Exception:
                data = None
            return r.status, data

def make_invite(client_id, permissions="8"):
    return (
        f"https://discord.com/api/oauth2/authorize"
        f"?client_id={client_id}&permissions={permissions}"
        f"&scope=bot%20applications.commands"
    )

# ---------- Permissions ----------
PERM_FLAGS = [
    ("Administrator", 1 << 3),
    ("Manage Server", 1 << 5),
    ("Manage Roles", 1 << 28),
    ("Manage Channels", 1 << 4),
    ("Kick Members", 1 << 1),
    ("Ban Members", 1 << 2),
    ("Manage Messages", 1 << 13),
    ("Send Messages", 1 << 11),
    ("Read History", 1 << 16),
    ("Attach Files", 1 << 15),
    ("Embed Links", 1 << 14),
    ("Add Reactions", 1 << 6),
    ("Use Slash Commands", 1 << 31),
    ("Connect (VC)", 1 << 20),
    ("Speak (VC)", 1 << 21),
    ("Mention Everyone", 1 << 17),
]

def decode_perms(value: int):
    return {name for name, bit in PERM_FLAGS if value & bit}

def encode_perms(names):
    val = 0
    for name, bit in PERM_FLAGS:
        if name in names:
            val |= bit
    return val

# ---------- Modals ----------
class AddBotModal(discord.ui.Modal, title="Add Bot"):
    name = discord.ui.TextInput(label="Bot name", placeholder="MemeBot", max_length=80)
    token = discord.ui.TextInput(
        label="Token (paste once — auto-fills client ID)",
        required=False, max_length=200, style=discord.TextStyle.short
    )
    client_secret = discord.ui.TextInput(
        label="Client Secret (optional)", required=False, max_length=200
    )
    notes = discord.ui.TextInput(label="Notes (optional)", required=False, max_length=200)
    invite_notes = discord.ui.TextInput(
        label="Invite note (optional)", required=False, max_length=200,
        placeholder="e.g. 'for my main server'"
    )

    async def on_submit(self, interaction):
        if interaction.user.id != OWNER_ID:
            return
        await interaction.response.defer(ephemeral=True)
        name = self.name.value.strip()
        token = self.token.value.strip()
        client_id = None
        warn = ""
        if token:
            status, data = await bot_api(token, "GET", "/users/@me")
            if status == 200 and data:
                client_id = data.get("id")
            else:
                warn = f"\n⚠️ Token check failed (HTTP {status}) — saved anyway."
        upsert_bot(
            name, token=token or None, client_id=client_id,
            client_secret=self.client_secret.value.strip() or None,
            notes=self.notes.value.strip() or None,
            invite_notes=self.invite_notes.value.strip() or None,
        )
        await interaction.followup.send(
            f"✅ Saved **`{name}`**" + (f" (client ID `{client_id}`)" if client_id else "") + warn,
            ephemeral=True
        )

class DeleteBotModal(discord.ui.Modal, title="Delete Bot"):
    name = discord.ui.TextInput(label="Bot name", max_length=80)
    async def on_submit(self, interaction):
        if interaction.user.id != OWNER_ID:
            return
        n = delete_bot(self.name.value.strip())
        await interaction.response.send_message(
            f"🗑️ Deleted `{self.name.value.strip()}`" if n else "❌ Not found.",
            ephemeral=True
        )

class SearchModal(discord.ui.Modal, title="Search Bots"):
    q = discord.ui.TextInput(label="Search (name / notes / client id)", max_length=100)
    async def on_submit(self, interaction):
        if interaction.user.id != OWNER_ID:
            return
        rows = search_bots(self.q.value.strip())
        if not rows:
            return await interaction.response.send_message("🔍 No matches.", ephemeral=True)
        await interaction.response.send_message(
            MainPanel._text(rows, 0), view=MainPanel(rows, 0), ephemeral=True
        )

# ---------- Permissions builder ----------
class PermissionsView(discord.ui.View):
    def __init__(self, bot_name, current_perms: int):
        super().__init__(timeout=600)
        self.bot_name = bot_name
        self.selected = decode_perms(current_perms)
        self._build()

    def _build(self):
        self.clear_items()
        for name, bit in PERM_FLAGS:
            on = name in self.selected
            btn = discord.ui.Button(
                label=("✅ " if on else "⬜ ") + name,
                style=discord.ButtonStyle.success if on else discord.ButtonStyle.secondary,
            )
            btn.callback = self._make_cb(name)
            self.add_item(btn)
        save = discord.ui.Button(label="💾 Save", style=discord.ButtonStyle.primary, row=4)
        save.callback = self._save
        self.add_item(save)

    def _make_cb(self, name):
        async def cb(interaction: discord.Interaction):
            if interaction.user.id != OWNER_ID:
                return
            if name in self.selected:
                self.selected.remove(name)
            else:
                self.selected.add(name)
            self._build()
            await interaction.response.edit_message(
                content=f"**Permissions for `{self.bot_name}`** — value: `{encode_perms(self.selected)}`",
                view=self
            )
        return cb

    async def _save(self, interaction: discord.Interaction):
        if interaction.user.id != OWNER_ID:
            return
        val = encode_perms(self.selected)
        upsert_bot(self.bot_name, permissions=str(val))
        await interaction.response.send_message(
            f"💾 Saved permissions `{val}` for **`{self.bot_name}`**.", ephemeral=True
        )

# ---------- Bot detail view ----------
class BotDetailView(discord.ui.View):
    def __init__(self, bot_name):
        super().__init__(timeout=600)
        self.bot_name = bot_name

    async def _reveal(self, interaction, field, label):
        if interaction.user.id != OWNER_ID:
            return
        b = get_bot(self.bot_name)
        val = b[field] if b else ""
        if not val:
            return await interaction.response.send_message(f"❌ No {label} stored.", ephemeral=True)
        await interaction.response.send_message(
            f"{label} **`{b['name']}`**\n```\n{val}\n```\n*deletes in {REVEAL_TTL}s*",
            ephemeral=True
        )
        msg = await interaction.original_response()
        await asyncio.sleep(REVEAL_TTL)
        try: await msg.delete()
        except Exception: pass

    @discord.ui.button(label="🔑 Token", style=discord.ButtonStyle.primary, row=0)
    async def tok(self, i, _): await self._reveal(i, "token", "🔑")

    @discord.ui.button(label="🕵️ Secret", style=discord.ButtonStyle.primary, row=0)
    async def sec(self, i, _): await self._reveal(i, "client_secret", "🕵️")

    @discord.ui.button(label="🔗 Invite", style=discord.ButtonStyle.success, row=0)
    async def inv(self, i, _):
        if i.user.id != OWNER_ID: return
        b = get_bot(self.bot_name)
        if not b or not b["client_id"]:
            return await i.response.send_message("❌ No client ID.", ephemeral=True)
        url = make_invite(b["client_id"], b["permissions"])
        extra = f"\n*Note: {b['invite_notes']}*" if b["invite_notes"] else ""
        await i.response.send_message(f"🔗 **Invite `{b['name']}`:**\n{url}{extra}", ephemeral=True)

    @discord.ui.button(label="🩺 Ping", style=discord.ButtonStyle.secondary, row=1)
    async def ping(self, i, _):
        if i.user.id != OWNER_ID: return
        b = get_bot(self.bot_name)
        if not b or not b["token"]:
            return await i.response.send_message("❌ No token.", ephemeral=True)
        await i.response.defer(ephemeral=True)
        status, data = await bot_api(b["token"], "GET", "/users/@me")
        record_status(b["name"], status == 200, status)
        if status == 200:
            await i.followup.send(
                f"✅ Alive — `{data['username']}` (id `{data['id']}`)", ephemeral=True
            )
        else:
            await i.followup.send(f"❌ Dead (HTTP {status})", ephemeral=True)

    @discord.ui.button(label="📈 History", style=discord.ButtonStyle.secondary, row=1)
    async def hist(self, i, _):
        if i.user.id != OWNER_ID: return
        h = get_history(self.bot_name, 10)
        if not h:
            return await i.response.send_message("📭 No history yet — run Ping first.", ephemeral=True)
        lines = [f"📈 **`{self.bot_name}`** last {len(h)} checks:"]
        for alive, code, at in h:
            emoji = "✅" if alive else "❌"
            lines.append(f"{emoji} `{at[:19]}` — HTTP {code}")
        await i.response.send_message("\n".join(lines), ephemeral=True)

    @discord.ui.button(label="🏠 Servers", style=discord.ButtonStyle.secondary, row=2)
    async def srv(self, i, _):
        if i.user.id != OWNER_ID: return
        b = get_bot(self.bot_name)
        if not b or not b["token"]:
            return await i.response.send_message("❌ No token.", ephemeral=True)
        await i.response.defer(ephemeral=True)
        status, data = await bot_api(b["token"], "GET", "/users/@me/guilds")
        if status != 200:
            return await i.followup.send(f"❌ HTTP {status}", ephemeral=True)
        if not data:
            return await i.followup.send("🤷 Not in any servers.", ephemeral=True)
        lines = [f"🏠 **`{b['name']}`** — {len(data)} server(s):"]
        for g in data[:20]:
            lines.append(f"• `{g['id']}` — {g['name']}")
        if len(data) > 20:
            lines.append(f"…+{len(data)-20} more")
        await i.followup.send("\n".join(lines)[:2000], ephemeral=True)

    @discord.ui.button(label="👢 Leave Server", style=discord.ButtonStyle.danger, row=2)
    async def leave(self, i, _):
        if i.user.id != OWNER_ID: return
        b = get_bot(self.bot_name)
        if not b or not b["token"]:
            return await i.response.send_message("❌ No token.", ephemeral=True)
        await i.response.defer(ephemeral=True)
        status, data = await bot_api(b["token"], "GET", "/users/@me/guilds")
        if status != 200 or not data:
            return await i.followup.send("❌ Couldn't fetch servers.", ephemeral=True)
        options = [discord.SelectOption(label=g["name"][:100], value=g["id"]) for g in data[:25]]
        sel = discord.ui.Select(placeholder="Pick server to leave…", options=options)
        v = discord.ui.View(timeout=120)
        async def cb(inter):
            if inter.user.id != OWNER_ID: return
            s, _ = await bot_api(b["token"], "DELETE", f"/users/@me/guilds/{sel.values[0]}")
            await inter.response.send_message(
                f"👢 Left `{sel.values[0]}`." if s in (200, 204) else f"❌ HTTP {s}",
                ephemeral=True
            )
        sel.callback = cb
        v.add_item(sel)
        await i.followup.send("Pick a server:", view=v, ephemeral=True)

    @discord.ui.button(label="⚙️ Permissions", style=discord.ButtonStyle.secondary, row=3)
    async def perms(self, i, _):
        if i.user.id != OWNER_ID: return
        b = get_bot(self.bot_name)
        try:
            cur = int(b["permissions"])
        except Exception:
            cur = 0
        await i.response.send_message(
            f"**Permissions for `{self.bot_name}`** — value: `{cur}`",
            view=PermissionsView(self.bot_name, cur), ephemeral=True
        )

# ---------- Main panel ----------
class BotSelect(discord.ui.Select):
    def __init__(self, rows):
        opts = []
        for name, cid, notes, _ in rows[:25]:
            desc = f"id: {cid}" if cid else "no client id"
            if notes: desc += f" — {notes}"
            opts.append(discord.SelectOption(label=name[:100], description=desc[:100]))
        super().__init__(placeholder="Pick a bot to manage…", options=opts)

    async def callback(self, i):
        if i.user.id != OWNER_ID: return
        b = get_bot(self.values[0])
        if not b:
            return await i.response.send_message("❌ Gone.", ephemeral=True)
        last = get_last_status(b["name"])
        embed = discord.Embed(title=f"🤖 {b['name']}", color=0x5865F2)
        embed.add_field(name="Client ID", value=f"`{b['client_id'] or '—'}`", inline=False)
        embed.add_field(name="Permissions", value=f"`{b['permissions']}`", inline=True)
        embed.add_field(name="Token", value="✅" if b["token"] else "❌", inline=True)
        embed.add_field(name="Secret", value="✅" if b["client_secret"] else "❌", inline=True)
        if last:
            emoji = "✅" if last[0] else "❌"
            embed.add_field(name="Last check", value=f"{emoji} `{last[2][:19]}`", inline=False)
        if b["invite_notes"]:
            embed.add_field(name="Invite note", value=b["invite_notes"], inline=False)
        embed.add_field(name="Updated", value=b["updated_at"][:19], inline=False)
        await i.response.send_message(embed=embed, view=BotDetailView(b["name"]), ephemeral=True)

class MainPanel(discord.ui.View):
    def __init__(self, rows, page=0):
        super().__init__(timeout=600)
        self.rows = rows
        self.page = page
        chunk = rows[page*25:(page+1)*25]
        if chunk:
            self.add_item(BotSelect(chunk))
        if len(rows) > 25:
            self._add_nav()

    def _add_nav(self):
        total = (len(self.rows) - 1) // 25 + 1
        prev = discord.ui.Button(label="◀️", style=discord.ButtonStyle.secondary, disabled=self.page == 0)
        nxt = discord.ui.Button(label="▶️", style=discord.ButtonStyle.secondary, disabled=self.page >= total-1)
        async def go(inter, p):
            if inter.user.id != OWNER_ID: return
            await inter.response.edit_message(
                content=self._text(self.rows, p), view=MainPanel(self.rows, p)
            )
        prev.callback = lambda i: go(i, self.page-1)
        nxt.callback = lambda i: go(i, self.page+1)
        self.add_item(prev); self.add_item(nxt)

    @discord.ui.button(label="➕ Add", style=discord.ButtonStyle.success, row=1)
    async def add_btn(self, i, _):
        if i.user.id != OWNER_ID: return
        await i.response.send_modal(AddBotModal())

    @discord.ui.button(label="🔍 Search", style=discord.ButtonStyle.secondary, row=1)
    async def search_btn(self, i, _):
        if i.user.id != OWNER_ID: return
        await i.response.send_modal(SearchModal())

    @discord.ui.button(label="🗑️ Delete", style=discord.ButtonStyle.danger, row=1)
    async def del_btn(self, i, _):
        if i.user.id != OWNER_ID: return
        await i.response.send_modal(DeleteBotModal())

    @discord.ui.button(label="🔄 Refresh", style=discord.ButtonStyle.secondary, row=1)
    async def ref_btn(self, i, _):
        if i.user.id != OWNER_ID: return
        rows = list_bots()
        await i.response.edit_message(content=self._text(rows, 0), view=MainPanel(rows, 0))

    @staticmethod
    def _text(rows, page=0):
        if not rows:
            return "📭 **Vault is empty.** Click **➕ Add** to store your first bot."
        total = (len(rows) - 1) // 25 + 1
        chunk = rows[page*25:(page+1)*25]
        lines = [f"🤖 **Bot Vault** — {len(rows)} bot(s) (page {page+1}/{total})"]
        for name, cid, notes, _ in chunk:
            lines.append(f"• **`{name}`**" + (f" — `{cid}`" if cid else ""))
        return "\n".join(lines)[:2000]

# ---------- Bot + health loop ----------
class VaultBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix="!v ", intents=discord.Intents.default())

    async def setup_hook(self):
        init_db()
        await self.tree.sync()
        self.health_loop.start()
        print(f"Synced. Owner={OWNER_ID}")

    @tasks.loop(minutes=HEALTH_INTERVAL_MIN)
    async def health_loop(self):
        try:
            owner = await self.fetch_user(OWNER_ID)
            dead = []
            for (name, _, _, _) in list_bots():
                b = get_bot(name)
                if not b or not b["token"]:
                    continue
                s, _ = await bot_api(b["token"], "GET", "/users/@me")
                record_status(name, s == 200, s)
                if s != 200:
                    dead.append((name, s))
                await asyncio.sleep(0.5)  # gentle pacing
            if dead:
                msg = "🚨 **Dead tokens:**\n" + "\n".join(f"• `{n}` — HTTP {s}" for n, s in dead)
                try:
                    await owner.send(msg[:2000])
                except Exception:
                    pass
        except Exception as e:
            print(f"[health] {e}")

    @health_loop.before_loop
    async def before_health(self):
        await self.wait_until_ready()

bot = VaultBot()

@bot.tree.command(name="vault", description="Open your bot management vault")
async def vault_cmd(i: discord.Interaction):
    if i.user.id != OWNER_ID:
        return await i.response.send_message("Not authorized.", ephemeral=True)
    rows = list_bots()
    await i.response.send_message(
        content=MainPanel._text(rows, 0), view=MainPanel(rows, 0), ephemeral=True
    )

@bot.tree.command(name="status", description="Run a health check on all bots")
async def status_cmd(i: discord.Interaction):
    if i.user.id != OWNER_ID:
        return await i.response.send_message("Not authorized.", ephemeral=True)
    await i.response.defer(ephemeral=True)
    rows = list_bots()
    lines = [f"🩺 **Health check** — {len(rows)} bot(s)"]
    for (name, _, _, _) in rows:
        b = get_bot(name)
        if not b or not b["token"]:
            lines.append(f"• `{name}` — ❌ no token")
            continue
        s, _ = await bot_api(b["token"], "GET", "/users/@me")
        record_status(name, s == 200, s)
        lines.append(f"• `{name}` — {'✅' if s == 200 else '❌'} HTTP {s}")
        await asyncio.sleep(0.5)
    await i.followup.send("\n".join(lines)[:2000], ephemeral=True)

if __name__ == "__main__":
    bot.run(DISCORD_TOKEN)