-- The daily transmission. daily_result pins the answer actually served for a
-- date, so changing the word list never rewrites a day someone already played.
-- daily_play holds one row per user per UTC day; colours are derived, never stored.
CREATE TABLE daily_result (
    puzzle_date DATE NOT NULL,
    answer      TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT daily_result_pkey PRIMARY KEY (puzzle_date),
    CONSTRAINT daily_result_answer_check CHECK (char_length(answer) = 5)
);

CREATE TABLE daily_play (
    user_id      BIGINT NOT NULL,
    puzzle_date  DATE NOT NULL,
    guesses      JSONB NOT NULL DEFAULT '[]'::jsonb,
    solved       BOOLEAN NOT NULL DEFAULT FALSE,
    finished_at  TIMESTAMPTZ,
    streak_after INT NOT NULL DEFAULT 0,

    CONSTRAINT daily_play_pkey PRIMARY KEY (user_id, puzzle_date),
    CONSTRAINT daily_play_user_id_fkey
        FOREIGN KEY (user_id) REFERENCES bot_user (user_id) ON DELETE CASCADE,
    CONSTRAINT daily_play_guesses_check CHECK (jsonb_typeof(guesses) = 'array'),
    CONSTRAINT daily_play_streak_after_check CHECK (streak_after >= 0),
    -- A solve always finishes the row; a failed row still gets finished_at.
    CONSTRAINT daily_play_finished_check CHECK (NOT solved OR finished_at IS NOT NULL)
);

CREATE INDEX daily_play_date_idx ON daily_play (puzzle_date, solved);
