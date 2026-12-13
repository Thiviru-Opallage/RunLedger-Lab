import os
from datetime import datetime

import psycopg
from flask import Flask, jsonify, request, send_from_directory
from flask.json.provider import DefaultJSONProvider
from waitress import serve
from werkzeug.exceptions import HTTPException

from .db import DEFAULT_DSN, configured_dsn, schema_is_current
from .inventory import DEMO_INVENTORY
from .queue import DEFAULT_MAX_ATTEMPTS, Queue

PAGE_SIZE = 10
STATES = {"queued", "running", "completed", "failed"}


class DashboardJSON(DefaultJSONProvider):
    @staticmethod
    def default(value):
        if isinstance(value, datetime):
            return value.isoformat()
        return DefaultJSONProvider.default(value)


def _positive_id(value: str) -> int:
    if not value.isascii() or not value.isdecimal() or len(value) > 19:
        raise ValueError("Use a valid job ID.")
    result = int(value)
    if not 0 < result < 2**63:
        raise ValueError("Use a valid job ID.")
    return result


def _public_job(row):
    return {**row, "id": str(row["id"])}


def create_app(dsn: str | None = None) -> Flask:
    app = Flask(__name__, static_folder="dashboard", static_url_path="/assets")
    app.json = DashboardJSON(app)
    app.config.update(MAX_CONTENT_LENGTH=128 * 1024, TRUSTED_HOSTS=["localhost", "127.0.0.1"])
    queue = Queue(configured_dsn(dsn or os.environ.get("RUNLEDGER_DSN", DEFAULT_DSN)))

    @app.after_request
    def response_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; base-uri 'none'; "
            "frame-ancestors 'none'; form-action 'self'"
        )
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(HTTPException)
    def http_error(error):
        return jsonify(error=error.description), error.code

    @app.errorhandler(psycopg.Error)
    def database_error(error):
        app.logger.warning("Queue database request failed (%s)", type(error).__name__)
        return jsonify(error="The queue database is unavailable. Try again shortly."), 503

    @app.get("/")
    def dashboard():
        return send_from_directory(app.static_folder, "index.html")

    @app.get("/api/health")
    def health():
        if not schema_is_current(queue.dsn):
            return jsonify(error="The queue schema needs an update."), 503
        return jsonify(database="ready")

    @app.get("/api/sample")
    def sample():
        return jsonify(DEMO_INVENTORY)

    @app.get("/api/jobs")
    def jobs():
        state = request.args.get("state")
        search = request.args.get("q", "").strip()
        cursor = request.args.get("before")
        try:
            before_id = _positive_id(cursor) if cursor is not None else None
        except ValueError as error:
            return jsonify(error=str(error)), 400
        if (state is not None and state not in STATES) or len(search) > 100:
            return jsonify(error="Use a valid state and a search of up to 100 characters."), 400

        rows = queue.status(state=state, limit=PAGE_SIZE + 1, before_id=before_id,
                            newest_first=True, search=search)
        visible = rows[:PAGE_SIZE]
        return jsonify(jobs=[_public_job(row) for row in visible], stats=queue.stats(),
                       next_cursor=str(visible[-1]["id"]) if len(rows) > PAGE_SIZE else None)

    @app.get("/api/jobs/<job_id>")
    def job(job_id):
        try:
            rows = queue.status(_positive_id(job_id))
        except ValueError as error:
            return jsonify(error=str(error)), 400
        if not rows:
            return jsonify(error="This job could not be found."), 404
        return jsonify(_public_job(rows[0]))

    @app.post("/api/jobs")
    def enqueue():
        origin = request.headers.get("Origin")
        if origin and origin != request.host_url.rstrip("/"):
            return jsonify(error="Open the dashboard directly to submit a job."), 403
        body = request.get_json()
        if not isinstance(body, dict) or not isinstance(body.get("idempotency_key"), str):
            return jsonify(error="Supply an inventory and an idempotency key."), 400
        try:
            job_id = queue.enqueue(body.get("inventory"), idempotency_key=body["idempotency_key"],
                                   max_attempts=body.get("max_attempts", DEFAULT_MAX_ATTEMPTS))
        except ValueError as error:
            return jsonify(error=str(error)), 400
        return jsonify(job_id=str(job_id)), 202

    return app


if __name__ == "__main__":
    host = os.environ.get("RUNLEDGER_DASHBOARD_BIND", "127.0.0.1")
    serve(create_app(), host=host, port=8090, threads=4, max_request_body_size=128 * 1024)
