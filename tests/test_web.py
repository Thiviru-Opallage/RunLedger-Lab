from datetime import timedelta

from runledger.inventory import DEMO_INVENTORY
from runledger.queue import Queue
from runledger.web import create_app
from runledger.worker import Outcome, run_once


def test_dashboard_submits_a_job_and_reads_the_stored_report(dsn):
    client = create_app(dsn).test_client()
    page = client.get("/")
    assert page.status_code == 200
    assert b"Queue overview" in page.data
    assert "frame-ancestors 'none'" in page.headers["Content-Security-Policy"]
    assert client.get("/assets/dashboard.js").status_code == 200
    assert client.get("/api/health").json == {"database": "ready"}

    sample = client.get("/api/sample").json
    assert sample == DEMO_INVENTORY
    payload = {"inventory": sample, "idempotency_key": "dashboard-job-1"}
    submitted = client.post("/api/jobs", json=payload)
    assert submitted.status_code == 202
    job_id = submitted.json["job_id"]
    assert client.post("/api/jobs", json=payload).json == {"job_id": job_id}
    assert client.get("/api/jobs/" + job_id).json["state"] == "queued"

    assert run_once(Queue(dsn)).outcome == Outcome.COMPLETED
    result = client.get("/api/jobs/" + job_id).json
    assert result["state"] == "completed"
    assert result["report"] == {
        "warehouse": "Harbor Depot", "sku_count": 3, "total_units": 15,
        "low_stock_skus": ["GLOVES", "LANTERN"],
    }
    jobs = client.get("/api/jobs?state=completed&q=harbor")
    assert jobs.headers["Cache-Control"] == "no-store"
    assert jobs.json["jobs"] == [result]
    assert jobs.json["stats"]["completed"] == 1
    assert client.get("/api/jobs?state=failed").json["jobs"] == []


def test_dashboard_exposes_retry_timing_and_terminal_failure(dsn, clock):
    queue = Queue(dsn, clock=clock)
    job_id = str(queue.enqueue(DEMO_INVENTORY, max_attempts=2))
    client = create_app(dsn).test_client()
    claim = queue.claim()
    assert claim is not None
    assert queue.fail(claim, "report_generation_failed", retryable=True) == "queued"

    result = client.get("/api/jobs/" + job_id).json
    assert result["attempts"] == 1
    assert result["max_attempts"] == 2
    assert result["last_error"] == "report_generation_failed"
    assert result["available_at"] is not None
    assert result["report"] is None

    clock.advance(5)
    claim = queue.claim()
    assert claim is not None
    assert queue.fail(claim, "report_generation_failed", retryable=True) == "failed"
    assert client.get("/api/jobs?state=failed").json["jobs"][0]["id"] == job_id
    assert client.get("/api/jobs/" + job_id).json["failed_at"] is not None


def test_dashboard_pages_newest_jobs_and_rejects_invalid_requests(dsn):
    queue = Queue(dsn, lease=timedelta(seconds=30))
    ids = [str(queue.enqueue(DEMO_INVENTORY)) for _ in range(11)]
    client = create_app(dsn).test_client()
    first_page = client.get("/api/jobs").json
    assert [job["id"] for job in first_page["jobs"]] == ids[:0:-1]
    second_page = client.get("/api/jobs?before=" + first_page["next_cursor"]).json
    assert [job["id"] for job in second_page["jobs"]] == ids[:1]
    assert second_page["next_cursor"] is None
    assert client.get("/api/jobs?q=%23" + ids[-1]).json["jobs"][0]["id"] == ids[-1]

    assert client.get("/api/jobs?state=unknown").status_code == 400
    assert client.get("/api/jobs?before=0").status_code == 400
    assert client.get("/api/jobs/9999999999999999999").status_code == 400
    assert client.get("/api/jobs/9000").status_code == 404
    assert client.post("/api/jobs", json={"inventory": DEMO_INVENTORY}).status_code == 400
    payload = {"inventory": DEMO_INVENTORY, "idempotency_key": "blocked"}
    assert client.post("/api/jobs", json=payload,
                       headers={"Origin": "https://other.example"}).status_code == 403
    assert queue.stats()["queued"] == 11
