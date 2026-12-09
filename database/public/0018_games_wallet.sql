-- One global wallet per user. balance >= 0 is the invariant that protects the
-- wallet from every bug not written yet; every mutation also writes a ledger row
-- with balance_after, so drift is auditable by replaying the ledger.
CREATE TABLE game_wallet (
    user_id         BIGINT PRIMARY KEY REFERENCES bot_user (user_id) ON DELETE CASCADE,
    balance         BIGINT NOT NULL DEFAULT 0 CHECK (balance >= 0),
    lifetime_earned BIGINT NOT NULL DEFAULT 0,
    last_claim_on   DATE,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE game_ledger (
    entry_id      UUID PRIMARY KEY,
    user_id       BIGINT NOT NULL REFERENCES bot_user (user_id) ON DELETE CASCADE,
    delta         BIGINT NOT NULL,
    reason        TEXT NOT NULL,
    game_id       UUID REFERENCES game (game_id) ON DELETE SET NULL,
    balance_after BIGINT NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX game_ledger_user_idx    ON game_ledger (user_id, created_at DESC);
CREATE INDEX game_ledger_created_idx ON game_ledger (created_at);

CREATE TRIGGER game_wallet_set_updated_at
BEFORE UPDATE ON game_wallet
FOR EACH ROW EXECUTE FUNCTION set_updated_at();
