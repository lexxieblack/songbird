-- Per-user settings. One row per user, created lazily on first /user-settings use.
-- Deleting the bot_user row erases the settings with it.
CREATE TABLE user_settings (
    user_id             BIGINT NOT NULL,
    chat_ephemeral      BOOLEAN NOT NULL DEFAULT TRUE,
    chat_search_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    memory_enabled      BOOLEAN NOT NULL DEFAULT TRUE,
    chat_hint_seen      BOOLEAN NOT NULL DEFAULT FALSE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT user_settings_pkey PRIMARY KEY (user_id),
    CONSTRAINT user_settings_user_id_fkey
        FOREIGN KEY (user_id) REFERENCES bot_user (user_id) ON DELETE CASCADE
);

CREATE TRIGGER user_settings_set_updated_at
BEFORE UPDATE ON user_settings
FOR EACH ROW EXECUTE FUNCTION set_updated_at();
