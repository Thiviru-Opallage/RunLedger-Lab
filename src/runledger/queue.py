import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .inventory import Inventory, Summary, parse_inventory

DEFAULT_MAX_ATTEMPTS = 5


@dataclass(frozen=True)
class Claim:
    job_id: int
    token: UUID
    expires_at: datetime
    inventory: Inventory
    attempt: int


class Queue:
    def __init__(
        self,
        dsn: str,
        *,
        lease: timedelta = timedelta(seconds=30),
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if lease <= timedelta(0):
            raise ValueError("lease must be positive")
        self.dsn = dsn
        self.lease = lease
        self.clock = clock

    def _now(self) -> datetime | None:
        return self.clock() if self.clock is not None else None

    def enqueue(
        self,
        inventory: object,
        *,
        idempotency_key: str | None = None,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    ) -> int:
        if type(max_attempts) is not int or not 1 <= max_attempts <= 25:
            raise ValueError("max attempts must be between 1 and 25")
        if idempotency_key is not None and not re.fullmatch(
            r"[A-Za-z0-9._:-]{1,128}", idempotency_key,
        ):
            raise ValueError("idempotency key must be 1–128 letters, digits, or . _ : -")

        normalized = parse_inventory(inventory)
        with psycopg.connect(self.dsn) as conn:
            row = conn.execute("""
                INSERT INTO jobs (inventory, idempotency_key, max_attempts)
                VALUES (%s, %s, %s)
                ON CONFLICT (idempotency_key) DO NOTHING
                RETURNING id
            """, (Jsonb(normalized), idempotency_key, max_attempts)).fetchone()
            if row is not None:
                return row[0]

            # The conflicting transaction is committed before this statement runs.
            existing = conn.execute("""
                SELECT id, inventory, max_attempts FROM jobs WHERE idempotency_key = %s
            """, (idempotency_key,)).fetchone()
            assert existing is not None
            if (existing[1], existing[2]) != (normalized, max_attempts):
                raise ValueError("idempotency key was already used for a different submission")
            return existing[0]

    def claim(self) -> Claim | None:
        now = self._now()
        token = uuid4()
        with psycopg.connect(self.dsn) as conn:
            conn.execute("""
                WITH expired AS (
                    SELECT id
                    FROM jobs
                    WHERE state = 'running' AND attempts = max_attempts
                      AND claim_expires_at <= COALESCE(%s::timestamptz, statement_timestamp())
                    ORDER BY claim_expires_at, id
                    LIMIT 100
                    FOR UPDATE SKIP LOCKED
                )
                UPDATE jobs AS job
                SET state = 'failed', claim_token = NULL, claim_expires_at = NULL,
                    failed_at = COALESCE(%s::timestamptz, statement_timestamp()),
                    last_error = 'lease_expired'
                FROM expired
                WHERE job.id = expired.id
            """, (now, now))
            row = conn.execute("""
                WITH candidate AS (
                    SELECT id
                    FROM jobs
                    WHERE state IN ('queued', 'running')
                      AND attempts < max_attempts
                      AND COALESCE(available_at, claim_expires_at, '-infinity'::timestamptz)
                          <= COALESCE(%s::timestamptz, statement_timestamp())
                    ORDER BY id
                    LIMIT 1
                    FOR UPDATE SKIP LOCKED
                )
                UPDATE jobs AS job
                SET state = 'running', claim_token = %s, available_at = NULL,
                    attempts = job.attempts + 1,
                    claim_expires_at = COALESCE(%s::timestamptz, clock_timestamp()) + %s
                FROM candidate
                WHERE job.id = candidate.id
                RETURNING job.id, job.claim_expires_at, job.inventory, job.attempts
            """, (now, token, now, self.lease)).fetchone()
            if row is None:
                return None
            return Claim(row[0], token, row[1], row[2], row[3])

    def status(
        self,
        job_id: int | None = None,
        *,
        state: str | None = None,
        after_id: int = 0,
        limit: int | None = None,
        before_id: int | None = None,
        newest_first: bool = False,
        search: str = "",
    ) -> list[dict]:
        order = "DESC" if newest_first else "ASC"
        with psycopg.connect(self.dsn, row_factory=dict_row) as conn:
            return conn.execute(f"""
                SELECT job.id, job.state, job.created_at, job.claim_expires_at,
                       job.completed_at, report.contents AS report, job.attempts,
                       job.max_attempts, job.available_at, job.failed_at, job.last_error,
                       job.inventory->>'warehouse' AS warehouse
                FROM jobs AS job
                LEFT JOIN reports AS report ON report.job_id = job.id
                WHERE (%s::bigint IS NULL OR job.id = %s) AND job.id > %s
                  AND (%s::text IS NULL OR job.state = %s)
                  AND (%s::bigint IS NULL OR job.id < %s)
                  AND (%s = '' OR job.id::text = %s
                       OR strpos(lower(job.inventory->>'warehouse'), lower(%s)) > 0)
                ORDER BY job.id {order}
                LIMIT %s
            """, (job_id, job_id, after_id, state, state, before_id, before_id,
                  search, search.removeprefix("#"), search, limit)).fetchall()

    def stats(self) -> dict:
        with psycopg.connect(self.dsn, row_factory=dict_row) as conn:
            counts = conn.execute("""
                WITH clock AS (SELECT COALESCE(%s::timestamptz, statement_timestamp()) AS instant)
                SELECT count(*) FILTER (WHERE state = 'queued') AS queued,
                       count(*) FILTER (WHERE state = 'queued' AND available_at > instant) AS delayed,
                       count(*) FILTER (WHERE state = 'running') AS running,
                       count(*) FILTER (
                           WHERE state = 'running' AND claim_expires_at <= instant
                       ) AS expired_claims,
                       count(*) FILTER (WHERE state = 'completed') AS completed,
                       count(*) FILTER (WHERE state = 'failed') AS failed
                FROM jobs CROSS JOIN clock
            """, (self._now(),)).fetchone()
            assert counts is not None
            return counts

    def _lock_owned_job(self, conn: psycopg.Connection, claim: Claim) -> datetime | None:
        # Hold the lock through the caller's final state transition.
        owner = conn.execute("""
            SELECT claim_expires_at
            FROM jobs
            WHERE id = %s AND state = 'running' AND claim_token = %s
            FOR UPDATE
        """, (claim.job_id, claim.token)).fetchone()
        if owner is None:
            return None

        # Read the clock after any wait for the row lock.
        current_time = conn.execute(
            "SELECT COALESCE(%s::timestamptz, clock_timestamp())", (self._now(),),
        ).fetchone()
        assert current_time is not None
        return current_time[0] if current_time[0] < owner[0] else None

    def complete(
        self,
        claim: Claim,
        summary: Summary,
        *,
        after_report_write: Callable[[], None] | None = None,
    ) -> bool:
        with psycopg.connect(self.dsn) as conn:
            if self._lock_owned_job(conn, claim) is None:
                return False

            conn.execute(
                "INSERT INTO reports (job_id, contents) VALUES (%s, %s)",
                (claim.job_id, Jsonb(summary)),
            )
            if after_report_write is not None:
                after_report_write()

            conn.execute("""
                UPDATE jobs
                SET state = 'completed', claim_token = NULL, claim_expires_at = NULL,
                    completed_at = COALESCE(%s::timestamptz, clock_timestamp()),
                    last_error = NULL
                WHERE id = %s
            """, (self._now(), claim.job_id))
            return True

    def fail(self, claim: Claim, error_code: str, *, retryable: bool) -> str | None:
        with psycopg.connect(self.dsn) as conn:
            now = self._lock_owned_job(conn, claim)
            if now is None:
                return None

            retry_delay = timedelta(seconds=min(5 * 2 ** (claim.attempt - 1), 300))
            result = conn.execute("""
                UPDATE jobs
                SET state = CASE WHEN %s AND attempts < max_attempts THEN 'queued' ELSE 'failed' END,
                    available_at = CASE WHEN %s AND attempts < max_attempts THEN %s::timestamptz END,
                    failed_at = CASE WHEN NOT %s OR attempts = max_attempts THEN %s::timestamptz END,
                    claim_token = NULL, claim_expires_at = NULL, last_error = %s
                WHERE id = %s
                RETURNING state
            """, (retryable, retryable, now + retry_delay, retryable, now,
                  error_code, claim.job_id)).fetchone()
            assert result is not None
            return result[0]
