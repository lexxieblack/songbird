-- Registry of every guild the bot has seen. One row never deleted on leave;
-- left_at records the lifecycle so settings survive a rejoin.
-- No name column: Discord is the source of truth, cached names go stale.
CREATE TABLE guild (
    guild_id   BIGINT NOT NULL,
    joined_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    left_at    TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT guild_pkey PRIMARY KEY (guild_id)
);

-- "Which guilds has the bot left?" for reconciliation and cleanup.
CREATE INDEX guild_left_at_idx ON guild (left_at);

CREATE TRIGGER guild_set_updated_at
BEFORE UPDATE ON guild
FOR EACH ROW EXECUTE FUNCTION set_updated_at();
