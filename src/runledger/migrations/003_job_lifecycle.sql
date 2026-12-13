ALTER TABLE jobs
    DROP CONSTRAINT jobs_state_check,
    ADD CONSTRAINT jobs_state_check
        CHECK (state IN ('queued', 'running', 'completed', 'failed')),
    ADD COLUMN attempts integer NOT NULL DEFAULT 0,
    ADD COLUMN max_attempts integer NOT NULL DEFAULT 5,
    ADD COLUMN available_at timestamptz,
    ADD COLUMN failed_at timestamptz,
    ADD COLUMN last_error text,
    ADD COLUMN idempotency_key varchar(128) UNIQUE,
    ADD CHECK (max_attempts BETWEEN 1 AND 25 AND attempts BETWEEN 0 AND max_attempts),
    ADD CHECK ((state = 'failed') = (failed_at IS NOT NULL)),
    ADD CHECK (state <> 'failed' OR last_error IS NOT NULL),
    ADD CHECK (state = 'queued' OR available_at IS NULL);

UPDATE jobs SET attempts = 1 WHERE state IN ('running', 'completed');

CREATE INDEX jobs_expiring_claims ON jobs (claim_expires_at, id)
    WHERE state = 'running';
