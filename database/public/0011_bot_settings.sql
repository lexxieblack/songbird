-- Bot-wide runtime settings. One row, edited by the owner through /bot-settings.
-- status is the availability dot; activity is the custom status text.
CREATE TABLE bot_settings (
    id         SMALLINT NOT NULL DEFAULT 1,
    status     TEXT NOT NULL DEFAULT 'online',
    activity   TEXT DEFAULT 'Hello World',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT bot_settings_pkey PRIMARY KEY (id),
    CONSTRAINT bot_settings_singleton_check CHECK (id = 1),
    CONSTRAINT bot_settings_status_check CHECK (status IN ('online', 'idle', 'dnd', 'invisible')),
    CONSTRAINT bot_settings_activity_check CHECK (activity IS NULL OR char_length(activity) BETWEEN 1 AND 128)
);

CREATE TRIGGER bot_settings_set_updated_at
BEFORE UPDATE ON bot_settings
FOR EACH ROW EXECUTE FUNCTION set_updated_at();
