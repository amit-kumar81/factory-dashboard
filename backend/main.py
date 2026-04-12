from flask import Flask, request, jsonify
from flask_cors import CORS
from database import init_db, seed_data
from models import EventIn
from crud import (
    insert_event, get_worker_metrics, get_workstation_metrics,
    get_factory_metrics, get_all_workers, get_all_workstations,
    get_events, clear_and_reseed
)
import logging
import os

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = Flask(__name__)
CORS(app)

# init DB when the app starts
logger.info("Initializing DB...")
init_db()
seed_data()
logger.info("DB ready")


@app.route("/health")
def health():
    return jsonify({"status": "ok"})


@app.route("/events", methods=["POST"])
def ingest_event():
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"error": "Expected JSON body"}), 400
    try:
        event = EventIn(**data)
    except (TypeError, ValueError) as e:
        return jsonify({"error": str(e)}), 422
    insert_event(event)
    return jsonify({"message": "Event ingested"}), 201


@app.route("/events/batch", methods=["POST"])
def ingest_events_batch():
    data = request.get_json(silent=True)
    if not isinstance(data, list):
        return jsonify({"error": "Expected a JSON array"}), 400
    errors = []
    for i, item in enumerate(data):
        try:
            insert_event(EventIn(**item))
        except (TypeError, ValueError) as e:
            errors.append({"index": i, "error": str(e)})
    if errors:
        return jsonify({"message": "Partial success", "errors": errors}), 207
    return jsonify({"message": f"{len(data)} events processed"}), 201


@app.route("/workers")
def list_workers():
    return jsonify(get_all_workers())


@app.route("/workstations")
def list_workstations():
    return jsonify(get_all_workstations())


@app.route("/events/raw")
def list_events():
    try:
        limit = int(request.args.get("limit", 50))
        offset = int(request.args.get("offset", 0))
    except ValueError:
        return jsonify({"error": "limit and offset must be integers"}), 400

    limit = max(1, min(limit, 500))
    offset = max(0, offset)

    worker_id = request.args.get("worker_id")
    workstation_id = request.args.get("workstation_id")
    return jsonify(get_events(limit, offset, worker_id, workstation_id))


@app.route("/metrics/workers")
def worker_metrics():
    worker_id = request.args.get("worker_id")
    return jsonify(get_worker_metrics(worker_id))


@app.route("/metrics/workstations")
def workstation_metrics():
    workstation_id = request.args.get("workstation_id")
    return jsonify(get_workstation_metrics(workstation_id))


@app.route("/metrics/factory")
def factory_metrics():
    return jsonify(get_factory_metrics())


@app.route("/seed", methods=["POST"])
def reseed():
    data = request.get_json(silent=True) or {}
    try:
        days_back = int(data.get("days_back", 3))
    except (ValueError, TypeError):
        return jsonify({"error": "days_back must be an integer"}), 400

    days_back = max(1, min(days_back, 30))
    count = clear_and_reseed(days_back=days_back)
    return jsonify({"message": f"Reseeded with {count} events", "days_back": days_back})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    app.run(host="0.0.0.0", port=port, debug=False)
