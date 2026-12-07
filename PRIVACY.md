# Privacy Policy

**Last updated:** 2026-11-30
**Bot:** Songbird
**Contact:** Open an issue at https://github.com/lexxieblack/songbird/issues or message the bot owner on Discord.

---

## 1. What data we collect

### 1.1 Data you actively provide

| Data | Where it's stored | Purpose |
|---|---|---|
| Message content sent to the bot (DMs and @mentions) | PostgreSQL (`chat.message`, `chat.guild_message` tables) | To power AI conversations with memory |
| Optional information you set via `/manage` | PostgreSQL (`chat.user_info` table) | To let you provide context the AI can reference |
| Feedback you submit via `/feedback` | Discord forum threads (not in our database beyond the thread mapping) | To receive and respond to user feedback |
| Slash command inputs | Not stored long-term; processed in memory | To execute the command you requested |

### 1.2 Data collected automatically

| Data | Where it's stored | Purpose |
|---|---|---|
| Discord User ID | PostgreSQL (all chat/user_info/management tables) | To associate conversations with your account; to enforce user bans |
| Discord Guild ID | PostgreSQL (`chat.guild_message`, `management.guild_ban` tables) | To associate server conversations with that guild; to enforce guild bans |
| Ban reason text (if provided by bot owner) | PostgreSQL (`management.user_ban`, `management.guild_ban` tables) | To document why a user or guild was banned |
| Blackwall config (server ID, configured channel IDs, whitelisted role IDs, punishment mode, ban counter) | PostgreSQL (`management.blackwall` table) | To enforce the server-admin-configured blackwall channel |
| Blackwall audit events (action, target user ID, server ID, channel ID, timestamp) | PostgreSQL (`management.audit_log` table) | To record blackwall events for moderation auditing |
| Server settings (server ID, AI toggle values, moderation log channel IDs, ignored channel IDs, auto-role IDs, keep-roles toggle) | PostgreSQL (`guild_settings_ai`, `guild_settings_logging`, `guild_settings_roles` tables) | To remember the server admin's configuration |
| Role snapshots (server ID, user ID, role IDs, leave time) | PostgreSQL (`guild_member_roles` table) | To restore a member's roles if they rejoin; retained for up to 30 days, then deleted |
| Discord username and display name | Sent to the LLM provider as context; not stored separately | To give the AI awareness of who it's talking to |
| Message timestamps | PostgreSQL (all chat tables) | To maintain conversation ordering |

> **Note on the blackwall:** When a server moderator configures the blackwall channel and a non-whitelisted, non-admin member posts there, Songbird deletes that message and applies the mode configured by the server admin: it may DM the member a warning, kick them, ban them (Discord also removes their recent messages), or only log the event. The event is counted and written to the audit log (user ID, server ID, channel ID, timestamp). If a log channel is configured, identifying details are posted there — the user's username, avatar, account age, join date, server roles, and the triggering message content. This information is surfaced within that server's own log channel for moderation purposes; it is not sent to any third party, nor is it saved by Songbird beyond the audit record.

> **Note on server moderation logs:** A server admin can choose channels for member joins/leaves, message edits/deletes, and voice joins/leaves/moves, and can exclude specific channels from the message and voice logs. When enabled, Songbird posts those events to the chosen Discord channel, including the author or member mention, the member's roles on leave and ban, message content or a diff for edits, attachment names, and account/join timing. Logging is off by default. Songbird does not store the logged message content in its database; the log exists only in that server's Discord channel and follows the server's retention settings. Deleted messages that were not cached by the bot are logged with metadata only, and bulk-delete files include only cached messages.

### 1.3 Data we do NOT collect

- Your IP address
- Your email address
- Your Discord password or token
- Your direct messages with other users (only messages sent to the bot)
- Voice or video data
- Files or images you attach (unless explicitly processed by a command)

---

## 2. How we use your data

- To generate AI responses in conversations
- To maintain conversation history across sessions
- To improve the bot's responses by providing the LLM with relevant context
- To respond to feedback and support requests
- To debug and fix issues (via structured logs)
- To enforce server-admin-configured moderation (the blackwall), including banning unauthorized members and logging the event
- To provide server-admin-configured moderation logs for member, message, and voice events

---

## 3. Data shared with third parties

### 3.1 Google Gemini API

When you chat with Songbird, your messages (including conversation history) are sent to **Google's Gemini API** for AI processing. The bot currently uses `gemini-3.5-flash-lite`, with `gemma-4-31b-it` as a fallback when the primary model is unavailable. This includes:
- The conversation history (up to 30 prior messages)
- Your current message
- Your Discord username and display name
- The server and channel name the conversation happens in
- Any user info you've provided via `/manage`
- Content of a message you reply to, when the bot can read it

The model may use Google Search grounding when it decides a live search would help — this is how `/quickchat` answers factual questions, and the same tool is available to the other AI commands. When that happens, the search query is also processed by Google Search. `/summary` sends the text you provide to the same API.

