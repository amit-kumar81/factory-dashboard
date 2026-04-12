# Factory Productivity Dashboard

> AI-powered worker productivity monitoring — Full-stack web application built on Flask + React + SQLite.

---

## Quick Start

### Prerequisites
- Docker + Docker Compose

### Run

```bash
git clone <your-repo>
cd factory-dashboard
docker-compose up --build
```

| Service   | URL                          |
|-----------|------------------------------|
| Dashboard | http://localhost:3000        |
| Health    | http://localhost:8000/health |

The database is **automatically seeded** with 3 days of synthetic data on first run. The dashboard loads with meaningful metrics immediately.

### Live Demo

| | URL |
|---|---|
| **Frontend** | https://factory-dashboard-1.onrender.com |
| **Backend** | https://factory-dashboard-p63g.onrender.com |

### Reseed without touching code

```bash
# Via API (curl)
curl -X POST http://localhost:8000/seed \
  -H "Content-Type: application/json" \
  -d '{"days_back": 5}'

# Or use the "Event Ingestion" tab in the dashboard UI
```

---

## Architecture Overview

```
┌──────────────────────────────────────────────────────────────┐
│  Edge Layer (CCTV + CV Model)                                │
│  ┌─────────────────────────────────────────────────────┐    │
│  │  Camera → CV Model → Structured JSON events         │    │
│  │  { timestamp, worker_id, station_id, event_type,    │    │
│  │    confidence, count }                              │    │
│  └──────────────────┬──────────────────────────────────┘    │
└─────────────────────┼────────────────────────────────────────┘
                      │ HTTP POST /events  (or /events/batch)
                      ▼
┌──────────────────────────────────────────────────────────────┐
│  Backend  (Flask / Python)                                   │
│  ┌────────────┐  ┌─────────────────┐  ┌──────────────────┐  │
│  │  Ingest    │  │  Metrics Engine │  │  Seed / Admin    │  │
│  │  POST /    │  │  GET /metrics/* │  │  POST /seed      │  │
│  │  events    │  │  (on-the-fly    │  │                  │  │
│  │            │  │   computation)  │  │                  │  │
│  └─────┬──────┘  └────────┬────────┘  └──────────────────┘  │
│        └─────────────────┼──────────────────────────────────┘
│                          ▼
│  ┌───────────────────────────────────────────────────────┐   │
│  │  SQLite (WAL mode) — persisted in Docker volume       │   │
│  │  tables: workers · workstations · events              │   │
│  └───────────────────────────────────────────────────────┘   │
└──────────────────────────────────────────────────────────────┘
                      │ REST JSON
                      ▼
┌──────────────────────────────────────────────────────────────┐
│  Frontend  (React + Recharts, served by nginx)               │
│  ┌──────────────┐  ┌────────────┐  ┌───────────────────────┐ │
│  │ Factory      │  │ Worker     │  │ Workstation           │ │
│  │ Overview     │  │ Table      │  │ Table                 │ │
│  │ (charts +    │  │ (filter +  │  │ (filter +             │ │
│  │  summary)    │  │  progress) │  │  progress)            │ │
│  └──────────────┘  └────────────┘  └───────────────────────┘ │
│  Auto-refreshes every 30 seconds                             │
└──────────────────────────────────────────────────────────────┘
```

nginx reverse-proxies all `/events`, `/metrics`, `/seed`, etc. routes to the backend container so the React app never needs to know the backend port.

---

## Database Schema

```sql
CREATE TABLE workers (
    worker_id TEXT PRIMARY KEY,   -- e.g. "W1"
    name      TEXT NOT NULL       -- e.g. "Arjun Sharma"
);

CREATE TABLE workstations (
    station_id   TEXT PRIMARY KEY, -- e.g. "S1"
    name         TEXT NOT NULL,    -- e.g. "Assembly Line A"
    station_type TEXT NOT NULL     -- e.g. "assembly"
);

CREATE TABLE events (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp      TEXT    NOT NULL,  -- ISO-8601 UTC
    worker_id      TEXT    NOT NULL REFERENCES workers(worker_id),
    workstation_id TEXT    NOT NULL REFERENCES workstations(station_id),
    event_type     TEXT    NOT NULL,  -- working | idle | absent | product_count
    confidence     REAL    NOT NULL DEFAULT 1.0,
    count          INTEGER NOT NULL DEFAULT 0,  -- units (product_count only)
    created_at     TEXT    NOT NULL DEFAULT (datetime('now')),

    -- Deduplication constraint
    UNIQUE (timestamp, worker_id, workstation_id, event_type)
);

CREATE INDEX idx_events_worker    ON events(worker_id);
CREATE INDEX idx_events_station   ON events(workstation_id);
CREATE INDEX idx_events_timestamp ON events(timestamp);
```

**Why SQLite?** Perfectly suited for a 6-worker, single-node setup. WAL mode enables concurrent reads while writes proceed. For 100+ cameras see the scaling section below.

---

## Metric Definitions & Assumptions

