-- Game lifecycle. One row per lobby or match; per-seat truth lives in
-- game_player.outcome and status says how the game ended. state is the one
-- engine-owned JSONB blob: thirteen game engines share this table. excluded_ids
-- is the lobby kick list, so it expires with the row.
--
-- guild_id IS NULL means a DM match. It counts on the global leaderboard only,
-- which is a product decision and the schema makes the other reading impossible.
CREATE TABLE game (
    game_id        UUID NOT NULL,
    kind           TEXT NOT NULL,
    guild_id       BIGINT,
    channel_id     BIGINT,
    message_id     BIGINT,
    host_id        BIGINT,
    invitee_id     BIGINT,
    excluded_ids   JSONB NOT NULL DEFAULT '[]'::jsonb,
    capacity       SMALLINT NOT NULL DEFAULT 2,
    bet            BIGINT NOT NULL DEFAULT 0,
    status         TEXT NOT NULL DEFAULT 'lobby',
    state          JSONB NOT NULL DEFAULT '{}'::jsonb,
    state_version  INT NOT NULL DEFAULT 0,
    schema_version INT NOT NULL DEFAULT 1,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at     TIMESTAMPTZ NOT NULL,

    CONSTRAINT game_pkey PRIMARY KEY (game_id),
    CONSTRAINT game_guild_id_fkey
        FOREIGN KEY (guild_id) REFERENCES guild (guild_id) ON DELETE CASCADE,
    CONSTRAINT game_host_id_fkey
        FOREIGN KEY (host_id) REFERENCES bot_user (user_id) ON DELETE SET NULL,
    CONSTRAINT game_invitee_id_fkey
        FOREIGN KEY (invitee_id) REFERENCES bot_user (user_id) ON DELETE SET NULL,
    CONSTRAINT game_capacity_check CHECK (capacity >= 1),
    CONSTRAINT game_bet_check CHECK (bet >= 0),
    CONSTRAINT game_state_version_check CHECK (state_version >= 0),
    CONSTRAINT game_schema_version_check CHECK (schema_version >= 1),
    CONSTRAINT game_status_check
        CHECK (status IN ('lobby', 'active', 'finished', 'abandoned', 'expired'))
);

-- Per-seat truth. stake records what the seat actually escrowed, so a doubled
-- blackjack hand and a PvP seat are both refunded exactly. rating_before/after
-- is the primary-scope ELO snapshot for a rated match.
CREATE TABLE game_player (
    game_id       UUID NOT NULL,
    user_id       BIGINT NOT NULL,
    seat          SMALLINT NOT NULL,
    outcome       TEXT,
    stake         BIGINT NOT NULL DEFAULT 0,
    rating_before INT,
    rating_after  INT,

    CONSTRAINT game_player_pkey PRIMARY KEY (game_id, user_id),
    CONSTRAINT game_player_game_id_fkey
        FOREIGN KEY (game_id) REFERENCES game (game_id) ON DELETE CASCADE,
    CONSTRAINT game_player_user_id_fkey
        FOREIGN KEY (user_id) REFERENCES bot_user (user_id) ON DELETE CASCADE,
    CONSTRAINT game_player_game_id_seat_key UNIQUE (game_id, seat),
    CONSTRAINT game_player_seat_check CHECK (seat >= 0),
    CONSTRAINT game_player_outcome_check
        CHECK (outcome IN ('win', 'loss', 'draw', 'forfeit')),
    CONSTRAINT game_player_stake_check CHECK (stake >= 0)
);

-- Extra board locations, one row per seat: DM matches edit one message per
-- player, and a restored view needs the channel as well as the message id.
-- The public channel board stays on game.message_id.
CREATE TABLE game_message (
    game_id    UUID NOT NULL,
    seat       SMALLINT NOT NULL,
    channel_id BIGINT NOT NULL,
    message_id BIGINT NOT NULL,

    CONSTRAINT game_message_pkey PRIMARY KEY (game_id, seat),
    CONSTRAINT game_message_game_id_fkey
        FOREIGN KEY (game_id) REFERENCES game (game_id) ON DELETE CASCADE,
    CONSTRAINT game_message_seat_check CHECK (seat >= 0)
);

-- Per-game record, globally and per guild. Independent of game rows so a
-- 90-day match prune does not erase a player's lifetime stats.
CREATE TABLE game_stats (
    stat_id    UUID NOT NULL,
    user_id    BIGINT NOT NULL,
    kind       TEXT NOT NULL,
    guild_id   BIGINT,
    wins       INT NOT NULL DEFAULT 0,
    losses     INT NOT NULL DEFAULT 0,
    draws      INT NOT NULL DEFAULT 0,
    rating     INT NOT NULL DEFAULT 1000,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT game_stats_pkey PRIMARY KEY (stat_id),
    CONSTRAINT game_stats_user_id_fkey
        FOREIGN KEY (user_id) REFERENCES bot_user (user_id) ON DELETE CASCADE,
    CONSTRAINT game_stats_guild_id_fkey
        FOREIGN KEY (guild_id) REFERENCES guild (guild_id) ON DELETE CASCADE,
    CONSTRAINT game_stats_wins_check CHECK (wins >= 0),
    CONSTRAINT game_stats_losses_check CHECK (losses >= 0),
    CONSTRAINT game_stats_draws_check CHECK (draws >= 0),
    CONSTRAINT game_stats_rating_check CHECK (rating >= 0)
);

CREATE UNIQUE INDEX game_stats_guild_key_idx
    ON game_stats (user_id, kind, guild_id) WHERE guild_id IS NOT NULL;
CREATE UNIQUE INDEX game_stats_global_key_idx
    ON game_stats (user_id, kind) WHERE guild_id IS NULL;
CREATE INDEX game_status_expires_idx  ON game (status, expires_at);
CREATE INDEX game_channel_status_idx  ON game (channel_id, status) WHERE channel_id IS NOT NULL;
CREATE INDEX game_guild_idx           ON game (guild_id);
CREATE INDEX game_kind_updated_idx    ON game (kind, status, updated_at);
CREATE INDEX game_player_user_idx     ON game_player (user_id);

CREATE TRIGGER game_set_updated_at
BEFORE UPDATE ON game
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER game_stats_set_updated_at
BEFORE UPDATE ON game_stats
FOR EACH ROW EXECUTE FUNCTION set_updated_at();
