-- Registry of every user the bot has seen, mirroring `guild`.
-- Named bot_user because `user` is a SQL keyword / current-role function.
-- Insert on first sight; never delete on idle (there is no "left" event for a user).
-- Deleting a row is the erasure path: settings, memories, the user conversation,
-- and authored messages all cascade from here.
CREATE TABLE bot_user (
    user_id       BIGINT NOT NULL,
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at  TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT bot_user_pkey PRIMARY KEY (user_id)
);

-- "Who has been active recently?" for cleanup and support.
CREATE INDEX bot_user_last_seen_at_idx ON bot_user (last_seen_at);
