import psycopg
import pytest

from runledger.inventory import DEMO_INVENTORY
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
