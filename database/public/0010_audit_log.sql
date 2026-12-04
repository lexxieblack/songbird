-- One append-only log for blackwall actions and owner moderation.
-- action is TEXT + CHECK: adding a new action is one line, not an ALTER TYPE.
-- metadata carries action-specific fields (message_id, punishment) and is read
-- whole, never queried by path, which is the correct use of JSONB here.
-- guild_id is SET NULL: losing the guild must not erase the audit trail.
CREATE TABLE audit_log (
    id         UUID NOT NULL,
    guild_id   BIGINT,
    actor_id   BIGINT,
    target_id  BIGINT,
    channel_id BIGINT,
    action     TEXT NOT NULL,
    metadata   JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT audit_log_pkey PRIMARY KEY (id),
    CONSTRAINT audit_log_guild_id_fkey
        FOREIGN KEY (guild_id) REFERENCES guild (guild_id) ON DELETE SET NULL,
    CONSTRAINT audit_log_action_check CHECK (action IN (
        'user_ban', 'user_unban',
        'guild_ban', 'guild_unban',
        'blackwall_log', 'blackwall_warn',
        'blackwall_kick', 'blackwall_ban'
    ))
);

-- Guild audit feed: WHERE guild_id = $1 AND action = $2 ORDER BY created_at DESC
CREATE INDEX audit_log_guild_action_idx
    ON audit_log (guild_id, action, created_at DESC);

-- "What happened to this user/guild?"
CREATE INDEX audit_log_target_idx ON audit_log (target_id, created_at DESC);
