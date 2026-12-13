import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import NoReturn

import psycopg

from .db import DEFAULT_DSN, migrate
from .inventory import DEMO_INVENTORY, parse_inventory
from .queue import Queue
from .worker import run_once


def _job_id(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a positive job ID") from None
    if not 0 < value < 2**63:
        raise argparse.ArgumentTypeError("expected a positive 64-bit job ID")
    return value


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="runledger", description="Generate fictional inventory summaries in PostgreSQL.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init-db", help="apply pending database migrations")
    enqueue = commands.add_parser("enqueue", help="queue a fictional inventory summary")
    enqueue.add_argument("inventory", metavar="INVENTORY.json", nargs="?", type=Path,
                         help="use a JSON inventory file (default: Harbor Depot demo)")
    worker = commands.add_parser("worker", help="process one available job")
    worker.add_argument("--once", action="store_true", required=True,
                        help="exit after processing at most one job")
    status = commands.add_parser("status", help="show job state and any stored report")
    status.add_argument("job_id", metavar="JOB_ID", nargs="?", type=_job_id,
                        help="show one job (default: all jobs)")
    return parser


def _json_default(value: object) -> str | NoReturn:
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"cannot encode {type(value).__name__}")


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    dsn = os.environ.get("RUNLEDGER_DSN", DEFAULT_DSN)
    queue = Queue(dsn)
    try:
        match args.command:
            case "init-db":
                migrate(dsn)
                output = {"database": "ready"}
            case "enqueue":
                inventory = DEMO_INVENTORY
                if args.inventory is not None:
                    inventory = parse_inventory(
                        json.loads(args.inventory.read_text(encoding="utf-8"))
                    )
                output = {"job_id": queue.enqueue(inventory), "state": "queued"}
            case "worker":
                result = run_once(queue)
                output = {"outcome": result.outcome, "job_id": result.job_id}
            case "status":
                jobs = queue.status(args.job_id)
                if args.job_id is not None and not jobs:
                    print(f"runledger: job {args.job_id} was not found", file=sys.stderr)
                    return 1
                output = jobs if args.job_id is None else jobs[0]
    except psycopg.errors.UndefinedTable:
        print("runledger: initialize the database with runledger init-db", file=sys.stderr)
        return 1
    except (OSError, ValueError, psycopg.Error) as exc:
        print(f"runledger: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(output, indent=2, default=_json_default))
    return 0
