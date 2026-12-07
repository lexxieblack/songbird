-- One row per remembered fact. The model saves and updates rows by id; the user
-- edits and deletes them through /user-settings. Deleting bot_user erases them.
CREATE TABLE user_memory (
    id         BIGINT GENERATED ALWAYS AS IDENTITY,
    user_id    BIGINT NOT NULL,
    content    TEXT NOT NULL,
    source     TEXT NOT NULL DEFAULT 'model',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT user_memory_pkey PRIMARY KEY (id),
    CONSTRAINT user_memory_user_id_fkey
        FOREIGN KEY (user_id) REFERENCES bot_user (user_id) ON DELETE CASCADE,
    CONSTRAINT user_memory_content_check
        CHECK (char_length(content) BETWEEN 1 AND 300),
    CONSTRAINT user_memory_source_check
        CHECK (source IN ('model', 'user'))
);

-- Exact duplicates are rejected; the model is told to update instead of adding.
CREATE UNIQUE INDEX user_memory_content_key_idx ON user_memory (user_id, lower(content));

-- Listing and prompt injection are newest first.
CREATE INDEX user_memory_user_idx ON user_memory (user_id, id DESC);

CREATE TRIGGER user_memory_set_updated_at
BEFORE UPDATE ON user_memory
FOR EACH ROW EXECUTE FUNCTION set_updated_at();
