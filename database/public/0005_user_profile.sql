-- The freeform memory the model references (formerly chat.user_info).
-- One row per user; no surrogate key, no redundant index on the PK.
-- Deleting the bot_user row erases the profile with it.
CREATE TABLE user_profile (
    user_id    BIGINT NOT NULL,
    memory     TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT user_profile_pkey PRIMARY KEY (user_id),
    CONSTRAINT user_profile_user_id_fkey
        FOREIGN KEY (user_id) REFERENCES bot_user (user_id) ON DELETE CASCADE
);

CREATE TRIGGER user_profile_set_updated_at
BEFORE UPDATE ON user_profile
FOR EACH ROW EXECUTE FUNCTION set_updated_at();
