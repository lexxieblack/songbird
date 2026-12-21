-- Pointer from a user to their current feedback thread.
-- Upsert ON CONFLICT (user_id) DO UPDATE so a new thread replaces the pointer
-- instead of failing with "already exists" (current schema's PK does not allow it).
CREATE TABLE feedback_thread (
    user_id    BIGINT NOT NULL,
    thread_id  BIGINT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT feedback_thread_pkey PRIMARY KEY (user_id),
    CONSTRAINT feedback_thread_thread_id_key UNIQUE (thread_id),
    CONSTRAINT feedback_thread_user_id_fkey
        FOREIGN KEY (user_id) REFERENCES bot_user (user_id) ON DELETE CASCADE
);
