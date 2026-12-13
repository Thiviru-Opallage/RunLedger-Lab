from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest
from psycopg.types.json import Jsonb

from runledger import worker
from runledger.inventory import DEMO_INVENTORY
from runledger.queue import Queue
from runledger.worker import Outcome, RunResult, run_once


def test_concurrent_submissions_reuse_the_job(dsn):
    queue = Queue(dsn)

    def submit(_):
        return queue.enqueue(DEMO_INVENTORY, idempotency_key="manifest-42")

    with ThreadPoolExecutor(max_workers=6) as pool:
        job_ids = list(pool.map(submit, range(12)))

    assert len(set(job_ids)) == 1
    assert len(queue.status()) == 1
    assert run_once(queue) == RunResult(Outcome.COMPLETED, job_ids[0])
    assert submit(None) == job_ids[0]
    assert queue.stats()["queued"] == 0

    with pytest.raises(ValueError, match="already used"):
        queue.enqueue({**DEMO_INVENTORY, "warehouse": "Cedar"}, idempotency_key="manifest-42")
    with pytest.raises(ValueError, match="already used"):
        queue.enqueue(DEMO_INVENTORY, idempotency_key="manifest-42", max_attempts=2)


def test_generation_failure_backs_off_and_eventually_completes(dsn, clock, monkeypatch):
    queue = Queue(dsn, clock=clock)
    job_id = queue.enqueue(DEMO_INVENTORY)

    def fail_generation(_):
        raise RuntimeError("test failure")

    with monkeypatch.context() as patch:
        patch.setattr(worker, "summarize", fail_generation)
        for seconds in (5, 10):
            assert run_once(queue) == RunResult(
                Outcome.RETRY_SCHEDULED, job_id, "report_generation_failed",
            )
            queued, = queue.status(job_id)
            assert queued["state"] == "queued"
            assert queued["report"] is None
            assert queue.stats()["delayed"] == 1
            clock.advance(seconds - 1)
            assert run_once(queue) == RunResult(Outcome.IDLE)
            clock.advance(1)

    assert run_once(queue) == RunResult(Outcome.COMPLETED, job_id)
    completed, = queue.status(job_id)
    assert completed["attempts"] == 3
    assert completed["last_error"] is None
    assert completed["report"]["total_units"] == 15


def test_final_expired_claim_is_terminal_and_does_not_block_queue(dsn, clock):
    queue = Queue(dsn, clock=clock)
    interrupted = queue.enqueue(DEMO_INVENTORY, max_attempts=1)
    next_job = queue.enqueue(DEMO_INVENTORY)
    claim = queue.claim()
    assert claim is not None
    assert claim.job_id == interrupted

    clock.advance(30)
    assert queue.stats()["expired_claims"] == 1
    assert run_once(queue) == RunResult(Outcome.COMPLETED, next_job)
    assert queue.fail(claim, "report_generation_failed", retryable=True) is None

    [failed] = queue.status(state="failed")
    assert failed["id"] == interrupted
    assert failed["state"] == "failed"
    assert failed["last_error"] == "lease_expired"
    assert failed["attempts"] == 1
    assert failed["report"] is None
    assert run_once(queue) == RunResult(Outcome.IDLE)


def test_last_generation_error_transitions_to_failed(dsn, monkeypatch):
    queue = Queue(dsn)
    job_id = queue.enqueue(DEMO_INVENTORY, max_attempts=1)

    def fail_generation(_):
        raise RuntimeError("test failure")

    monkeypatch.setattr(worker, "summarize", fail_generation)
    assert run_once(queue) == RunResult(Outcome.FAILED, job_id, "report_generation_failed")
    failed, = queue.status(job_id)
    assert failed["failed_at"] is not None
    assert failed["available_at"] is None
    assert failed["report"] is None
    assert run_once(queue) == RunResult(Outcome.IDLE)


def test_invalid_snapshot_fails_without_retrying(dsn):
    queue = Queue(dsn)
    with psycopg.connect(dsn) as conn:
        job_id, = conn.execute(
            "INSERT INTO jobs (inventory) VALUES (%s) RETURNING id", (Jsonb({}),),
        ).fetchone()

    assert run_once(queue) == RunResult(Outcome.FAILED, job_id, "invalid_inventory")
    assert queue.stats()["failed"] == 1
    assert queue.stats()["delayed"] == 0


def test_continuous_worker_backs_off_on_connection_failure(dsn, monkeypatch, capsys):
    queue = Queue(dsn)
    job_id = queue.enqueue(DEMO_INVENTORY)
    results = iter((psycopg.OperationalError(), psycopg.OperationalError()))
    waits = []

    def tick(queue):
        error = next(results, None)
        if error is not None:
            raise error
        return run_once(queue)

    def wait(seconds, _stopping):
        waits.append(seconds)

    monkeypatch.setattr(worker, "run_once", tick)
    monkeypatch.setattr(worker, "_wait", wait)
    worker.run_forever(queue, lambda: len(waits) == 3, poll_seconds=0.5)

    assert waits == [1, 2, 0.5]
    finished, = queue.status(job_id)
    assert finished["state"] == "completed"
    logs = capsys.readouterr().err
    assert "database_retry" in logs
    assert "job_outcome" in logs
    assert "worker_stopped" in logs
