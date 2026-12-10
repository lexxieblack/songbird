-- One global wallet per user. balance >= 0 is the invariant that protects the
-- wallet from every bug not written yet; every mutation also writes a ledger row
-- with balance_after, so drift is auditable by replaying the ledger.
CREATE TABLE game_wallet (
    user_id         BIGINT NOT NULL,
    balance         BIGINT NOT NULL DEFAULT 0,
    lifetime_earned BIGINT NOT NULL DEFAULT 0,
    last_claim_on   DATE,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT game_wallet_pkey PRIMARY KEY (user_id),
    CONSTRAINT game_wallet_user_id_fkey
        FOREIGN KEY (user_id) REFERENCES bot_user (user_id) ON DELETE CASCADE,
    CONSTRAINT game_wallet_balance_check CHECK (balance >= 0),
    CONSTRAINT game_wallet_lifetime_earned_check CHECK (lifetime_earned >= 0)
);

-- Append-only money trail. reason is TEXT + CHECK rather than an enum type:
-- adding a reason is one line, and removing one stays possible.
CREATE TABLE game_ledger (
    entry_id      UUID NOT NULL,
    user_id       BIGINT NOT NULL,
    delta         BIGINT NOT NULL,
    reason        TEXT NOT NULL,
    game_id       UUID,
    balance_after BIGINT NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT game_ledger_pkey PRIMARY KEY (entry_id),
    CONSTRAINT game_ledger_user_id_fkey
        FOREIGN KEY (user_id) REFERENCES bot_user (user_id) ON DELETE CASCADE,
    CONSTRAINT game_ledger_game_id_fkey
        FOREIGN KEY (game_id) REFERENCES game (game_id) ON DELETE SET NULL,
    CONSTRAINT game_ledger_balance_after_check CHECK (balance_after >= 0),
    CONSTRAINT game_ledger_reason_check CHECK (reason IN (
        'starting_grant', 'claim',
        'bet_escrow', 'bet_refund',
        'game_payout', 'game_settlement',
        'daily_streak'
    ))
);

CREATE INDEX game_ledger_user_idx    ON game_ledger (user_id, created_at DESC);
CREATE INDEX game_ledger_created_idx ON game_ledger (created_at);

CREATE TRIGGER game_wallet_set_updated_at
BEFORE UPDATE ON game_wallet
FOR EACH ROW EXECUTE FUNCTION set_updated_at();
