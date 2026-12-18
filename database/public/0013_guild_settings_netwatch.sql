-- Per-guild NetWatch log channels. NULL means that event type is not logged.
CREATE TABLE guild_settings_netwatch (
    guild_id                        BIGINT NOT NULL,
    member_log_channel_id           BIGINT,
    message_log_channel_id          BIGINT,
    voice_log_channel_id            BIGINT,
    message_log_ignored_channel_ids BIGINT[] NOT NULL DEFAULT '{}',
    voice_log_ignored_channel_ids   BIGINT[] NOT NULL DEFAULT '{}',
    created_at                      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at                      TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT guild_settings_netwatch_pkey PRIMARY KEY (guild_id),
    CONSTRAINT guild_settings_netwatch_guild_id_fkey
        FOREIGN KEY (guild_id) REFERENCES guild (guild_id) ON DELETE CASCADE
);

CREATE TRIGGER guild_settings_netwatch_set_updated_at
BEFORE UPDATE ON guild_settings_netwatch
FOR EACH ROW EXECUTE FUNCTION set_updated_at();
