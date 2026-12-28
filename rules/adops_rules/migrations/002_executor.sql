-- Executor bookkeeping (#12): who holds an action, until when, and the trace it continues.
ALTER TABLE actions
    ADD COLUMN traceparent text,            -- W3C trace context of the Approve request
    ADD COLUMN claimed_by  text,
    ADD COLUMN lease_until timestamptz,     -- EXECUTING past this may be claimed again (#14)
    ADD COLUMN attempts    int NOT NULL DEFAULT 0,
    ADD COLUMN error       text,
    ADD COLUMN executed_at timestamptz;
