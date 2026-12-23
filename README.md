# Factory Productivity Dashboard

Turns point-in-time factory camera events into worker, station and factory productivity metrics.
Flask, React, Postgres and Redis, with an AI assistant that answers questions from the same metrics.

**[Live demo](https://factory-dashboard-1.onrender.com)**. It is on a free host, so the first load can take about a minute.

> The data is simulated. This project has no camera or vision model; it is the system that would sit behind one.
> It began as a take-home assessment and has been reworked since.

## Run it

You need Docker with Compose.

```bash
git clone https://github.com/amit-kumar81/factory-dashboard.git
cd factory-dashboard
docker compose up --build
```

Open http://localhost:3000. The first run fills the database with 3 days of simulated events.
To add events or reseed from the Event Ingestion tab, enter the token `local-dev-token`.

The Ask the Factory tab is optional. To turn it on, set `ANTHROPIC_API_KEY` in your shell before `docker compose up`.
It uses the paid [Claude API](https://platform.claude.com/).

## How it works

```
simulated camera events ──POST /events──▶ Flask API ──▶ Postgres
                                              │
React dashboard ◀──────GET /metrics/*─────────┤
      ▲                                       │ "changed"
      └──GET /stream── every API process ◀── Redis
```

| File | Job |
|---|---|
| `backend/main.py` | Routes, token check, error responses |
| `backend/models.py` | Validates incoming events |
| `backend/metrics.py` | All metric rules, as pure functions with no database access |
| `backend/assistant.py` | The AI assistant: its tools, instructions and limits |
| `backend/live.py` | Tells open dashboards about new events, through Redis |
| `backend/limits.py` | Request limits, shared through Redis |
| `backend/database.py` | Tables and queries |
| `backend/seed.py` | Generates the simulated events |

### Turning events into time

A camera event says what it saw at one moment, not for how long. The rules are:

- A `working`, `idle` or `absent` event lasts until the **same worker's next state event**, at any station.
- That time is capped at **30 minutes**. A longer silence means a break, a shift end or an outage.
- `product_count` events add units and never affect time.

| Metric | Formula |
|---|---|
| Worker utilization | working ÷ (working + idle). Absent time is left out. |
| Units per hour | units ÷ working hours |
| Station occupancy | time with at least one person working there. Overlaps count once. |
| Station utilization | occupancy ÷ time the station was observed. Nights are not observed time. |
| Factory utilization | average of the worker utilizations |

### Unreliable event delivery

- **Sent twice:** a unique constraint on `(timestamp, worker_id, workstation_id, event_type)` stores it once, so a camera can safely retry.
- **Late or out of order:** metrics sort by event time, so a late event lands in the right place.
- **Partly bad batch:** valid events are stored, and each rejected one is reported by its position.
- **Mixed time zones:** every timestamp is converted to UTC before it is stored.

### Live updates

The dashboard used to ask for everything again every 30 seconds. Now it refreshes when something has changed.

- The API runs as several processes, so the one that stores an event is often not the one a browser is connected to. **Redis pub/sub** passes the news between them, and each process forwards it to its browsers as server-sent events.
- The message only says that something changed. Browsers fetch the metrics again, so Postgres stays the only source of truth and no cached figure can go stale.
- A burst of events causes at most one refresh every 2 seconds per browser.
- **If Redis is down or not set up**, events are still stored without delay and the dashboard goes back to checking every 30 seconds.

Redis also holds the counters for the assistant's limits, so all processes share them.

### The assistant

"Who had the most idle time yesterday?" is a question about data the dashboard already has, so the model's job is only to
pick the right numbers and explain them.

- **It does not calculate.** It chooses from four read-only tools, and each one calls `metrics.py`. Its figures are the dashboard's figures.
- **It shows its source.** Every answer lists what was looked up.
- **It cannot change anything.** There is no tool that writes, so a trick question can at worst get an odd answer.
- **It cannot run up a bill.** Questions, conversations, model calls per question and questions per day are all capped.
- **It is optional.** Without a key, the tab says so and everything else works.

`backend/evals/ask_eval.py` asks 19 questions whose right answers come from `metrics.py`. It checks that each answer is
correct and that every number in it was really looked up. It calls the paid API, so CI does not run it.

## API

Reading is public. Writing needs an `X-API-Token` header that matches the server's `API_TOKEN`.

| Method | Path | Purpose |
|---|---|---|
| POST | `/events` | Add one event |
| POST | `/events/batch` | Add up to 1,000 events |
| POST | `/seed` | Replace all events with simulated ones (`{"days_back": 1-30}`) |
| GET | `/metrics/factory`, `/metrics/workers`, `/metrics/workstations` | Metrics |
| POST | `/assistant/ask` | Ask a question (`{"messages": [{"role": "user", "content": "..."}]}`). Public, with a daily limit. |
| GET | `/assistant` | Whether the assistant is set up |
| GET | `/workers/now` | Each worker's latest state |
| GET | `/stream` | Server-sent events: `changed` when new events are stored |
| GET | `/events/raw` | Stored events, newest first |
| GET | `/workers`, `/workstations`, `/health` | Reference data and status |

```bash
curl -X POST http://localhost:8000/events \
  -H "Content-Type: application/json" -H "X-API-Token: local-dev-token" \
  -d '{"timestamp":"2026-01-15T10:15:00Z","worker_id":"W1","workstation_id":"S3","event_type":"working","confidence":0.93}'
```

## Configuration

| Variable | Used by | Meaning |
|---|---|---|
| `DATABASE_URL` | backend | Postgres address. Without it the app uses a local SQLite file, which free hosts erase on restart. |
| `REDIS_URL` | backend | Turns on live updates and shared limits. Optional. |
| `API_TOKEN` | backend | Secret for writes. If it is not set, writes are turned off. |
| `ANTHROPIC_API_KEY` | backend | Turns the assistant on. Keep it on the server only. |
| `ASSISTANT_MODEL` | backend | Claude model for the assistant. Default `claude-haiku-5-5`. |
| `QUESTIONS_PER_DAY` | backend | Most questions answered per day. Default 200. Without Redis, each server process counts separately. |
| `REACT_APP_API_URL` | frontend build | Backend address when the two are hosted separately |

## Develop and test

```bash
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
pytest
API_TOKEN=local-dev-token python main.py

# in a second terminal
cd frontend
npm ci --legacy-peer-deps
npm start
```

Tests use SQLite and a fake Redis by default. Set `TEST_DATABASE_URL` and `TEST_REDIS_URL` to run them on Postgres and Redis.
**Both are wiped on every run.**
CI runs both.

## Known limits

- Metrics are recalculated from every event on each request. That is simple and always current, but it slows down as events grow. The next step would be date filters or stored running totals.
- Event `confidence` is stored but not used yet.
- Each open dashboard holds a server thread. Up to 20 can be live at once (10 per process) and the rest check every 30 seconds. An async server would lift that.
- One shared token protects writes. Real cameras would each need their own.
