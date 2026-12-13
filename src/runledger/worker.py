from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from .inventory import summarize
from .queue import Queue


class Outcome(StrEnum):
    IDLE = "idle"
    COMPLETED = "completed"
    CLAIM_LOST = "claim_lost"


@dataclass(frozen=True)
class RunResult:
    outcome: Outcome
    job_id: int | None = None


def run_once(queue: Queue, *, after_report_write: Callable[[], None] | None = None) -> RunResult:
    claim = queue.claim()
    if claim is None:
        return RunResult(Outcome.IDLE)

    summary = summarize(claim.inventory)
    if queue.complete(claim, summary, after_report_write=after_report_write):
        return RunResult(Outcome.COMPLETED, claim.job_id)
    return RunResult(Outcome.CLAIM_LOST, claim.job_id)