Songbird uses Google's **paid tier**. Google states that on the paid tier, prompts and responses are not used to improve its products. Google's processing is otherwise governed by [Google's Privacy Policy](https://policies.google.com/privacy) and [Google's AI Terms](https://ai.google.dev/terms). Songbird does not control how Google handles data sent to their API.

### 3.2 Wolfram Alpha

When you use `/wolfram`, your query text is sent to Wolfram Alpha for processing. See [Wolfram's Privacy Policy](https://www.wolfram.com/legal/privacy/).

### 3.3 Google Cloud Translation

When you use `/translate`, your text is sent to Google Cloud Translation. When you translate an image, the picture is read on Songbird's host by Tesseract and only the extracted text is sent to Google Cloud Translation; the image itself is not uploaded to Google. See [Google's Privacy Policy](https://policies.google.com/privacy).

### 3.4 Link resolution

When you use `/fix` or the auto link-fixer processes a message, requests may be sent to the URL's host and to the configured embed provider (for example `api.vxtwitter.com`) to resolve redirects and count gallery images. No identifying information beyond standard HTTP headers is sent.

### 3.5 GIF conversion

When you use `/gif`, the linked video (or your uploaded attachment) is downloaded to Songbird's host, converted with ffmpeg, and posted back as a GIF. The source video and the GIF are transient: they live in a temporary directory that is deleted as soon as the reply is sent, and are never stored in the database. Requests go to the video's host; Instagram and age-gated videos may use a cookies file configured by the bot operator. No user data beyond the link itself is sent.

### 3.6 Currency conversion

When you use `/convert`, only the currency pair is sent to [Frankfurter](https://frankfurter.dev) for European Central Bank reference rates. No user data is sent.

---

## 4. Data storage and security

- **Database:** PostgreSQL, hosted on the bot operator's infrastructure (chat, feedback, and management schemas)
- **Encryption:** Standard database-level security practices are followed
- **Logs:** Message content may appear in application logs (stdout) for debugging. Logs are not publicly accessible.
- **In-memory caches:** These hold no message content and are cleared on restart: ban-check results (user and guild IDs, 60 seconds), per-server settings (server ID, log channel IDs, ignored channel IDs, and auto-role IDs, 60 seconds), member-removal ban markers (user and guild IDs, 30 seconds), recently fixed message IDs (dropped when the message is edited or its Restore button times out after a minute), and a per-server/user blackwall warning cooldown (5 minutes).
- **No third-party analytics:** We do not use Google Analytics, Sentry, or similar services

### Security measures

- Database access is restricted to the bot application only
- API keys are stored in environment variables, never in code
- The bot token is kept confidential and not shared

---

## 5. Data retention

- **Conversation messages:** Each conversation keeps only its newest 200 messages by default; older messages are trimmed after each exchange. The cap is configurable via `DB__RETENTION_COUNT`.
- **User info:** Stored indefinitely until overwritten or your user data is erased.
- **Ban records (user/guild):** Stored indefinitely until the bot owner removes them (see section 6.5).
- **Management and blackwall audit events:** Ban/unban and blackwall punishment events are stored indefinitely until the bot owner cleans up the records.
- **Server moderation logs:** Posted to the server admin's chosen Discord channel; retained according to that server's Discord settings. Songbird does not store the logged content in its database.
- **Feedback threads:** Retained in Discord indefinitely.
- **Logs:** Retained according to the hosting environment's log rotation.

Conversation history is bounded by the retention cap, not by a time limit. You control your data (see section 6).

---

## 6. Your rights and control

### 6.1 Export your data

Use `/export` to download your DM conversation history as a JSON file. This includes every message you and the bot have exchanged in DMs that is still within the retention cap, ordered by timestamp.

**What's included:** Your DM conversation messages from the `conversation` and `message` tables (role, content, timestamp), up to the configured retention limit.
**What's not included:** Guild/server conversations (these are associated with the guild, not your user ID), user info biographical data.

### 6.2 Delete your data

| Action | Command | What it does |
|---|---|---|
| Reset all conversations | `/manage` → "Reset Conversation" | Deletes all your DM messages from the database |
| Delete last message | `/manage` → "Delete Last Message" | Deletes only your most recent DM message |
| Overwrite user info | `/manage` → "Edit User Info" | Replaces your stored biographical info |

### 6.3 Request manual deletion

If you need data deleted that isn't covered by the commands above, open an issue at https://github.com/lexxieblack/songbird/issues.

### 6.4 Object to processing

If you do not want your data processed by the LLM, do not use the chat features.

### 6.5 Ban records

Ban records (user ID or guild ID plus optional reason) are stored for moderation enforcement. These records are **not user-deletable** — they are managed exclusively by the bot owner. If you believe you have been incorrectly banned, open an issue at https://github.com/lexxieblack/songbird/issues.

When a ban is issued, the user's profile, DM conversation, feedback pointer, every message they authored in DMs and guilds, and any stored role snapshots are permanently deleted from the database. When a guild is banned, its conversation history is deleted while the guild registry and settings remain. Only the ban record itself (ID, reason, timestamp) is retained. If the ban is later lifted, no prior data is restored.

User and guild bans, and blackwall punishments, are recorded in the bot's audit log. These log entries (actor ID, target user or guild ID, server ID, channel ID, action, timestamp, and reason where applicable) are **not user-deletable** and are managed by the bot owner (the server admin controls the blackwall channel itself via `/blackwall`).

---

## 7. AI-generated content disclaimer

AI responses are generated by Google's Gemini models and may be inaccurate, misleading, or inappropriate. Songbird is an entertainment bot that roleplays a fictional character — AI output should not be taken as factual. No AI output constitutes advice (legal, medical, financial, or otherwise).

---

## 8. Children's privacy

Songbird is not directed at children under 13. If you are under 13, do not use the bot. If we learn that we have collected data from a user under 13, we will delete it.

---

## 9. Changes to this policy

If this policy changes, the "Last updated" date at the top will be revised. Continued use after changes constitutes acceptance of the updated policy.

---

## 10. Contact

For privacy-related inquiries, open an issue at https://github.com/lexxieblack/songbird/issues or DM the bot owner on Discord.
