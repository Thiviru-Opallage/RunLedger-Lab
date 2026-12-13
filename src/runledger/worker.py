import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from time import monotonic, sleep

import psycopg

from .inventory import parse_inventory, summarize
from .queue import Queue


class Outcome(StrEnum):
    IDLE = "idle"
    COMPLETED = "completed"
    CLAIM_LOST = "claim_lost"
    RETRY_SCHEDULED = "retry_scheduled"
    FAILED = "failed"


@dataclass(frozen=True)
class RunResult:
    outcome: Outcome
    job_id: int | None = None
    error: str | None = None


def run_once(queue: Queue, *, after_report_write: Callable[[], None] | None = None) -> RunResult:
    claim = queue.claim()
    if claim is None:
        return RunResult(Outcome.IDLE)

    try:
        inventory = parse_inventory(claim.inventory)
    except ValueError:
        error = "invalid_inventory"
        state = queue.fail(claim, error, retryable=False)
    else:
        try:
            summary = summarize(inventory)
        except Exception:
            error = "report_generation_failed"
            state = queue.fail(claim, error, retryable=True)
        else:
            if queue.complete(claim, summary, after_report_write=after_report_write):
                return RunResult(Outcome.COMPLETED, claim.job_id)
            return RunResult(Outcome.CLAIM_LOST, claim.job_id)

    outcome = {
        "queued": Outcome.RETRY_SCHEDULED,
        "failed": Outcome.FAILED,
        None: Outcome.CLAIM_LOST,
    }[state]
    return RunResult(outcome, claim.job_id, error)


def _log(event: str, **fields: object) -> None:
    entry = {"time": datetime.now(UTC).isoformat(), "event": event, **fields}
    print(json.dumps(entry), file=sys.stderr, flush=True)


def _wait(seconds: float, stopping: Callable[[], bool]) -> None:
    deadline = monotonic() + seconds
    while not stopping():
        remaining = deadline - monotonic()
        if remaining <= 0:
            return
        sleep(min(remaining, 0.25))


def run_forever(queue: Queue, stopping: Callable[[], bool], *, poll_seconds: float) -> None:
    errors = 0
    _log("worker_started", poll_seconds=poll_seconds)
    try:
        while not stopping():
            try:
                result = run_once(queue)
            except (
                psycopg.OperationalError,
                psycopg.errors.SerializationFailure,
                psycopg.errors.DeadlockDetected,
                psycopg.errors.LockNotAvailable,
                psycopg.errors.QueryCanceled,
            ) as exc:
                errors = min(errors + 1, 6)
                delay = min(max(poll_seconds, 1) * 2 ** (errors - 1), 30)
                _log("database_retry", error=type(exc).__name__, retry_in_seconds=delay)
                _wait(delay, stopping)
                continue

            errors = 0
            if result.outcome == Outcome.IDLE:
                _wait(poll_seconds, stopping)
            else:
                _log("job_outcome", outcome=result.outcome, job_id=result.job_id,
                     error=result.error)
    finally:
        _log("worker_stopped")
