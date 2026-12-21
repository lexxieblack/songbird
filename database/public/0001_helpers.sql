-- Shared trigger function: keep updated_at honest for raw SQL and every writer,
-- not only the ORM. Attach to any table with an updated_at column.
CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$;
