# Privacy Policy

**Last updated:** 2026-12-09
**Bot:** Songbird
**Contact:** Open an issue at https://github.com/lexxieblack/songbird/issues or message the bot owner on Discord.

This policy explains what Songbird collects, why it needs it, who sees it, and what you can do about it. It is written in plain language. If you want the exact database tables and code-level details, they are in the source code and README.

In this policy, “we” means the person or people who run Songbird.

---

## 1. What we collect

### 1.1 What you give us

| What | Where it goes | Why |
|---|---|---|
| Messages you send to Songbird, including DMs, `/chat`, mentions, and replies | Our database | So conversations can have memory and history |
| Text files and images you upload with chat, quick chat, or summary | Used to answer you for that turn; not saved | To let the AI read what you attached. Chat history stores only the filenames |
| Text files Songbird attaches to its replies | Our database, and the Discord message | So long scripts and data are delivered as a file and can be replayed in later turns |
| Facts you ask Songbird to remember, or that it saves about you | Our database | So the AI can remember useful context |
| Your personal settings | Our database | To remember whether `/chat` is private, whether web search and memory are on, and whether you have seen the `/chat` privacy hint |
| Feedback you send with `/feedback` | A Discord forum thread, plus a small record in our database linking that thread to you | So we can reply to your feedback |
| Other command inputs, such as `/quickchat`, `/summary`, `/wolfram`, `/search`, `/convert`, and `/translate` | Used to answer you; not saved to our database | To run the command you asked for |
| Game actions, wagers, and match results | Our database | To run games, settle escrow, and keep scores |
| Daily transmission guesses, solve or fail result, and streak | Our database | To rebuild the board, score guesses, and keep streaks |

Some command text may still appear in logs while we debug problems. See section 4.

### 1.2 What we collect automatically

| What | Where it goes | Why |
|---|---|---|
| Your Discord user ID, and when you first and last used the bot | Our database | To link conversations to your account and enforce user bans |
| Discord server ID, and when Songbird joined or left | Our database | To link server conversations to that server, keep settings if Songbird rejoins, and enforce server bans |
| Ban reasons, if the bot owner bans a user or server | Our database | To record why the ban happened |
| Blackwall setup, such as the chosen channel, log channel, allowed roles, and punishment | Our database | To run the server’s blackwall channel |
| Blackwall events, such as log-only events, warnings, kicks, and bans | Our database | To keep a moderation record |
| Server settings, such as AI toggles, log channels, ignored channels, auto-roles, and role keeping | Our database | To remember what the server admin configured |
| Role snapshots, if a server uses role keeping | Our database | To restore a member’s roles if they rejoin within 30 days |
| Your Discord username, and your display name in passive server conversations | Sent to the AI as context; passive server messages also include them in the stored message text | So the AI knows who it is talking to |
| Message IDs and timestamps | Our database | To keep conversation history in the right order |
| The daily transmission answer served on each date | Our database | So editing the word list never changes a day that has already been played |
| Your eddies balance, lifetime winnings, claim date, and a ledger of every change | Our database | To run the wallet and make every balance auditable |
| Per-game wins, losses, draws, and ELO ratings, globally and per server | Our database | To show stats and leaderboards |
| Game board channel and message IDs, including per-player DM boards | Our database | To restore a table after a restart |
| Per-server games settings, daily post channel, and the last date a daily post was made | Our database | To remember whether games are enabled and where to post the daily |

**Blackwall:** A server admin can turn a channel into a blackwall. If a member who is not an admin and not on the allowed-role list posts there, Songbird deletes the message and applies the configured punishment: a warning DM, a kick, a ban, or log only. Songbird ignores bot accounts. Successful actions are recorded in our moderation records. If a log channel is set, the log shows the user’s username, avatar, account age, join date, roles, message content, and attachment names. That log stays in the server’s Discord channel; we do not save it in our database.

