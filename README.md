# RunLedger

RunLedger generates fictional warehouse inventory summaries in a recoverable
PostgreSQL job queue. It guarantees **one stored result per job**. If a worker
stops or its claim expires, another worker can recompute the summary.

| Command | What it does |
| --- | --- |
| `runledger init-db` | Apply pending database migrations |
| `runledger enqueue [INVENTORY.json]` | Queue a snapshot of an inventory, or use the built-in Harbor Depot demo |
| `runledger worker --once` | Claim and process at most one available job |
| `runledger status [JOB_ID]` | Show job state, timestamps, and the stored report as JSON |

## Run locally

Use Python 3.12 and Docker Compose. From the repository root, run
`python -m venv .venv` and activate it with `.venv\Scripts\Activate.ps1` in
PowerShell or `source .venv/bin/activate` on macOS and Linux.

```sh
docker compose up -d --wait db
python -m pip install -e ".[test]"
runledger init-db
runledger enqueue
runledger worker --once
runledger status 1
runledger worker --once
```

On a fresh database, the demo creates job `1`. Use the ID from `enqueue` when
working with an existing database. The second worker run returns `idle` when
there are no eligible jobs.

The Harbor Depot report contains three SKUs, 15 units, and two low-stock SKUs.
An item qualifies as low stock when its quantity is at or below the inventory's
threshold. The report sorts low-stock SKUs alphabetically.

```json
{
  "warehouse": "Harbor Depot",
  "sku_count": 3,
  "total_units": 15,
  "low_stock_skus": ["GLOVES", "LANTERN"]
}
```

Use `runledger enqueue examples/harbor-inventory.json` to try file input.
The Compose database listens on `127.0.0.1:55432` by default. Set
`RUNLEDGER_DSN` for a different database. If you override the Compose host port
with `RUNLEDGER_DB_PORT`, set the matching port in `RUNLEDGER_DSN`.

## How recovery works

1. A short PostgreSQL transaction selects the oldest available job by ID with
   `FOR UPDATE SKIP LOCKED`. This lets other workers claim available rows while
   a candidate is locked. The claim moves the job to `running` and assigns a
   new token and a 30-second lease. An expired `running` job is eligible for a
   new claim.
2. The worker generates the summary after the claim transaction commits.
3. To finish, the worker locks the job row again and verifies the token and
   lease. It inserts the report and moves the job to `completed` in the same
   transaction. PostgreSQL enforces `UNIQUE (job_id)` on reports.

A stop after the insert rolls back the report. The claim can still expire
because it was committed separately. Once the replacement worker claims the
job, the previous token cannot publish a result. PostgreSQL supplies the
production clock. Tests advance a controlled clock to reach the lease boundary.

See the [PostgreSQL locking clause reference](https://www.postgresql.org/docs/current/sql-select.html#SQL-FOR-UPDATE-SHARE).

## Reproduce the starter and the fix

```sh
docker compose run --build --rm test
```

The suite runs under Python 3.12 against PostgreSQL and uses a fresh schema for
each test. The recovery test interrupts the worker immediately after its report
insert, checks for zero committed reports, advances the clock, and verifies
that a fresh worker stores the expected summary. It then runs the worker again
and checks that the completed job and its report are identical.

The runnable Git tag [`starter-split-transaction`](https://github.com/Thiviru-Opallage/RunLedger-Lab/tree/starter-split-transaction)
contains the starter and a test that demonstrates two committed reports for one
job. Run the same Compose test command at that tag to reproduce the duplicate.

To upgrade a starter database, stop the starter workers and run
`runledger init-db` from the fixed version before starting workers again. The
migration keeps the newest stored report for each completed job and discards
reports for unfinished jobs so their retries can regenerate them.

When finished with the lab, `docker compose down --volumes` removes its
disposable database.
