import hmac
import logging
import os
from datetime import datetime, timezone
from functools import wraps

import anthropic
from flask import Flask, Response, jsonify, request
from flask.json.provider import DefaultJSONProvider
from flask_cors import CORS

import assistant
import database as db
import metrics
from limits import MemoryLimiter, RedisLimiter
from live import LiveUpdates, connect
from models import EventIn
from seed import reseed, seed_if_empty

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

MAX_BATCH = 1000
QUESTIONS_PER_DAY = 200
QUESTIONS_PER_MINUTE = 10  # for one visitor


class IsoJSONProvider(DefaultJSONProvider):
    @staticmethod
    def default(o):
        if isinstance(o, datetime):
            return o.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        return DefaultJSONProvider.default(o)


def error(message, status):
    return jsonify({"error": message}), status


def create_app(database_url=None, api_token=None, ai_client=None, redis_client=None):
    app = Flask(__name__)
    app.json = IsoJSONProvider(app)
    app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024
    CORS(app)

    api_token = api_token or os.getenv("API_TOKEN")
    if not api_token:
        logger.warning("API_TOKEN is not set, so writes are turned off")

    if ai_client is None and os.getenv("ANTHROPIC_API_KEY"):
        ai_client = anthropic.Anthropic(timeout=30, max_retries=1)
    ai_model = os.getenv("ASSISTANT_MODEL") or assistant.DEFAULT_MODEL
    questions_per_day = int(os.getenv("QUESTIONS_PER_DAY") or QUESTIONS_PER_DAY)

    if redis_client is None and os.getenv("REDIS_URL"):
        redis_client = connect(os.environ["REDIS_URL"])
    live = LiveUpdates(redis_client) if redis_client else None
    limiter = RedisLimiter(redis_client) if redis_client else MemoryLimiter()

    engine = db.make_engine(database_url)
    db.metadata.create_all(engine)
    seed_if_empty(engine)
    # Drop startup connections so forked server processes never share one.
    engine.dispose()

    def requires_token(view):
        """Writes need the X-API-Token header; reading the dashboard stays public."""
        @wraps(view)
        def wrapped(*args, **kwargs):
            sent = request.headers.get("X-API-Token", "")
            if not api_token or not hmac.compare_digest(sent.encode(), api_token.encode()):
                return error("A valid X-API-Token header is required", 401)
            return view(*args, **kwargs)
        return wrapped

    def store(items):
        """Store the valid events. Returns (new event count, errors by position)."""
        rows, errors = [], []
        with engine.begin() as conn:
            worker_ids = {w["worker_id"] for w in db.list_workers(conn)}
            station_ids = {s["station_id"] for s in db.list_workstations(conn)}
            for i, item in enumerate(items):
                try:
                    e = EventIn.from_json(item)
                    if e.worker_id not in worker_ids:
                        raise ValueError(f"Unknown worker_id: {e.worker_id}")
                    if e.workstation_id not in station_ids:
                        raise ValueError(f"Unknown workstation_id: {e.workstation_id}")
                    rows.append(vars(e))
                except ValueError as exc:
                    errors.append({"index": i, "error": str(exc)})
            inserted = db.insert_events(conn, rows)
        # Only after the commit, so a browser that refreshes at once sees the new events.
        if inserted and live:
            live.publish()
        return inserted, errors

    def one_or_all(rows, key, wanted):
        if not wanted:
            return jsonify(rows)
        match = next((r for r in rows if r[key] == wanted), None)
        return jsonify(match) if match else error(f"Unknown {key}: {wanted}", 404)

    @app.get("/health")
    def health():
        return jsonify({"status": "ok"})

    @app.post("/events")
    @requires_token
    def ingest_event():
        inserted, errors = store([request.get_json(silent=True)])
        if errors:
            return error(errors[0]["error"], 422)
        if not inserted:
            return jsonify({"message": "Duplicate event ignored"}), 200
        return jsonify({"message": "Event ingested"}), 201

    @app.post("/events/batch")
    @requires_token
    def ingest_batch():
        data = request.get_json(silent=True)
        if not isinstance(data, list):
            return error("Expected a JSON array", 400)
        if len(data) > MAX_BATCH:
            return error(f"Send at most {MAX_BATCH} events per batch", 413)
        inserted, errors = store(data)
        body = {
            "received": len(data),
            "inserted": inserted,
            "duplicates": len(data) - len(errors) - inserted,
            "errors": errors,
        }
        return jsonify(body), 207 if errors else 201

    @app.get("/events/raw")
    def raw_events():
        try:
            limit = max(1, min(int(request.args.get("limit", 50)), 500))
            offset = max(0, min(int(request.args.get("offset", 0)), 10_000_000))
        except ValueError:
            return error("limit and offset must be integers", 400)
        with engine.connect() as conn:
            return jsonify(db.list_events(
                conn, limit, offset,
                request.args.get("worker_id"), request.args.get("workstation_id"),
            ))

    @app.get("/workers")
    def workers():
        with engine.connect() as conn:
            return jsonify(db.list_workers(conn))

    @app.get("/workers/now")
    def workers_now():
        with engine.connect() as conn:
            return jsonify(db.latest_states(conn))

    @app.get("/stream")
    def stream():
        """Server-sent events: "changed" means new events are stored."""
        place = live.open() if live else None
        if place is None:
            return error("Live updates are not available, so poll instead", 503)
        return Response(live.events(place), mimetype="text/event-stream", headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # tells nginx to pass each message on at once
        })

    @app.get("/workstations")
    def workstations():
        with engine.connect() as conn:
            return jsonify(db.list_workstations(conn))

    @app.get("/metrics/workers")
    def worker_metrics():
        with engine.connect() as conn:
            rows = metrics.worker_metrics(db.list_workers(conn), db.load_events(conn))
        return one_or_all(rows, "worker_id", request.args.get("worker_id"))

    @app.get("/metrics/workstations")
    def station_metrics():
        with engine.connect() as conn:
            rows = metrics.station_metrics(db.list_workstations(conn), db.load_events(conn))
        return one_or_all(rows, "station_id", request.args.get("workstation_id"))

    @app.get("/metrics/factory")
    def factory_metrics():
        with engine.connect() as conn:
            return jsonify(metrics.factory_metrics(db.list_workers(conn), db.load_events(conn)))

    @app.get("/assistant")
    def assistant_status():
        return jsonify({"enabled": ai_client is not None})

    @app.post("/assistant/ask")
    def ask_assistant():
        if ai_client is None:
            return error("The assistant is not set up on this server", 503)
        try:
            messages = assistant.parse_messages(request.get_json(silent=True))
        except ValueError as exc:
            return error(str(exc), 400)
        # The first address is the visitor's, as reported by the proxy in front. It can be
        # faked, so the daily limit below is the one that protects the budget.
        visitor = request.headers.get("X-Forwarded-For", request.remote_addr or "").split(",")[0]
        if not limiter.allow(f"visitor:{visitor.strip()[:64]}", QUESTIONS_PER_MINUTE, 60):
            return error("Too many questions at once. Wait a minute and try again", 429)
        if not limiter.allow("questions", questions_per_day, 24 * 3600):
            return error("The assistant has reached today's question limit", 429)
        try:
            reply = assistant.ask(ai_client, engine, messages, ai_model)
        except assistant.AssistantError as exc:
            return error(str(exc), 502)
        logger.info("Answered a question: %s tool calls, %s", len(reply["tools"]), reply["tokens"])
        return jsonify({"answer": reply["answer"], "tools": reply["tools"]})

    @app.post("/seed")
    @requires_token
    def reseed_data():
        data = request.get_json(silent=True)
        days_back = data.get("days_back", 3) if isinstance(data, dict) else 3
        if isinstance(days_back, bool) or not isinstance(days_back, int):
            return error("days_back must be an integer", 400)
        days_back = max(1, min(days_back, 30))
        count = reseed(engine, days_back)
        if live:
            live.publish()
        return jsonify({"message": f"Reseeded with {count} events", "days_back": days_back})

    return app


if __name__ == "__main__":
    # Hosting platforms set PORT and need the server reachable from outside.
    host = "0.0.0.0" if "PORT" in os.environ else "127.0.0.1"
    create_app().run(host=host, port=int(os.getenv("PORT", 8000)))
