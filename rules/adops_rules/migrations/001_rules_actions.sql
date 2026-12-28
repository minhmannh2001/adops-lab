-- Rules and the actions (proposals) they produce. Later migrations add executor columns (#12).
CREATE TABLE rules (
    id         bigserial PRIMARY KEY,
    spec       jsonb NOT NULL,              -- validated Rule fields except id
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE actions (
    id              bigserial PRIMARY KEY,
    idempotency_key text NOT NULL UNIQUE,   -- rule:platform:ad:window_end; a re-run cannot duplicate
    rule_id         bigint NOT NULL REFERENCES rules (id),
    platform        text NOT NULL,
    account_id      text NOT NULL,
    ad_id           text NOT NULL,
    action          text NOT NULL,
    before_value    text NOT NULL,
    after_value     text NOT NULL,
    reason          jsonb NOT NULL,
    status          text NOT NULL CHECK (status IN ('PROPOSED', 'DRY_RUN', 'APPROVED', 'REJECTED', 'EXECUTING',
                                                    'DONE', 'BLOCKED', 'FAILED', 'UNKNOWN')),
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX actions_status ON actions (status);
