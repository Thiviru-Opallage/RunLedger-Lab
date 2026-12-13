import json
from pathlib import Path

from runledger.cli import main


def test_cli_enqueues_custom_inventory_and_reports_completion(
    empty_dsn, monkeypatch, capsys, tmp_path: Path,
):
    monkeypatch.setenv("RUNLEDGER_DSN", empty_dsn)
    inventory = tmp_path / "inventory.json"
    inventory.write_text(json.dumps({
        "warehouse": "Cedar Annex",
        "low_stock_threshold": 2,
        "items": [{"sku": "BOLT", "quantity": 2}, {"sku": "TARP", "quantity": 8}],
    }), encoding="utf-8")

    assert main(["init-db"]) == 0
    assert json.loads(capsys.readouterr().out) == {"database": "ready"}

    assert main(["enqueue", str(inventory)]) == 0
    queued = json.loads(capsys.readouterr().out)
    assert queued["state"] == "queued"
    job_id = queued["job_id"]

    assert main(["status"]) == 0
    [job] = json.loads(capsys.readouterr().out)
    assert job["id"] == job_id
    assert job["state"] == "queued"
    assert job["report"] is None

    assert main(["worker", "--once"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "outcome": "completed", "job_id": job_id,
    }

    assert main(["status", str(job_id)]) == 0
    completed = json.loads(capsys.readouterr().out)
    assert completed["state"] == "completed"
    assert completed["report"] == {
        "warehouse": "Cedar Annex",
        "sku_count": 2,
        "total_units": 10,
        "low_stock_skus": ["BOLT"],
    }

    assert main(["worker", "--once"]) == 0
    assert json.loads(capsys.readouterr().out) == {"outcome": "idle", "job_id": None}

    assert main(["status", str(job_id + 1)]) == 1
    assert "was not found" in capsys.readouterr().err


def test_cli_health_idempotency_stats_and_pagination(empty_dsn, monkeypatch, capsys):
    monkeypatch.setenv("RUNLEDGER_DSN", empty_dsn)
    assert main(["health"]) == 1
    assert "schema is not current" in capsys.readouterr().err

    assert main(["init-db"]) == 0
    capsys.readouterr()
    assert main(["health"]) == 0
    assert json.loads(capsys.readouterr().out) == {"database": "ready"}

    command = ["enqueue", "--idempotency-key", "snapshot-1"]
    assert main(command) == 0
    submitted = json.loads(capsys.readouterr().out)
    assert main(command) == 0
    assert json.loads(capsys.readouterr().out) == submitted
    assert main(["enqueue"]) == 0
    next_job = json.loads(capsys.readouterr().out)

    assert main(["status", "--limit", "1"]) == 0
    [first] = json.loads(capsys.readouterr().out)
    assert first["id"] == submitted["job_id"]
    assert main(["status", "--state", "queued", "--after-id", str(first["id"])]) == 0
    [second] = json.loads(capsys.readouterr().out)
    assert second["id"] == next_job["job_id"]

    assert main(["stats"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "queued": 2, "delayed": 0, "running": 0,
        "expired_claims": 0, "completed": 0, "failed": 0,
    }
