-- Per-guild AI chat toggles. Rows are created lazily on first /server-settings
-- use; an absent row means both toggles are on.
CREATE TABLE guild_settings_ai (
    guild_id        BIGINT NOT NULL,
    mention_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    reply_enabled   BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT guild_settings_ai_pkey PRIMARY KEY (guild_id),
    CONSTRAINT guild_settings_ai_guild_id_fkey
        FOREIGN KEY (guild_id) REFERENCES guild (guild_id) ON DELETE CASCADE
);

CREATE TRIGGER guild_settings_ai_set_updated_at
BEFORE UPDATE ON guild_settings_ai
FOR EACH ROW EXECUTE FUNCTION set_updated_at();
