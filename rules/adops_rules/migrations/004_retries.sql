-- Executor failures (#14): when a retried action may run again, and when it was approved (latency metric).
ALTER TABLE actions
    ADD COLUMN retry_at    timestamptz,   -- APPROVED after a temporary error: not claimed before this
    ADD COLUMN approved_at timestamptz;
