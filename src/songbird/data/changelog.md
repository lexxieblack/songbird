## 4.1.4 — 2026-12-29

### Fixed
- Portau's Joker slot picker and Back button now respond reliably on slow connections, so a Joker click no longer times out.

## 4.1.3 — 2026-12-29

### Improved
- All game boards now mark the active player with the pink turn arrow and show a blank block next to the waiting player, including during Portau card reveals.

### Fixed
- The turn arrow and warning emojis were missing their animated flag and showed as plain text (for example, `:turn_arrow:`) instead of the real emoji.
- Portau's hand panel no longer repeats the turn arrow beside the "Waiting for the other player" message.

## 4.1.2 — 2026-12-28

### Improved
- Portau and Portau Solo now show the Portau logo in the games hub, and active game boards mark the current turn with a pink arrow.

### Fixed
- `/games challenge` now recognises group DMs even when Discord omits channel details.

## 4.1.1 — 2026-12-28

### Fixed
- Portau boards and hand panels now refresh in place, with a **Refresh** button on the hand panel; cards and controls stay visible but disabled when it is not your turn or the match is over.
- `/games challenge` now posts one shared board in group DMs instead of separate DM boards. Challenges require a server or group DM, and **Battleship** is limited to server channels.

## 4.1.0 — 2026-12-28

### New
- **Portau** joins the games hub as an unrated two-player card duel. The host sets a wager or enters 0 for a free match, hands stay open, and cards fill a 13-slot A–K board for edge, gap, and midpoint points. Jokers fit any slot, matching ranks steal them for 0 points, and trades cost 1 point.
- **Portau Solo** is free practice against a bot with the same rules.
- The games hub now pages through games with **Previous** and **Next** buttons as the list grows.

## 4.0.1 — 2026-12-25

### Fixed
- Passive guild chat now requires an actual mention, so replies to Songbird without one no longer trigger a response.

## 4.0.0 — 2026-12-21

Songbird's 4.0 rewrite brings one shared conversation, personal controls, and a full games hub together.

### Shared chats and AI
- **One conversation everywhere.** DMs and `/chat` now share the same history, so what you say in a DM is available in a server and vice versa.
- **Private replies by default.** `/chat` replies in servers stay visible only to you unless you change your preference in `/user-settings`.
- **Memory you control.** Songbird can remember durable facts and update them when you correct them. Review, edit, or clear memories in `/user-settings`.
- **Files and images.** Upload text files or images with `/chat`, or include them in a mention or reply, for Songbird to read during that turn.
- **`/quickchat`** gives one-off answers with Google Search grounding and URL context, without saving anything to your history.
- **`/summary`** condenses pasted text, an uploaded text file or image, or a linked page.

### Translation and tools
- **Image translation.** Upload an image to `/translate` or use the message context menu to read and redraw signs, screenshots, and menus in another language, with optional source-language hints.
- **`/gif`** turns short video links, uploads, and images into GIFs, automatically fitting Discord's upload limit.
- **`/search`** finds web pages with titles, snippets, and follow-up links without an AI model in the path.
- **Link fixing.** Social media links are rewritten for proper embeds, tracking parameters are stripped, and a Restore button puts the original embed back.
- **`/help`** is now an interactive browser for every command, its options, and examples.
- **`/changelog`** shows what changed in each release.

### Personal and server settings
- **`/user-settings`** brings together chat visibility, search, memory, conversation reset, last-message deletion, JSON export, and full data erasure in one personal panel.
- **`/server-settings`** manages passive AI chat, NetWatch, auto-roles, and Keep roles in one admin panel.
- **`/blackwall`** configures a honeypot channel with logging, warnings, kicks, or bans and role whitelisting.
- **NetWatch** gives clearer moderation logs for joins, leaves, message edits and deletes, and voice activity, with per-channel filters.

### Games and eddies
- **The games hub** adds a shared eddies wallet, a daily claim, bets and payouts, per-game stats, server and global leaderboards, private challenges, and server controls.
- **New tables:** Connect 4, Tic-Tac-Toe and solo Tic-Tac-Toe, Hangman, Battleship, Deathroll, and Blackjack. Rules live behind the How to play button, and live tables survive restarts.
- **`/transmission`** is a daily word puzzle with a private board, streaks, and a streak bonus in eddies.
- **`/games howto`** explains any game's rules with the same game picker used across the hub.
