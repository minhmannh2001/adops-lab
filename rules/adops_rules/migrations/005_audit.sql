-- Audit (#15): one row per status change of an action, written by the database itself, never changed.
-- Whoever moves an action sets actions.actor in the same UPDATE; the trigger copies it.
ALTER TABLE actions ADD COLUMN actor text;  -- rule:<id> | rule | operator | executor:<worker> | reconcile

CREATE TABLE audit (
    id           bigserial PRIMARY KEY,
    action_id    bigint NOT NULL REFERENCES actions (id),
    at           timestamptz NOT NULL DEFAULT now(),
    actor        text,
    from_status  text,                      -- NULL when the action was created
    to_status    text NOT NULL,
    before_value text,
    after_value  text,
    detail       text                       -- error, or the guardrail's reason
);
CREATE INDEX audit_action ON audit (action_id, id);

CREATE FUNCTION audit_action_status() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE' AND OLD.status = NEW.status THEN
        RETURN NULL;
    END IF;
    INSERT INTO audit (action_id, actor, from_status, to_status, before_value, after_value, detail)
    VALUES (NEW.id, NEW.actor, CASE WHEN TG_OP = 'UPDATE' THEN OLD.status END, NEW.status,
            NEW.before_value, NEW.after_value, coalesce(NEW.error, NEW.guardrail ->> 'reason'));
    RETURN NULL;
END $$;
-- Every path that moves an action (API, DAG, executor, reconcile, a manual psql UPDATE) is audited.
CREATE TRIGGER actions_audit AFTER INSERT OR UPDATE OF status ON actions
    FOR EACH ROW EXECUTE FUNCTION audit_action_status();

CREATE FUNCTION audit_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit is append-only: % is not allowed', TG_OP;
END $$;
CREATE TRIGGER audit_no_change BEFORE UPDATE OR DELETE ON audit
    FOR EACH ROW EXECUTE FUNCTION audit_append_only();
CREATE TRIGGER audit_no_truncate BEFORE TRUNCATE ON audit
    FOR EACH STATEMENT EXECUTE FUNCTION audit_append_only();
