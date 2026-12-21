-- Roles captured when a member leaves, restored if they rejoin within the
-- retention window. Keyed by guild and user; role IDs are filtered on restore.
CREATE TABLE guild_member_roles (
    guild_id BIGINT NOT NULL,
    user_id  BIGINT NOT NULL,
    role_ids BIGINT[] NOT NULL DEFAULT '{}',
    left_at  TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT guild_member_roles_pkey PRIMARY KEY (guild_id, user_id),
    CONSTRAINT guild_member_roles_guild_id_fkey
        FOREIGN KEY (guild_id) REFERENCES guild (guild_id) ON DELETE CASCADE
);

CREATE INDEX guild_member_roles_left_at_idx ON guild_member_roles (left_at);
