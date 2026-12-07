-- One history model for DMs and guilds.
--   scope = 'user'  -> user_id set, guild_id null (DMs and /chat share this)
--   scope = 'guild' -> guild_id set, user_id null (passive guild chat)
-- The partial unique indexes make "one user conversation" and "one guild conversation"
-- real constraints rather than conventions.
-- Deleting a bot_user row erases their user conversation (and messages) with it.
CREATE TABLE conversation (
    id         UUID NOT NULL,
    scope      TEXT NOT NULL,
    user_id    BIGINT,
    guild_id   BIGINT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT conversation_pkey PRIMARY KEY (id),
    CONSTRAINT conversation_scope_check CHECK (scope IN ('user', 'guild')),
    CONSTRAINT conversation_owner_check CHECK (
        (scope = 'user'  AND user_id IS NOT NULL AND guild_id IS NULL)
        OR
        (scope = 'guild' AND guild_id IS NOT NULL AND user_id IS NULL)
    ),
    CONSTRAINT conversation_user_id_fkey
        FOREIGN KEY (user_id) REFERENCES bot_user (user_id) ON DELETE CASCADE,
    CONSTRAINT conversation_guild_id_fkey
        FOREIGN KEY (guild_id) REFERENCES guild (guild_id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX conversation_user_key_idx
    ON conversation (user_id) WHERE scope = 'user';

CREATE UNIQUE INDEX conversation_guild_key_idx
    ON conversation (guild_id) WHERE scope = 'guild';

-- ids are UUIDv7 (utils/id_factory.make_id): the timestamp lives in the high bits,
-- so bytewise UUID order is chronological. History is ORDER BY id, and this index
-- serves both "last N" and "whole conversation" without a created_at tiebreaker.
--
-- Retention is count-based, not time-based (see README): the newest rows are kept,
-- older ones are trimmed after each save. The same index serves the trim.
-- Deleting a bot_user row erases every message they authored, in user and guild conversations.
-- Legacy guild rows have author_id NULL (the old schema never stored it) and so
-- cannot be attributed or erased per-user; see README.
CREATE TABLE message (
    id              UUID NOT NULL,
    conversation_id UUID NOT NULL,
    author_id       BIGINT,
    role            TEXT NOT NULL,
    content         TEXT NOT NULL,
    reply_to_id     UUID,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT message_pkey PRIMARY KEY (id),
    CONSTRAINT message_conversation_id_fkey
        FOREIGN KEY (conversation_id) REFERENCES conversation (id) ON DELETE CASCADE,
    CONSTRAINT message_author_id_fkey
        FOREIGN KEY (author_id) REFERENCES bot_user (user_id) ON DELETE CASCADE,
    CONSTRAINT message_role_check CHECK (role IN ('user', 'model')),
    CONSTRAINT message_content_check CHECK (content <> ''),
    -- Model rows never carry an author. User rows normally do; NULL means the
    -- author was never stored (legacy guild history) and cannot be attributed.
    CONSTRAINT message_author_check CHECK (role <> 'model' OR author_id IS NULL),
    -- Only model replies can point at the user message they answer.
    CONSTRAINT message_reply_to_check CHECK (reply_to_id IS NULL OR role = 'model'),
    CONSTRAINT message_reply_to_id_fkey
        FOREIGN KEY (reply_to_id) REFERENCES message (id) ON DELETE SET NULL
);

CREATE INDEX message_conversation_idx ON message (conversation_id, id);

-- "Which reply belongs to this user message?" for the data export.
CREATE INDEX message_reply_to_idx ON message (reply_to_id) WHERE reply_to_id IS NOT NULL;

-- "Delete everything this user ever said" without a sequential scan.
-- The FK cascade already handles the erasure path; this index also serves
-- per-author export and moderation queries.
CREATE INDEX message_author_idx ON message (author_id) WHERE author_id IS NOT NULL;

-- Count-based trim, run after saving the model reply, in the same transaction:
--
--   DELETE FROM message
--   WHERE conversation_id = $1
--     AND id < (
--         SELECT id FROM message
--         WHERE conversation_id = $1
--         ORDER BY id DESC
--         OFFSET $2 - 1
--         LIMIT 1
--     );
--
-- With fewer than $2 rows the subquery is empty, the comparison is NULL, and
-- nothing is deleted. $2 is the per-conversation retention cap.
