# 🔐 Vault Bot

A private, owner-only Discord bot that stores and manages your other bots' credentials — tokens, client IDs, client secrets, permissions, invite links — all from one clean Discord panel.

Only **you** (the configured `OWNER_ID`) can see or use anything.

---

## ✨ Features

- **One command** — `/vault` opens the entire panel
- **Add bots** via modal — paste a token, client ID auto-fills from Discord's API
- **Reveal secrets** — tokens & client secrets shown ephemerally, auto-delete after 30s
- **Invite link generator** — built on demand from client ID + permissions
- **Permissions builder** — toggle buttons, no permission-integer math
- **Health monitor** — auto-pings every bot every 60 min, DMs you dead tokens
- **Status history** — last 10 checks per bot
- **Server list + self-leave** — see where a bot is, make it leave (no perms needed)
- **Search + pagination** — handles 25+ bots cleanly

---

## 🚀 Setup

### 1. Create the vault bot

1. Go to <https://discord.com/developers/applications> → **New Application**
2. **Bot** tab → **Add Bot** → **Reset Token** → copy it (`DISCORD_TOKEN`)
3. **OAuth2** → **URL Generator** → check `bot` + `applications.commands` → open URL → add to your private server
4. Enable **Developer Mode** in Discord settings → right-click your name → **Copy User ID** (`OWNER_ID`)

### 2. Install

```bash
git clone <your-repo-url>
cd vault-bot
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install discord.py aiohttp python-dotenv
```

### 3. Configure

```bash
cp .env.example .env
# edit .env with your real values
```

`.env`:
```env
DISCORD_TOKEN=your_bot_token
OWNER_ID=your_user_id
```

Add at the very top of `vault_bot.py`:
```python
from dotenv import load_dotenv
load_dotenv()
```

### 4. Run

```bash
python vault_bot.py
```

You should see:
```
Synced. Owner=<your id>
Ready. Logged in as VaultBot#xxxx
```

### 5. Use

In your private server (or DM the bot):

1. `/vault` → panel opens (only you see it)
2. **➕ Add** → paste name + token → Save (client ID auto-fills)
3. Pick a bot from the dropdown → manage it:
   - 🔑 **Token** / 🕵️ **Secret** — reveal (auto-deletes in 30s)
   - 🔗 **Invite** — generated from client ID + perms
   - 🩺 **Ping** — verify token is alive
   - 📈 **History** — last 10 health checks
   - 🏠 **Servers** — where the bot is
   - 👢 **Leave Server** — bot removes itself
   - ⚙️ **Permissions** — toggle grid → Save

`/status` runs a manual health sweep of every stored bot.

---

## 🔒 Security notes

- **`vault.db` is plaintext.** All tokens/secrets are stored unencrypted in SQLite. File perms are `0600` (only your OS user can read it).
- **Back up `vault.db`** offline. If the host dies, everything is gone.
- **Never commit `.env` or `vault.db`** — both are in `.gitignore`.
- **Single owner.** Hardcoded to one `OWNER_ID`.
- **Reveals are ephemeral + auto-delete** — secrets never sit in channel history.

---

## 📁 Project layout

```
vault-bot/
├── vault_bot.py       # the bot
├── .env               # secrets (gitignored)
├── .env.example       # template (safe to commit)
├── .gitignore
├── vault.db           # local database (gitignored, created on first run)
└── README.md
```

---

## 🧰 Requirements

- Python 3.10+
- `discord.py` 2.x
- `aiohttp`
- `python-dotenv` (optional but recommended)

---

## ⚠️ Limitations

- Dropdowns cap at 25 items per page (pagination handles more bots; Leave-Server picker is capped at 25 servers per bot).
- `/users/@me/guilds` returns up to 200 servers per bot.
- Health loop runs every 60 min — edit `HEALTH_INTERVAL_MIN` to change (don't go below ~5 min or Discord rate-limits you).
- No co-owner support, no audit log, no export/import (removed by design).

---

## 🧪 Tested with

- Python 3.11
- discord.py 2.4
- Linux / macOS / Windows

---

## 📝 Notes

- **Made using AI** — this project was generated with AI assistance and reviewed/adapted for personal use.
- No warranty. Use at your own risk. You are responsible for the security of your own tokens and servers.

---

## 📜 License

MIT — see [LICENSE](LICENSE).