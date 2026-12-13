# RunLedger

RunLedger generates fictional warehouse inventory summaries in a recoverable
PostgreSQL job queue. It guarantees **one stored result per job**. If a worker
stops or its claim expires, another worker can recompute the summary.

## Web dashboard

Start the dashboard, PostgreSQL, and a continuous worker with Docker Compose.

```sh
docker compose --profile dashboard up -d --build --wait dashboard worker
```

Open [RunLedger at 127.0.0.1:8090](http://127.0.0.1:8090). Choose **New job**
to enter an inventory snapshot or load the Harbor Depot sample. **Job queue**
shows attempts, scheduled retries, and failure reasons. **Reports** lists
completed jobs and lets you download their stored summaries as JSON. The
dashboard refreshes every five seconds while the tab is visible.

Jobs submitted from the dashboard use the same queue as the CLI. The local
dashboard listens on the loopback interface. Set `RUNLEDGER_DASHBOARD_PORT` to
change its host port. It is a local operator interface without user accounts.

```sh
docker compose --profile dashboard stop dashboard worker
```

## Commands

| Command | What it does |
| --- | --- |
| `runledger init-db` | Apply pending database migrations |
| `runledger enqueue [INVENTORY.json]` | Queue a snapshot of an inventory, or use the built-in Harbor Depot demo |
| `runledger worker --once` | Claim and process at most one available job |
| `runledger worker --watch` | Poll for jobs and finish in-flight work on SIGINT or SIGTERM |
| `runledger status [JOB_ID]` | Show state, attempts, lease or retry timestamps, and the stored report as JSON |
| `runledger stats` | Show queue totals, delayed retries, and expired claims |
| `runledger health` | Check the connection and migration versions |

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

## Run a continuous worker

```sh
docker compose --profile worker up -d --build worker
docker compose --profile worker exec worker runledger health
docker compose --profile worker exec worker runledger enqueue --idempotency-key harbor-demo-1
docker compose --profile worker exec worker runledger status
docker compose --profile worker logs worker
```

The Compose profile applies migrations before starting a non-root worker.
Repeat the enqueue command to return the same job ID, even if its report has
already completed. Use the same key and normalized inventory and attempt limit
when retrying a submission. Using the key with different input returns an error.
Omit the key to create a new job.

The worker emits JSON logs to stderr for start, stop, database retries, and job
outcomes. Use `runledger status --state failed` to find terminal jobs and inspect
their `last_error`. List mode returns the first 100 jobs in ID order. Pass the last
seen ID with `--after-id` to fetch the next page, or set `--limit` to change the page size.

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

Each claim uses one attempt. Report-generation errors retry after 5 seconds,
with the delay doubling on each failure up to 5 minutes. Expired claims can
become eligible immediately. Invalid saved inventories and exhausted attempts
end in `failed` with no stored report. The default is five attempts. Set
`enqueue --max-attempts N` to override it for a job. When an attempt budget is
exhausted, an operator can review the error and submit corrected input as a new
job with a new idempotency key.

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
The operations tests cover concurrent idempotent submission, delayed retries,
terminal failure, and health, stats, and pagination commands.

The runnable Git tag [`starter-split-transaction`](https://github.com/Thiviru-Opallage/RunLedger-Lab/tree/starter-split-transaction)
contains the starter and a test that demonstrates two committed reports for one
job. Run the same Compose test command at that tag to reproduce the duplicate.

## Upgrade and deployment

Stop workers from earlier releases, run `runledger init-db`, and check
`runledger health` before restarting workers. The starter migration keeps the
newest stored report for each completed job and discards reports for unfinished
jobs so retries can regenerate them. The lifecycle migration preserves earlier
job IDs and reports, giving existing running and completed jobs one recorded
attempt. Back up a database with data you need before applying a migration.

For a deployment outside the lab, run the `runtime` image against a persistent
PostgreSQL instance. Inject its connection string via `RUNLEDGER_DSN` and run
migrations as a separate deployment step. The Compose password and database
volume are for the local lab. Worker instances can share the same database.
The default lease is 30 seconds and fits the built-in report generator.

When finished with the lab, `docker compose down --volumes` removes its
disposable database.
