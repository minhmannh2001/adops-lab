-- Guardrail (#13): the kill switch, and what the guardrail decided for each executed action.
CREATE TABLE system_flags (
    name       text PRIMARY KEY,
    value      boolean NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO system_flags (name, value) VALUES ('kill_switch', false);

ALTER TABLE actions ADD COLUMN guardrail jsonb;  -- {verdict, reason, requested}
