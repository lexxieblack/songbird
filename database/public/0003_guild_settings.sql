-- Cross-cutting per-guild settings only. Do not add a JSONB catch-all; add a
-- typed column when a real setting exists. Feature settings get their own table.
CREATE TABLE guild_settings (
    guild_id       BIGINT NOT NULL,
    locale         TEXT NOT NULL DEFAULT 'en',
    timezone       TEXT NOT NULL DEFAULT 'UTC',
    log_channel_id BIGINT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT guild_settings_pkey PRIMARY KEY (guild_id),
    CONSTRAINT guild_settings_guild_id_fkey
        FOREIGN KEY (guild_id) REFERENCES guild (guild_id) ON DELETE CASCADE
);

CREATE TRIGGER guild_settings_set_updated_at
BEFORE UPDATE ON guild_settings
FOR EACH ROW EXECUTE FUNCTION set_updated_at();
