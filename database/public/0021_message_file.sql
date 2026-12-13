-- Text files the model attached to one of its replies. The caption stays in
-- message.content; the body lives here so history can replay a preview without
-- loading the whole file, and so /export can include it.
-- Deleting the message (erasure, guild ban, conversation delete, retention trim)
-- deletes its files with it.
CREATE TABLE message_file (
    id         UUID NOT NULL,
    message_id UUID NOT NULL,
    filename   TEXT NOT NULL,
    content    TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT message_file_pkey PRIMARY KEY (id),
    CONSTRAINT message_file_message_id_fkey
        FOREIGN KEY (message_id) REFERENCES message (id) ON DELETE CASCADE,
    CONSTRAINT message_file_filename_check CHECK (filename <> ''),
    CONSTRAINT message_file_content_check CHECK (content <> ''),
    CONSTRAINT message_file_size_check CHECK (size_bytes > 0)
);

-- One filename per message; the toolset deduplicates before saving.
CREATE UNIQUE INDEX message_file_message_name_idx ON message_file (message_id, filename);

-- "Which files belong to these history rows?"
CREATE INDEX message_file_message_idx ON message_file (message_id);
