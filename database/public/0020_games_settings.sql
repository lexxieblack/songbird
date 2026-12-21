-- Per-guild and per-user game preferences. last_posted_on (used by the daily
-- transmission) is a date, not an in-memory flag, so posting survives restarts.
CREATE TABLE guild_games_settings (
    guild_id         BIGINT NOT NULL,
    enabled          BOOLEAN NOT NULL DEFAULT TRUE,
    daily_channel_id BIGINT,
    last_posted_on   DATE,
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT guild_games_settings_pkey PRIMARY KEY (guild_id),
    CONSTRAINT guild_games_settings_guild_id_fkey
        FOREIGN KEY (guild_id) REFERENCES guild (guild_id) ON DELETE CASCADE
);

CREATE TABLE user_games_settings (
    user_id    BIGINT NOT NULL,
    nudges     BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT user_games_settings_pkey PRIMARY KEY (user_id),
    CONSTRAINT user_games_settings_user_id_fkey
        FOREIGN KEY (user_id) REFERENCES bot_user (user_id) ON DELETE CASCADE
);

CREATE TRIGGER guild_games_settings_set_updated_at
BEFORE UPDATE ON guild_games_settings
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER user_games_settings_set_updated_at
BEFORE UPDATE ON user_games_settings
FOR EACH ROW EXECUTE FUNCTION set_updated_at();