### Time Attribution

Events represent *observations*, not durations. To convert them to time:

> The duration attributed to an event = gap to the **next event for that worker**, capped at **30 minutes**.

Rationale: A gap > 30 min likely means a break, shift end, or sensor outage — not continuous activity. Without the cap, a single overnight gap would inflate active time by hours.

### Worker Metrics

| Metric | Formula |
|--------|---------|
| `active_time_min` | Σ duration of `working` events (30-min cap) |
| `idle_time_min` | Σ duration of `idle` events (30-min cap) |
| `absent_time_min` | Σ duration of `absent` events (30-min cap) |
| `utilization_pct` | `active / (active + idle) × 100` — absent time excluded from denominator because the worker is not "available" during absence |
| `total_units_produced` | Σ `count` from `product_count` events; if count = 0 on a product_count event, it is treated as 1 unit (some CV systems fire the event without a count payload) |
| `units_per_hour` | `total_units / active_hours` |

### Workstation Metrics

| Metric | Formula |
|--------|---------|
| `occupancy_time_min` | Σ duration of `working` events at this station (any worker) |
| `utilization_pct` | `occupancy_time / (last_event_ts − first_event_ts) × 100`, capped at 100% |
| `total_units_produced` | Σ `count` from `product_count` events at this station |
| `throughput_rate_per_hour` | `total_units / occupancy_hours` |

### Factory Metrics

| Metric | Formula |
|--------|---------|
| `total_productive_time_min` | Σ `active_time_min` across all workers |
| `total_production_count` | Σ `total_units_produced` across all workers |
| `avg_production_rate_per_hour` | `total_units / total_active_hours` |
| `avg_worker_utilization_pct` | Mean of per-worker `utilization_pct` |

### Production Event Aggregation

`product_count` events are **independent** of activity events. They can arrive:
- During a `working` block (typical)
- After an `idle` event (CV may detect a completed unit at handoff)
- Out of sequence (handled by timestamp sort)

Production counts are summed globally per worker/station. They are **not** used in time calculations — only `working`, `idle`, and `absent` contribute to durations.

---

## Handling Edge Cases

### 1. Intermittent Connectivity

**Problem:** The edge device (camera + CV model) may lose connectivity to the backend.

**Solution:**
- The edge device should **buffer events locally** (e.g., SQLite on-device or a local queue like Redis Streams).
- On reconnect, it replays buffered events via `POST /events/batch`.
- The backend's `UNIQUE` constraint on `(timestamp, worker_id, workstation_id, event_type)` ensures replayed events are idempotent — duplicates are silently ignored.
- For production, use an **at-least-once delivery** queue (e.g., MQTT with QoS 1, or Kafka with acks=all) between edge and backend.

### 2. Duplicate Events

**Handled at the DB layer** via `INSERT OR IGNORE` with a unique composite key. No application-level deduplication is needed. This is intentional — the constraint is the authoritative source of truth, so even if the API is called twice with the same payload, exactly one row is stored.

### 3. Out-of-Order Timestamps

All metric computations sort events by `timestamp ASC` before processing. Because SQLite stores timestamps as ISO-8601 strings, lexicographic sort == chronological sort (for UTC timestamps in the same format). Events ingested late are automatically placed in the correct chronological position on the next metrics computation.

---

## Theoretical Questions

### Q1: Model Versioning

**How to add CV model versioning:**

1. Add a `model_version` field to every event payload:
   ```json
   { "model_version": "v2.1.3", ...other fields }
   ```

2. Store it in the `events` table (`model_version TEXT NOT NULL DEFAULT 'v1.0.0'`).

3. Expose a `/metrics/workers?model_version=v2.1.3` filter so you can compare metrics produced by different model versions side-by-side.

4. Tag each camera/edge device with its current model version in a `devices` table. Version updates are pushed via a deployment pipeline (e.g., OTA update → edge device pulls new model artifact from S3/GCS).

5. Keep older model versions in production during rollout — route a percentage of cameras to the new model (canary deployment). Compare their metrics against the control group before full rollout.

---

### Q2: Detecting Model Drift

Model drift means the CV model's output distribution shifts over time — e.g., confidence scores drop, event type ratios change, or production counts diverge from ground truth.

**Detection strategies:**

| Signal | How to monitor |
|--------|---------------|
| **Confidence score distribution** | Track mean/std of `confidence` per model version over time. A downward trend suggests degradation (lighting changes, new worker uniforms, camera angle drift). |
| **Event type ratio** | Monitor `working : idle : absent` ratio per shift. A sudden spike in `absent` events when the floor supervisor reports normal attendance signals false negatives. |
| **Production count vs. physical count** | Compare `product_count` totals against the physical counter (barcode scanner, weight sensor). A widening delta is a direct accuracy signal. |
| **Inter-event gap distribution** | If average gaps start increasing unexpectedly, the model may be missing events (lower recall). |

