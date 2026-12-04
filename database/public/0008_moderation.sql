-- Bans are intentionally independent of guild/user rows: a guild ban must outlive
-- the bot's membership, and a user ban must outlive a profile reset.
-- Ban checks are a PK lookup, so no secondary index.
CREATE TABLE user_ban (
    user_id    BIGINT NOT NULL,
    reason     TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT user_ban_pkey PRIMARY KEY (user_id)
);

CREATE TABLE guild_ban (
    guild_id   BIGINT NOT NULL,
    reason     TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT guild_ban_pkey PRIMARY KEY (guild_id)
);
