import psycopg
import pytest
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from runledger.db import migrate
from runledger.inventory import DEMO_INVENTORY, summarize
from runledger.queue import Queue
from runledger.worker import Outcome, RunResult, run_once

EXPECTED_REPORT = {
    "warehouse": "Harbor Depot",
    "sku_count": 3,
    "total_units": 15,
    "low_stock_skus": ["GLOVES", "LANTERN"],
}


class SimulatedStop(RuntimeError):
    pass


def stop_after_report_write() -> None:
    raise SimulatedStop("stopped after report write")


def stored_reports(dsn: str, job_id: int) -> list[dict]:
    with psycopg.connect(dsn) as conn:
        rows = conn.execute(
            "SELECT contents FROM reports WHERE job_id = %s ORDER BY id", (job_id,),
        ).fetchall()
    return [row[0] for row in rows]


def test_interrupted_report_rolls_back_and_fresh_worker_recovers(dsn, clock):
    first_worker = Queue(dsn, clock=clock)
    job_id = first_worker.enqueue(DEMO_INVENTORY)

    with pytest.raises(SimulatedStop):
        run_once(first_worker, after_report_write=stop_after_report_write)

    assert first_worker.status(job_id)[0]["state"] == "running"
    assert stored_reports(dsn, job_id) == []

    next_worker = Queue(dsn, clock=clock)
    assert run_once(next_worker) == RunResult(Outcome.IDLE)

    clock.advance(30)
    assert run_once(next_worker) == RunResult(Outcome.COMPLETED, job_id)
    completed = next_worker.status(job_id)
    assert completed[0]["state"] == "completed"
    assert completed[0]["claim_expires_at"] is None
    assert completed[0]["report"] == EXPECTED_REPORT
    assert stored_reports(dsn, job_id) == [EXPECTED_REPORT]

    assert run_once(next_worker) == RunResult(Outcome.IDLE)
    assert next_worker.status(job_id) == completed
    assert stored_reports(dsn, job_id) == [EXPECTED_REPORT]


def test_expired_and_superseded_claim_cannot_write(dsn, clock):
    first_worker = Queue(dsn, clock=clock)
    job_id = first_worker.enqueue(DEMO_INVENTORY)
    old_claim = first_worker.claim()
    assert old_claim is not None
    stale_summary = summarize(DEMO_INVENTORY)
    stale_summary["total_units"] = 999

    clock.advance(30)
    assert first_worker.complete(old_claim, stale_summary) is False
    assert stored_reports(dsn, job_id) == []

    next_worker = Queue(dsn, clock=clock)
    new_claim = next_worker.claim()
    assert new_claim is not None
    assert new_claim.job_id == job_id
    assert new_claim.token != old_claim.token

    assert first_worker.complete(old_claim, stale_summary) is False
    assert stored_reports(dsn, job_id) == []
    assert next_worker.complete(new_claim, summarize(DEMO_INVENTORY)) is True
    assert first_worker.complete(old_claim, stale_summary) is False
    assert stored_reports(dsn, job_id) == [EXPECTED_REPORT]


def test_claim_skips_a_locked_candidate(dsn):
    queue = Queue(dsn)
    locked = queue.enqueue(DEMO_INVENTORY)
    available = queue.enqueue(DEMO_INVENTORY)

    with psycopg.connect(dsn) as conn:
        conn.execute("SELECT id FROM jobs WHERE id = %s FOR UPDATE", (locked,))
        claim = queue.claim()
        assert claim is not None
        assert claim.job_id == available

    claim = queue.claim()
    assert claim is not None
    assert claim.job_id == locked
    assert queue.claim() is None


def test_migration_recovers_starter_data_and_enforces_uniqueness(empty_dsn, clock):
    migrate(empty_dsn, target=1)
    with psycopg.connect(empty_dsn) as conn:
        completed, = conn.execute("""
            INSERT INTO jobs (inventory, state, completed_at)
            VALUES (%s, 'completed', %s) RETURNING id
        """, (Jsonb(DEMO_INVENTORY), clock())).fetchone()
        interrupted, = conn.execute("""
            INSERT INTO jobs (inventory, state, claim_token, claim_expires_at)
            VALUES (%s, 'running', gen_random_uuid(), %s + interval '30 seconds') RETURNING id
        """, (Jsonb(DEMO_INVENTORY), clock())).fetchone()

        for job_id in (completed, completed, interrupted):
            conn.execute(
                "INSERT INTO reports (job_id, contents) VALUES (%s, %s)",
                (job_id, Jsonb(EXPECTED_REPORT)),
            )

    migrate(empty_dsn)
    migrate(empty_dsn)
    queue = Queue(empty_dsn, clock=clock)
    assert stored_reports(empty_dsn, completed) == [EXPECTED_REPORT]
    assert stored_reports(empty_dsn, interrupted) == []
    assert queue.status(completed)[0]["attempts"] == 1
    assert queue.status(interrupted)[0]["attempts"] == 1

    with pytest.raises(UniqueViolation), psycopg.connect(empty_dsn) as conn:
        conn.execute(
            "INSERT INTO reports (job_id, contents) VALUES (%s, %s)",
            (completed, Jsonb(EXPECTED_REPORT)),
        )

    clock.advance(30)
    assert run_once(queue) == RunResult(Outcome.COMPLETED, interrupted)
    assert stored_reports(empty_dsn, interrupted) == [EXPECTED_REPORT]
    assert queue.status(interrupted)[0]["attempts"] == 2
