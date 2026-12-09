-- Game lifecycle. One row per lobby or match; per-seat truth lives in
-- game_player.outcome and status says how the game ended. The state column is
-- the one deliberate JSONB exception: thirteen game engines share this table.
--
-- guild_id IS NULL means a DM match. It counts on the global leaderboard only,
-- which is a product decision and the schema makes the other reading impossible.
CREATE TABLE game (
    game_id        UUID PRIMARY KEY,
    kind           TEXT NOT NULL,
    guild_id       BIGINT REFERENCES guild (guild_id) ON DELETE CASCADE,
    channel_id     BIGINT,
    message_id     BIGINT,
    host_id        BIGINT REFERENCES bot_user (user_id) ON DELETE SET NULL,
    invitee_id     BIGINT REFERENCES bot_user (user_id) ON DELETE SET NULL,
    capacity       SMALLINT NOT NULL DEFAULT 2 CHECK (capacity >= 1),
    bet            BIGINT NOT NULL DEFAULT 0 CHECK (bet >= 0),
    status         TEXT NOT NULL DEFAULT 'lobby'
                   CHECK (status IN ('lobby', 'active', 'finished', 'abandoned', 'expired')),
    state          JSONB NOT NULL DEFAULT '{}'::jsonb,
    state_version  INT NOT NULL DEFAULT 0,
    schema_version INT NOT NULL DEFAULT 1,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at     TIMESTAMPTZ NOT NULL
);

CREATE TABLE game_player (
    game_id       UUID NOT NULL REFERENCES game (game_id) ON DELETE CASCADE,
    user_id       BIGINT NOT NULL REFERENCES bot_user (user_id) ON DELETE CASCADE,
    seat          SMALLINT NOT NULL,
    outcome       TEXT CHECK (outcome IN ('win', 'loss', 'draw', 'forfeit')),
    stake         BIGINT NOT NULL DEFAULT 0 CHECK (stake >= 0),
    rating_before INT,
    rating_after  INT,
    PRIMARY KEY (game_id, user_id),
    CONSTRAINT game_player_seat_uk UNIQUE (game_id, seat)
);

-- Extra board locations, one row per seat: DM matches edit one message per
-- player, and a restored view needs the channel as well as the message id.
-- The public channel board stays on game.message_id.
CREATE TABLE game_message (
    game_id    UUID NOT NULL REFERENCES game (game_id) ON DELETE CASCADE,
    seat       SMALLINT NOT NULL,
    channel_id BIGINT NOT NULL,
    message_id BIGINT NOT NULL,
    PRIMARY KEY (game_id, seat)
);

CREATE TABLE game_stats (
    stat_id    UUID PRIMARY KEY,
    user_id    BIGINT NOT NULL REFERENCES bot_user (user_id) ON DELETE CASCADE,
    kind       TEXT NOT NULL,
    guild_id   BIGINT REFERENCES guild (guild_id) ON DELETE CASCADE,
    wins       INT NOT NULL DEFAULT 0,
    losses     INT NOT NULL DEFAULT 0,
    draws      INT NOT NULL DEFAULT 0,
    rating     INT NOT NULL DEFAULT 1000,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX game_stats_guild_uk  ON game_stats (user_id, kind, guild_id) WHERE guild_id IS NOT NULL;
CREATE UNIQUE INDEX game_stats_global_uk ON game_stats (user_id, kind)           WHERE guild_id IS NULL;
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