**Implementation:** Run a nightly aggregation job that computes these signals and writes them to a `model_health` table. Alert (PagerDuty / Slack) when any signal crosses a threshold.

---

### Q3: Triggering Retraining

**Retraining trigger conditions:**

1. **Automated threshold breach** — confidence drops below 0.75 mean over a 24-hour window, or production count divergence > 10% vs. ground truth for 3 consecutive days.

2. **Manual label collection** — When drift is detected, enter a "sampling mode" where every Nth event is sent to a human labeling queue (e.g., Label Studio). Labeled samples form the new training batch.

3. **Scheduled retraining** — Regardless of drift signals, retrain monthly with accumulated production data to handle gradual distribution shift (seasonal lighting, new product SKUs).

**Pipeline:**
```
Drift detected → Trigger labeling job → Collect N labeled samples
→ Merge with existing training set → Train new model version
→ Evaluate on held-out set (accuracy, recall per event_type)
→ Canary deploy to 10% of cameras
→ Monitor for 48h → Full rollout or rollback
```

Use MLflow or W&B to track experiments. Store model artifacts in S3 with version tags matching the `model_version` field in events.

---

### Q4: Scaling — 5 Cameras → 100+ Cameras → Multi-Site

#### 5 cameras (current)
- Single Flask instance + SQLite is sufficient.
- Handles ~100 events/sec easily.

#### 100+ cameras (single site)
- **Replace SQLite with PostgreSQL** (or TimescaleDB for time-series optimization). TimescaleDB's hypertables partition `events` by time automatically, keeping query performance flat as data grows.
- **Add a message queue** (Kafka or AWS Kinesis) between cameras and the API. Cameras publish to a topic; the backend consumes and batch-inserts. This decouples ingest rate from DB write speed and provides durability.
- **Horizontally scale the API** behind a load balancer (3–5 replicas). Flask is stateless so this is straightforward.
- **Add a Redis cache** for `/metrics/factory` and `/metrics/workers` — recompute on a 60-second TTL instead of on every request.
- **Background metric computation** — move heavy aggregations to a Celery worker that pre-computes and stores results in a `metrics_cache` table. API reads from cache, not raw events.

#### Multi-site
- **Site isolation first** — each factory gets its own PostgreSQL instance (or schema). Cross-site queries go through a read replica or a data warehouse (BigQuery / Snowflake).
- **Edge buffering is critical** — WAN links between sites and central backend are unreliable. Each site runs a local Kafka cluster; a MirrorMaker process replicates to central.
- **Unified dashboard** — add a `site_id` field to all events and reference tables. The frontend gets a site selector; the API accepts `?site_id=` filters.
- **Multi-region deployment** — deploy backend + DB per region (EU, US, APAC) for data residency compliance. Use a global CDN (Cloudflare) to route dashboard requests to the nearest region.

```
Multi-site architecture (simplified):

Factory A (Chennai)          Factory B (Pune)
  Edge Buffer (Kafka)          Edge Buffer (Kafka)
       │                              │
       └──────────┬───────────────────┘
                  ▼
         Central Kafka (AWS MSK)
                  │
         ┌────────┴────────┐
         │  Flink / Spark  │  ← real-time aggregation
         │  (stream proc.) │
         └────────┬────────┘
                  ▼
      TimescaleDB / Snowflake
                  │
         Global Dashboard
```

---

## Development (without Docker)

```bash
# Backend
cd backend
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
DB_PATH=./factory.db python main.py

# Frontend (separate terminal)
cd frontend
npm install
REACT_APP_API_URL=http://localhost:8000 npm start
```

---

## Project Structure

```
factory-dashboard/
├── backend/
│   ├── main.py          ← Flask routes
│   ├── database.py      ← SQLite init + seeder
│   ├── models.py        ← Input validation models (dataclass)
│   ├── crud.py          ← Metric computation
│   ├── requirements.txt
│   └── Dockerfile
├── frontend/
│   ├── src/
│   │   ├── App.js / App.css
│   │   ├── api.js
│   │   └── components/
│   │       ├── FactoryOverview.js
│   │       ├── WorkerTable.js
│   │       ├── StationTable.js
│   │       └── IngestPanel.js
│   ├── nginx.conf
│   └── Dockerfile
├── docker-compose.yml
└── README.md
```

---

## Tradeoffs & Known Limitations

| Decision | Tradeoff |
|----------|----------|
| On-the-fly metric computation (no cache) | Simple to reason about; will slow down at 10M+ events. Fix: add Redis cache or pre-aggregate. |
| SQLite | Zero-config, great for single-node. Not suitable for concurrent multi-process writes or > 1M rows with complex queries. |
| Gap-based time attribution (30-min cap) | Simple and robust. Loses precision if CV fires events less than once per 30 min. Alternative: use explicit start/end event pairs. |
| `INSERT OR IGNORE` deduplication | Handles exact duplicates. Won't catch near-duplicates (same worker, ±1 second). |
| Metrics computed per-request | No stale data problem. Add a background job + cache if p99 latency becomes an issue. |
