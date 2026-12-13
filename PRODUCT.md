# RunLedger

<!-- impeccable:product-schema 1 -->

## Platform

Web, alongside the existing CLI.

## Users

Operators and developers running the fictional inventory-report queue and checking the outcome of a job.

## Product purpose

Submit an inventory snapshot, follow its attempts and retry state, and inspect the completed summary. PostgreSQL is the source of job state and stores one result per job.

## Operating context

The browser dashboard is a local Docker Compose service backed by the same PostgreSQL queue and worker as the CLI. Its three recurring tasks are submission, diagnosis, and report review.

## Product principles

- Make the next action visible.
- Use actual queue data for counts and statuses.
- Keep an individual job's report and recovery details close to its status.
