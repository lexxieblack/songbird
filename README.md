# Songbird

A Discord bot that embodies the persona of **Song So Mi (Songbird)** from Cyberpunk 2077, post-canon (after Phantom Liberty). Features AI-powered conversations with memory, social media link fixing, translation, and computational knowledge queries.

![Python](https://img.shields.io/badge/Python-3.13%2B-3776AB?style=for-the-badge&logo=python)
![Pycord](https://img.shields.io/badge/Pycord-2.8.1-5865f2?style=for-the-badge&logo=python&logoColor=5865f2)
![Gemini](https://img.shields.io/badge/Model-Gemini_3.5_Flash--Lite-8E75B2?style=for-the-badge&logo=googlegemini)
![CI](https://img.shields.io/github/actions/workflow/status/lexxieblack/songbird/ci.yml?style=for-the-badge&logo=github)

---

## Features

### AI Chat (`/chat`)
Conversational AI driven by Google Gemini, with per-user memory and a shared conversation history stored in PostgreSQL. DMs and `/chat` are one conversation: what you say in a DM is available when you use `/chat` in a server, and vice versa. `/chat` replies are private by default in servers and can be made public in `/user-settings`. Songbird can save durable facts about you and update them when you correct them. When a reply is a script, config, dataset, or anything else too long to paste, it is attached as a text file with a short caption instead of being split across messages. Songbird can read text files and images you upload with `/chat`, in DMs, or in mentions and replies; the content is used for that turn only and the saved history keeps just the filenames. Server admins can toggle passive mention and reply responses independently with `/server-settings`.

### Quick Chat (`/quickchat`)
One-off AI queries with Google Search grounding and URL context — no context, no history saved. When sources are found, they appear as link buttons on the reply. Long scripts and data can be attached as files, which are not stored. A text file or image can be uploaded with the command for that query.

### Summary (`/summary`)
Summarize pasted text, an uploaded text file or image, or read a linked page with AI.

### Link Fixing (`/fix`)
Fix social media embeds automatically (when the domain is marked `chat` in the config) or on demand:
- Twitter/X → vxtwitter (galleries get page links)
- Instagram → oginstagram
- Reddit → vxreddit
- TikTok → d.tiktokez (follows redirects)
- Facebook → facebed
- Threads → fixthreads
- Also strips tracking parameters from all URLs (YouTube, etc.)

The bot also fixes every link in a message, and the first reposted link carries a **Restore** button that puts the original embed back.

### GIF Conversion (`/gif`)
Turn a short video into a GIF from a link (X, Bluesky, TikTok, Instagram, YouTube, Reddit, or a Discord media link) or an uploaded video, with optional start time and length:
- `/gif link:https://x.com/... start:2 duration:5`
- `/gif` with a video attachment instead of a link

Upload an image and the bot returns it as a single-frame GIF, which Discord's GIF picker can save as a favorite. Start time and length are ignored for images.

Conversion runs on the bot's host with the ffmpeg binary bundled by `imageio-ffmpeg`, so there is nothing to install. GIFs are scaled and re-encoded down a quality ladder until they fit Discord's upload limit, and the result is posted inline. Long videos need an explicit `start`; only the requested window is downloaded. Supported sites come from `gif.sources` in `config.toml`.

### Translation (`/translate`)
Translate text between languages via Google Cloud Translation. To translate an image, upload it to `/translate` or right-click a message → **Apps** → **Translate**: attachments and linked images that Discord embeds are read with OCR and redrawn in place, so signs, screenshots, and menus come back readable. The form also asks for the source language, which narrows OCR and makes it more accurate; if a language pack is missing, ask for it with `/feedback`.

### Wolfram Alpha (`/wolfram`)
Query Wolfram Alpha for computational knowledge, math, and factual answers — returns a GIF result.

### Web Search (`/search`)
Find web pages for a topic without an AI model in the path: `/search query:wowhead jaina proudmoore` returns the top result with its title, snippet, and link, plus the next few as link buttons. Add an optional `site` to pin the domain, for example `site:wowhead.com`. Results come from the Brave Search API, so they are ranked and returned as-is.

### Convert (`/convert`)
Convert between currencies using ECB reference rates.

### User settings (`/user-settings`, personal install)
Your personal panel, split into Overview, AI, and Data. Requires a personal install; it works in servers too, with replies forced private where the server restricts external apps. Under AI you can make `/chat` replies private or public in servers, toggle Google Search in chat, turn memory on or off, and manage the facts Songbird remembers. Under Data you can reset your shared conversation, delete the last exchange, export everything as JSON (two-hour cooldown by default, configurable via `LLM__EXPORT_COOLDOWN_SECONDS`), or erase all of your stored data. The export includes any files Songbird attached to its replies. Conversation retention is 200 messages by default and configurable via `DB__RETENTION_COUNT`.

### Games and eddies (`/games`)
The shared games framework is live: a global **eddies** wallet, a once-per-day claim, lobbies and direct challenges, per-game stats, ELO leaderboards, and a per-server games toggle. Individual games appear in the hub as they ship. Pressing **Play** on a two-player game asks for the wager first, or for the starting number on a free table. The host can **Kick** a joiner from an open lobby: their stake is refunded, and they cannot rejoin that table. Game state is stored in PostgreSQL, so a table survives a restart, and every match is escrowed and settled atomically. The hub and every lobby carry a **How to play** button that opens a rules panel with a game picker, and the public daily post carries one too.

- `/games hub` opens the hub and wallet, paging through games with **Previous** and **Next** when the list grows.
- `/games howto [game]` explains any game's rules, with the same picker.
- `/games wallet` shows your balance and recent transactions.
- `/games claim` grants the daily amount.
- `/games stats [user]`, `/games leaderboard <game> [scope]`, `/games challenge <user> <game> [bet]`, and `/games lobby <game> [bet]` cover play and rankings.
- `/games settings` is the server admin panel: games toggle and daily post channel.

**Connect 4** is the first versus table. Press **Play** next to it in the hub to open a table in the current channel, or use `/games challenge` in a server or group DM for a match. The board is shared and rated, so a win or loss moves your server and global ELO; draw or resign as usual, and a resign forfeits the stake.

**Tic-Tac-Toe** has two tables. The versus table is unrated but takes wagers: press **Play** in the hub or use `/games challenge` for a private match, and **Resign** forfeits the stake. **Tic-Tac-Toe Solo** is free practice against a bot with no bet and no wallet movement. The hub message becomes the board; click the tile again to resume a live game, or **Play again** on a finished board. Both tables keep their own win/loss/draw records.

**Hangman** is a free solo word game. Press **Play** in the hub to open a private board with a six-to-ten-letter word, six lives, and a 26-letter keyboard; the hub message becomes the board, so a dismissed game resumes from **Play**, and a finished board offers **New game**. Correct letters reveal every position they occupy, wrong letters draw the next stage of the gallows, and a repeat guess is refused without costing a life. Wins and losses are recorded in your stats; no eddies change hands.

**Battleship** is the hidden-info table: two secret fleets on a 10×10 grid, A–J by 1–10. Each player gets a private placement grid (shuffle then confirm, or accept the automatic layout after five minutes), then fires from a private control panel opened with **Fire**; the public board shows the current shooter's target grid, and only fired-at cells ever appear, so an untouched ship is never revealed. **My fleet** shows your own grid. Battleship needs a server channel; other versus tables work in group DMs.

**Deathroll** is the two-seat dice ritual: press **Play**, enter a wager, then **Roll** from 1 to the current ceiling, which becomes the next ceiling; the first player to roll a 1 loses. **Deathroll** pays the whole pot to the survivor, while **Deathroll (Free)** lets you pick the opening ceiling and moves no eddies. Both are unrated, shared boards with **Resign**, and the last ten rolls stay visible.

**Blackjack** is the solo house table. Press **Play** next to it in the hub to open a private bet panel, pick a stake, and press **Deal**; there is no separate command. Six decks, a dealer who stands on all 17s, blackjack pays 3:2, and **Hit**, **Stand**, **Double**, and **Leave** settle in the same ephemeral message. Cards deal one at a time with animated art, and the dealer's hole card stays face down until the hand resolves. A hand that is walked away from expires after ten minutes and refunds the stake.

**Portau** is the open-hand card duel from Warframe's Tau update, in two tables. **Portau** is the two-player unrated table: the host picks a wager or enters 0 for a free match, and the winner takes the pot while ties refund. **Portau Solo** is free practice against a lookahead bot. Both share the 13-slot A–K board with 4- and 7-point slot highlights, both open hands and avatars on the public board, and an **Open hand** button that opens an ephemeral action panel with Play and Trade rows and a **Refresh** button. Trades cost 1 point, up to 4 per match; a Joker fits any empty slot, a matching rank steals it for 0 points, and discard-all is available when you have no playable card. The board fills after 13 cards and the higher score wins. In a group DM the board carries its own controls, and buttons stay visible but disabled when it is not your turn or the match is over.

Eddies are virtual and have no monetary value. A wager can be your whole balance, checked against both players' balances, and expired matches refund their stakes automatically.

### Daily transmission (`/transmission`)
One five-letter word per UTC day, six guesses, classic Wordle colours. The board is private to you, so it never spoils the channel, and `/transmission` rebuilds it from the guesses stored in PostgreSQL if you dismiss it. Answers come from a smaller common-word list; guesses must be in the larger allowed list. Solving grows a consecutive-day streak and pays a bonus of `min(25 × streak, 250)` eddies. A fail resets the streak. The daily eddies claim and the streak bonus are separate rewards.

Server admins can pick a daily post channel in `/games settings`. Songbird posts one message there after each UTC reset, with a **Play** button that opens a private board. Changing the answer list never rewrites a day that has already been served.

### Feedback (`/feedback`)
Send feedback through a modal — creates a forum thread for follow-up discussion.

### Blackwall (`/blackwall`, server admins)
Configure a channel as a honeypot for unauthorised bots. Non-whitelisted, non-admin members who post there are logged, warned, kicked, or banned depending on the configured punishment, and the triggering message is deleted.

### Server settings (`/server-settings`, server admins)
Configure passive AI chat, NetWatch, and roles for one server. AI mentions and replies can be toggled independently. NetWatch sets separate log channels for member joins/leaves, deleted/edited messages, and voice joins/leaves/moves; setting a channel enables that log, and clearing it disables it. Message and voice logs can also ignore specific channels, including a channel's threads for message events. Auto-roles are granted to humans who join after the configuration is saved; selected roles must sit below Songbird's highest role. “Keep roles” can remember a leaving member's roles for up to 30 days and restore them if they rejoin. Leave and ban logs include the member's roles. Logs are posted as embeds and are not stored in Songbird's database.

### Moderation (bot owner)
`/ban-user`, `/unban-user`, `/list-user-bans`, `/ban-guild`, `/unban-guild`, `/list-guild-bans` — ban enforcement also removes the banned user's or guild's stored data.

`/bot-settings` — opens a panel for the bot's availability status and custom status message; changes apply immediately.

---

## Commands

| Command | Description |
|---|---|
| `/chat` | Conversational AI with shared memory and history |
| `/quickchat` | One-off AI query (no history) |
| `/summary` | Summarize text or a URL |
| `/user-settings` | Memory, chat visibility, search, and your data (requires personal install) |
| `/translate` | Translate text or an uploaded image |
| Translate (context menu) | Translate a message, or an image in it |
| `/wolfram` | Query Wolfram Alpha |
| `/search` | Find web pages about a topic |
| `/convert` | Convert between currencies (ECB rates) |
| `/fix` | Fix social media links for better embeds |
| `/gif` | Turn a short video link, video, or image upload into a GIF |
| `/file` | Send text as a file attachment |
| `/ping` | Bot latency check |
| `/help` | Interactive help menu |
| `/changelog` | Browse user-facing changes by release |
| `/about` | Bot info with invite and source links |
| `/support` | Tip jar for API and hosting costs |
| `/feedback` | Send feedback |
| `/games hub` | Games hub, wallet, and daily claim |
| `/games howto [game]` | Rules for any game, with a game picker |
| `/games wallet` | Balance and recent eddies transactions |
| `/games claim` | Claim your daily eddies |
| `/games stats [user]` | Wins, losses, draws, and ratings |
| `/games leaderboard <game> [scope]` | Global or server rankings |
| `/games challenge <user> <game> [bet]` | Challenge someone to a match |
| `/games lobby <game> [bet]` | Open a table anyone can join |
| `/games settings` | Enable or disable games, and pick the daily post channel (admins only) |
| `/transmission` | Play today's daily word puzzle |
| `/blackwall` | Configure a honeypot channel (requires server install; admins only) |
| `/server-settings` | Configure passive AI chat, NetWatch log channels, and roles (requires server install; admins only) |
| `/ban-user`, `/unban-user`, `/list-user-bans` | Bot-owner user moderation |
| `/ban-guild`, `/unban-guild`, `/list-guild-bans` | Bot-owner server moderation |
| `/bot-settings` | Bot-owner status and custom status message |

Personal-install commands also work in servers, including servers where Songbird is not a member; Discord forces their replies to be ephemeral where the server restricts external apps.

---

## Prerequisites

- **Python 3.13+** ([website](https://www.python.org/))
- **PostgreSQL** ([website](https://www.postgresql.org/))
- **Google Gemini API key** ([get one here](https://aistudio.google.com/apikey))
- **Wolfram Alpha API key** ([get one here](https://developer.wolframalpha.com/))
- **Brave Search API key** ([get one here](https://api-dashboard.search.brave.com/))
- **Discord Bot Token** ([create an app](https://discord.com/developers/applications))
- **Privileged intents** — in the Developer Portal, open your app → **Bot** → **Privileged Gateway Intents** and enable **Message Content** and **Server Members**

---

## Setup

```bash
# Clone the repository
git clone https://github.com/lexxieblack/songbird.git
cd songbird

# Create a virtual environment and install dependencies
uv sync
```

### Configuration

```bash
cp .env.example .env   # then fill in the values below
```

Songbird loads settings from `config.toml`, constructor arguments, environment variables, `.env`, and Pydantic secrets files (if a secrets directory is configured), in that order — the first source with a value wins. For a normal `uv run` deployment that means `config.toml` overrides environment variables, which override `.env`. Nested values use a double underscore (`DB__URL`, `LLM__API_KEY`).

`bot.status` and `bot.activity` seed the `bot_settings` table on first startup. After that, `/bot-settings` owns them and later changes to those two config values are ignored.

The `[llm]` block also controls inbound uploads: `llm.attachments_enabled` turns reading uploaded text files and images on or off, and `attachments_max_per_turn`, `attachments_max_text_chars`, `attachments_max_text_total_chars`, `attachments_max_image_bytes`, `attachments_max_image_side`, and `attachments_max_total_bytes` set the per-turn limits. Text files are decoded and truncated into the prompt; images are sent to Gemini inline (scaled down past `attachments_max_image_side` or the byte cap, and dropped with a note when the text-only fallback model is in use).

| Variable | Description |
|---|---|
| `DISCORD_TOKEN` | Your Discord bot token |
| `DB__URL` | PostgreSQL connection string (e.g. `postgresql+psycopg://user:pass@localhost:5432/songbird`) |
| `LLM__API_KEY` | Google Gemini API key |
| `TRANSLATION__API_KEY` | Google Cloud Translation API key |
| `WOLFRAM__API_KEY` | Wolfram Alpha API key |
| `SEARCH__API_KEY` | Brave Search API key |
| `BOT__OWNER_ID` | Your Discord user ID |
| `BOT__FEEDBACK_CHANNEL_ID` | Forum channel ID for feedback |
| `BOT__MANAGEMENT_GUILD_ID` | Optional server ID where owner-only management commands are visible |
| `BOT__DEBUG_GUILD_ID` | Optional server ID for development |

The `[games]` block controls the wallet starting balance, daily claim, streak bonus, wager cap, lobby and match lifetimes, retention window, daily guess limit, word-list paths, and `disabled_games`. `answer_list`, `allowed_list`, and `hangman_list` accept a packaged filename or an absolute path. Per-server enablement and the daily post channel are stored in the database and changed with `/games settings`, not in `config.toml`.

Prompt files ship inside the package at `src/songbird/prompts/` (`persona.md`, `dev-persona.md`, `summary.md`, and `quickchat.md`). `llm.persona_prompt_path`, `llm.summary_prompt_path`, and `llm.quickchat_prompt_path` accept a packaged filename or an absolute path. Set `llm.reload_prompts = true` to pick up edits without a restart; the dev bot selects `dev-persona.md` with `LLM__PERSONA_PROMPT_PATH="dev-persona.md"` in `.env`.

### System dependencies

Image translation needs [Tesseract](https://github.com/tesseract-ocr/tesseract) for OCR and a font that covers the target script; plain text translation needs neither.

```bash
# Raspberry Pi / Debian: OCR, the language packs listed in config.toml, and a CJK-capable font
sudo apt install tesseract-ocr tesseract-ocr-eng tesseract-ocr-swe tesseract-ocr-deu \
  tesseract-ocr-fra tesseract-ocr-spa tesseract-ocr-por tesseract-ocr-ita tesseract-ocr-nld \
  tesseract-ocr-pol tesseract-ocr-rus tesseract-ocr-jpn tesseract-ocr-chi-sim tesseract-ocr-chi-tra \
  tesseract-ocr-kor fonts-noto-cjk

# macOS
brew install tesseract tesseract-lang
```

`translation.ocr_languages` in `config.toml` lists the language packs tried when the source language is set to auto.

GIF conversion needs no system packages: `imageio-ffmpeg` ships an ffmpeg binary for Linux arm64 and macOS arm64. Instagram and age-gated videos may need a `cookies.txt`; point `gif.cookies_file` in `config.toml` at one.

### Database Migrations

Migrations live in `database/public/`. Apply them manually in numeric order:

```bash
for f in database/public/*.sql; do
  psql -U your_user -d your_db -v ON_ERROR_STOP=1 -f "$f" || exit 1
done
```

### Run

```bash
uv run -m songbird
```

---

## Development

```bash
uv run ruff check src tests
uv run ruff format src tests
uv run mypy src tests
uv run pytest
```

Tests that need PostgreSQL are marked `db`: they start a throwaway container via Docker, or use `TEST_PUBLIC_DATABASE_URL` when set (that database is wiped and re-migrated from `database/public/`). Without either they are skipped.

---

## Tech Stack

- **[py-cord](https://github.com/pycord-development/pycord)** — Discord API library
- **[Pillow](https://python-pillow.org/)** — image decoding and redrawing
- **[Google Gemini](https://ai.google.dev/)** — LLM provider
- **[SQLAlchemy](https://www.sqlalchemy.org/)** — Async ORM (2.0 style)
- **[PostgreSQL](https://www.postgresql.org/)** — Database
- **[httpx](https://pypi.org/project/httpx/)** — Async HTTP client
- **[yt-dlp](https://github.com/yt-dlp/yt-dlp)** — Video extraction
- **[imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg)** — Bundled ffmpeg for GIF conversion
- **[structlog](https://pypi.org/project/structlog/)** — Structured logging
- **[pydantic-settings](https://docs.pydantic.dev/latest/concepts/pydantic_settings/)** — Configuration management

---

## Support

Songbird is free to use. If you'd like to help cover the AI and hosting costs:

[![Support Songbird on Ko-fi](assets/songbird_kofi_banner_small.png)](https://ko-fi.com/lexxieblack)

- [Ko-fi](https://ko-fi.com/lexxieblack)
- [GitHub Sponsors](https://github.com/sponsors/lexxieblack)

---

## Links

- [Invite Songbird](https://discord.com/oauth2/authorize?client_id=1407440417758122165)
- [Source Code](https://github.com/lexxieblack/songbird)
- [Privacy Policy](./PRIVACY.md)
- [Terms of Service](./TERMS.md)
