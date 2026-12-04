-- Honeypot configuration, one row per guild.
-- punishment is TEXT + CHECK instead of an enum type: adding a value is a
-- one-line constraint change, and removing one is possible at all.
-- There is no banned_count column: count blackwall punishments from audit_log
-- instead, so the number cannot drift from the actions it describes.
CREATE TABLE blackwall (
    guild_id          BIGINT NOT NULL,
    channel_id        BIGINT,
    log_channel_id    BIGINT,
    whitelisted_roles BIGINT[] NOT NULL DEFAULT '{}',
    punishment        TEXT NOT NULL DEFAULT 'ban',
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT blackwall_pkey PRIMARY KEY (guild_id),
    CONSTRAINT blackwall_guild_id_fkey
        FOREIGN KEY (guild_id) REFERENCES guild (guild_id) ON DELETE CASCADE,
    CONSTRAINT blackwall_punishment_check
        CHECK (punishment IN ('log', 'warn', 'kick', 'ban'))
);

CREATE TRIGGER blackwall_set_updated_at
BEFORE UPDATE ON blackwall
FOR EACH ROW EXECUTE FUNCTION set_updated_at();