**NetWatch (server moderation logs):** A server admin can choose channels for member joins and leaves, message edits and deletions, and voice activity. They can also exclude specific channels. When enabled, these logs can include mentions, roles, message content or a diff, attachment names, and account or join timing. NetWatch is off by default. We do not save the log messages in our database; they live in the server’s Discord channel and follow that server’s retention settings.

### 1.3 What we do not collect

- Your IP address
- Your email address
- Your Discord password or token
- Your direct messages with other people, unless you send them to Songbird
- Voice or video data
- Files or images you attach, unless a command explicitly processes them

---

## 2. How we use your data

- To generate AI responses and keep conversation history
- To give the AI relevant context, such as your memories, the server name, and the channel name
- To remember your settings and preferences
- To deliver and respond to feedback
- To debug and fix problems
- To run the blackwall and server moderation tools a server admin has configured
- To enforce user and server bans
- To run games, settle wagers, keep scores, and render leaderboards
- To run the daily transmission, score guesses, keep streaks, and pay the streak bonus

We do not use third-party analytics.

---

## 3. Who we share it with

### 3.1 Google’s AI services

When you use chat, summary, or quick chat, your messages and related context are sent to Google’s AI services. Songbird currently uses Google’s Gemini models, with a smaller fallback model from the same provider. This can include:

- Up to 30 previous messages from the conversation
- Your current message
- Your Discord username, and your display name in passive server conversations
- The server and channel name
- Memories, when memory is on
- The content of a message you reply to, when Songbird can read it
- The text or image data of files you attach for the current turn, when Songbird can read them

If web search is on, Google may search the web for an answer. If a message contains a link, Google may read that page. `/summary` sends the text you provide to the same service.

We use Google’s paid tier. Google says paid-tier prompts and responses are not used to improve its products. Google’s own privacy policy and AI terms govern how Google handles the data.

### 3.2 Wolfram Alpha

When you use `/wolfram`, your query is sent to Wolfram Alpha. Wolfram’s privacy policy applies.

### 3.3 Brave Search

When you use `/search`, your query is sent to the Brave Search API. No Discord user ID, username, server, or channel is included. Brave’s privacy policy applies.

### 3.4 Google Cloud Translation

When you use `/translate`, your text is sent to Google Cloud Translation. If you translate text inside an image, Songbird reads the image on its own server with Tesseract and sends only the extracted text to Google. The image itself is not uploaded.

### 3.5 Link fixing

When you use `/fix`, or when the automatic link fixer sees a link in a message, Songbird may contact the linked site and the services used to improve embeds, such as vxtwitter. This is used to follow redirects and count gallery items. No account information is sent.

### 3.6 GIF conversion

When you use `/gif`, Songbird downloads the linked video, or receives your uploaded file, converts it on its own server, and posts the GIF back. The source file and the GIF are temporary and deleted shortly afterwards. They are not saved in our database. For a link, requests go to the video’s host. Instagram and age-gated videos may use a cookies file configured by the bot operator. For a link, no user data beyond the link is sent.

### 3.7 Currency conversion

When you use `/convert`, Songbird sends the currency pair to Frankfurter for European Central Bank reference rates. No user data is sent.

### 3.8 Discord

Songbird runs on Discord. Messages, forum threads, and moderation logs that exist in Discord are also stored and governed by Discord and by the server’s own settings.

---

## 4. How we store and protect it

- **Database:** Songbird uses a private database on its own infrastructure.
- **Access:** Database access is limited to the bot’s own account.
- **Logs:** Message content, user IDs, usernames, and server IDs may appear in the bot’s logs while we debug problems. These logs are not public.
- **Temporary memory:** Songbird keeps short-lived information in memory to stay responsive, such as ban checks, server and user settings, blackwall settings, warning cooldowns, and recent fixed-message IDs. This does not include message text, and it is cleared when the bot restarts.
- **No analytics:** We do not use Google Analytics, Sentry, or similar tracking services.
- **Secrets:** API keys and the bot token are kept in environment variables, not in code.

---

## 5. How long we keep it

