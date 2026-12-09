-- Per-guild and per-user game preferences. last_posted_on (used by the daily
-- transmission) is a date, not an in-memory flag, so posting survives restarts.
CREATE TABLE guild_games_settings (
    guild_id         BIGINT PRIMARY KEY REFERENCES guild (guild_id) ON DELETE CASCADE,
    enabled          BOOLEAN NOT NULL DEFAULT TRUE,
    daily_channel_id BIGINT,
    last_posted_on   DATE,
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE user_games_settings (
    user_id    BIGINT PRIMARY KEY REFERENCES bot_user (user_id) ON DELETE CASCADE,
    nudges     BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TRIGGER guild_games_settings_set_updated_at
BEFORE UPDATE ON guild_games_settings
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER user_games_settings_set_updated_at
BEFORE UPDATE ON user_games_settings
FOR EACH ROW EXECUTE FUNCTION set_updated_at();
