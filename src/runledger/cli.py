import argparse
import json
import os
import signal
import sys
from datetime import datetime
from pathlib import Path

import psycopg

from .db import DEFAULT_DSN, configured_dsn, migrate, schema_is_current
from .inventory import DEMO_INVENTORY
from .queue import DEFAULT_MAX_ATTEMPTS, Queue
from .worker import run_forever, run_once


def _job_id(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a positive job ID") from None
    if not 0 < value < 2**63:
        raise argparse.ArgumentTypeError("expected a positive 64-bit job ID")
    return value


def _watch(queue: Queue, poll_seconds: float) -> None:
    stopping = False

    def request_stop(_signum, _frame) -> None:
        nonlocal stopping
        stopping = True

    signals = (signal.SIGINT, signal.SIGTERM)
    previous = {sig: signal.signal(sig, request_stop) for sig in signals}
    try:
        run_forever(queue, lambda: stopping, poll_seconds=poll_seconds)
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="runledger", description="Generate fictional inventory summaries in PostgreSQL.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init-db", help="apply pending database migrations")
    commands.add_parser("health", help="check database connectivity and schema readiness")
    commands.add_parser("stats", help="show job counts and retry backlog")
    enqueue = commands.add_parser("enqueue", help="queue a fictional inventory summary")
    enqueue.add_argument("inventory", metavar="INVENTORY.json", nargs="?", type=Path,
                         help="use a JSON inventory file (default: Harbor Depot demo)")
    enqueue.add_argument("--idempotency-key", help="reuse the same job for a repeated submission")
    enqueue.add_argument("--max-attempts", type=int, default=DEFAULT_MAX_ATTEMPTS, metavar="N",
                         help="maximum claims before failure (1–25, default: %(default)s)")
    worker = commands.add_parser("worker", help="process available jobs")
    mode = worker.add_mutually_exclusive_group(required=True)
    mode.add_argument("--once", action="store_true",
                      help="exit after processing at most one job")
    mode.add_argument("--watch", action="store_true",
                      help="poll until interrupted")
    worker.add_argument("--poll-seconds", type=float, default=1.0,
                        help="idle polling interval in watch mode (default: %(default)s)")
    status = commands.add_parser("status", help="show job state and any stored report")
    status.add_argument("job_id", metavar="JOB_ID", nargs="?", type=_job_id,
                        help="show one job (default: first page)")
    status.add_argument("--state", choices=("queued", "running", "completed", "failed"))
    status.add_argument("--after-id", type=_job_id, help="start after this job ID")
    status.add_argument("--limit", type=int, help="page size (1–500, default: 100)")
    return parser


def _json_default(value: object) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"cannot encode {type(value).__name__}")


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command == "status":
        if args.job_id is not None and any(
            option is not None for option in (args.state, args.after_id, args.limit)
        ):
            parser.error("JOB_ID cannot be combined with list filters")
        if args.limit is not None and not 1 <= args.limit <= 500:
            parser.error("--limit must be between 1 and 500")
    if args.command == "worker" and not 0.05 <= args.poll_seconds <= 30:
        parser.error("--poll-seconds must be between 0.05 and 30")

    try:
        dsn = configured_dsn(os.environ.get("RUNLEDGER_DSN", DEFAULT_DSN))
        queue = Queue(dsn)
        match args.command:
            case "init-db":
                migrate(dsn)
                output = {"database": "ready"}
            case "health":
                if not schema_is_current(dsn):
                    print("runledger: schema is not current (run runledger init-db)",
                          file=sys.stderr)
                    return 1
                output = {"database": "ready"}
            case "stats":
                output = queue.stats()
            case "enqueue":
                inventory = DEMO_INVENTORY
                if args.inventory is not None:
                    inventory = json.loads(args.inventory.read_text(encoding="utf-8"))
                job_id = queue.enqueue(inventory, idempotency_key=args.idempotency_key,
                                       max_attempts=args.max_attempts)
                output = {"job_id": job_id}
                if args.idempotency_key is None:
                    output["state"] = "queued"
                else:
                    output["idempotency_key"] = args.idempotency_key
            case "worker":
                if args.watch:
                    _watch(queue, args.poll_seconds)
                    return 0
                result = run_once(queue)
                output = {"outcome": result.outcome, "job_id": result.job_id}
                if result.error is not None:
                    output["error"] = result.error
            case "status":
                jobs = queue.status(args.job_id, state=args.state,
                                    after_id=args.after_id or 0, limit=args.limit or 100)
                if args.job_id is not None and not jobs:
                    print(f"runledger: job {args.job_id} was not found", file=sys.stderr)
                    return 1
                output = jobs if args.job_id is None else jobs[0]
    except (psycopg.errors.UndefinedTable, psycopg.errors.UndefinedColumn):
        print("runledger: initialize the database with runledger init-db", file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f"runledger: {exc}", file=sys.stderr)
        return 1
    except psycopg.Error as exc:
        print(f"runledger: database operation failed ({exc.sqlstate or type(exc).__name__})",
              file=sys.stderr)
        return 1

    print(json.dumps(output, indent=2, default=_json_default))
    return 0