- **Conversation messages:** Each conversation keeps its newest 200 messages by default. Older messages are removed after each exchange. The bot operator can change this limit.
- **Memories:** Kept until you edit or delete them, or erase your data.
- **Your settings:** Kept until you erase your data.
- **Your wallet and game stats:** Kept until you erase your data.
- **Finished, expired, and abandoned matches:** Deleted 90 days after their last update. Wallet ledger entries are deleted on the same schedule. Game stats and ratings are kept until you erase your data.
- **Daily transmission guesses, results, and streaks:** Kept until you erase your data.
- **Daily answers served:** Deleted 400 days after the puzzle date.
- **Ban records:** Kept until the bot owner removes them.
- **Moderation records:** Kept until the bot owner cleans them up.
- **NetWatch (server moderation logs):** Kept in the server’s Discord channel, not in our database.
- **Feedback threads:** The Discord thread stays in Discord. The link between the thread and your account is deleted when you erase your data or are banned.
- **Debug logs:** Kept according to the hosting environment’s log rotation.

Conversation history is limited by message count, not by a time limit. Files Songbird attached to a reply are deleted with that message.

---

## 6. Your choices

### 6.1 Export your data

Use `/user-settings` → **Data** → **Export data** to download a JSON file containing your shared DM and `/chat` conversation, your messages in server conversations and the replies they received, every memory stored about you, and the text of any files Songbird attached to those replies.

It does not include model replies in server conversations that were not linked to one of your messages, or other people’s messages.

### 6.2 Delete your data

| Action | Where to find it | What it does |
|---|---|---|
| Reset conversation | `/user-settings` → Data → Reset conversation | Deletes your shared DM and `/chat` messages, and any files attached to them, from our database |
| Delete last exchange | `/user-settings` → Data → Delete last message | Deletes the newest user message and its reply from your shared conversation |
| Forget a memory | `/user-settings` → AI → Manage memories | Deletes one stored fact |
| Erase everything | `/user-settings` → Data → Erase everything | Deletes your settings, memories, shared conversation, authored messages, feedback link, wallet, ledger, game stats, daily transmission plays and streak, and stored role snapshots. Any live game you are in is abandoned and the other seats are refunded first. Discord messages, moderation records, and ban records stay |

### 6.3 Ask us to delete something

If you need something deleted that the commands above do not cover, open an issue at https://github.com/lexxieblack/songbird/issues.

### 6.4 Object to processing

If you do not want your data processed by the AI, do not use the chat features.

### 6.5 Bans

Ban records are kept for moderation and are not user-deletable. They are managed by the bot owner. If you believe you were banned incorrectly, open an issue at https://github.com/lexxieblack/songbird/issues.

When a user is banned, their settings, memories, shared conversation, feedback link, messages they authored in DMs and servers, wallet, game stats, daily transmission plays, role snapshots, and live-game seats are handled by the erasure path: live games are abandoned and the other seats refunded, then the user’s data is permanently deleted. When a server is banned, its conversation history is deleted, while the server record and its settings remain. The ban record and its moderation record are kept. If a ban is later lifted, no previous data is restored.

User and server bans, and blackwall punishments, are recorded in our moderation records. These records are not user-deletable and are managed by the bot owner. Server admins control the blackwall channel itself with `/blackwall`.

---

## 7. AI-generated content

AI responses are generated by Google’s AI models and may be inaccurate, misleading, or inappropriate. Songbird is an entertainment bot that roleplays a fictional character. Do not treat its output as fact. It is not legal, medical, financial, or other advice.

---

## 8. Children

Songbird is not directed at children under 13. If you are under 13, do not use the bot. If we learn that we have collected data from a child under 13, we will delete it.

---

## 9. Changes to this policy

If this policy changes, we will update the “Last updated” date at the top. Continued use after a change means you accept the updated policy.

---

## 10. Contact

For privacy questions, open an issue at https://github.com/lexxieblack/songbird/issues or message the bot owner on Discord.
