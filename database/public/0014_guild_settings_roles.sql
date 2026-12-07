-- Roles granted automatically to humans who join the guild. Rows are created
-- lazily on first /server-settings use; an empty array means auto-roles are off.
CREATE TABLE guild_settings_roles (
    guild_id           BIGINT NOT NULL,
    auto_role_ids      BIGINT[] NOT NULL DEFAULT '{}',
    keep_roles_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT guild_settings_roles_pkey PRIMARY KEY (guild_id),
    CONSTRAINT guild_settings_roles_guild_id_fkey
        FOREIGN KEY (guild_id) REFERENCES guild (guild_id) ON DELETE CASCADE
);

CREATE TRIGGER guild_settings_roles_set_updated_at
BEFORE UPDATE ON guild_settings_roles
FOR EACH ROW EXECUTE FUNCTION set_updated_at();
