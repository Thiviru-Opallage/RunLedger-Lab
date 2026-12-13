from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .inventory import Inventory, Summary, parse_inventory


@dataclass(frozen=True)
class Claim:
    job_id: int
    token: UUID
    expires_at: datetime
    inventory: Inventory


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

    def enqueue(self, inventory: Inventory) -> int:
        with psycopg.connect(self.dsn) as conn:
            row = conn.execute(
                "INSERT INTO jobs (inventory) VALUES (%s) RETURNING id",
                (Jsonb(parse_inventory(inventory)),),
            ).fetchone()
            assert row is not None
            return row[0]

    def claim(self) -> Claim | None:
        now = self._now()
        token = uuid4()
        with psycopg.connect(self.dsn) as conn:
            row = conn.execute("""
                WITH candidate AS (
                    SELECT id
                    FROM jobs
                    WHERE state IN ('queued', 'running')
                      AND (state = 'queued' OR claim_expires_at <=
                           COALESCE(%s::timestamptz, statement_timestamp()))
                    ORDER BY id
                    LIMIT 1
                    FOR UPDATE SKIP LOCKED
                )
                UPDATE jobs AS job
                SET state = 'running', claim_token = %s,
                    claim_expires_at = COALESCE(%s::timestamptz, clock_timestamp()) + %s
                FROM candidate
                WHERE job.id = candidate.id
                RETURNING job.id, job.claim_expires_at, job.inventory
            """, (now, token, now, self.lease)).fetchone()
            if row is None:
                return None
            return Claim(row[0], token, row[1], row[2])

    def status(self, job_id: int | None = None) -> list[dict]:
        with psycopg.connect(self.dsn, row_factory=dict_row) as conn:
            return conn.execute("""
                SELECT job.id, job.state, job.created_at, job.claim_expires_at,
                       job.completed_at, report.contents AS report
                FROM jobs AS job
                LEFT JOIN reports AS report ON report.job_id = job.id
                WHERE (%s::bigint IS NULL OR job.id = %s)
                ORDER BY job.id
            """, (job_id, job_id)).fetchall()

    def complete(
        self,
        claim: Claim,
        summary: Summary,
        *,
        after_report_write: Callable[[], None] | None = None,
    ) -> bool:
        with psycopg.connect(self.dsn) as conn:
            # Hold the row lock from ownership verification through commit.
            owner = conn.execute("""
                SELECT claim_expires_at
                FROM jobs
                WHERE id = %s AND state = 'running' AND claim_token = %s
                FOR UPDATE
            """, (claim.job_id, claim.token)).fetchone()
            if owner is None:
                return False

            # Read the clock after any wait for the row lock.
            current_time = conn.execute(
                "SELECT COALESCE(%s::timestamptz, clock_timestamp())", (self._now(),),
            ).fetchone()
            assert current_time is not None
            if owner[0] <= current_time[0]:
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
                    completed_at = COALESCE(%s::timestamptz, clock_timestamp())
                WHERE id = %s
            """, (self._now(), claim.job_id))
            return True
