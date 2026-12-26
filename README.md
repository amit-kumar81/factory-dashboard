# Factory Productivity Dashboard

Turns point-in-time factory camera events into worker, station and factory productivity metrics.
Flask, React, Postgres, Redis and Kafka, with an AI assistant that answers questions from the same metrics.

**[Live demo](https://factory-dashboard.devs.dev)**. It is on a free host, so the first load can take about a minute.
The Kafka pipeline is not part of the live demo. It runs in Docker only.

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

The Ask the Factory tab is optional. To turn it on, set one of these in your shell before `docker compose up`:
`GROQ_API_KEY` ([Groq](https://console.groq.com/keys), which has a free plan) or `ANTHROPIC_API_KEY` (the paid [Claude API](https://platform.claude.com/)).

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
| `backend/ingest.py` | Checks and stores events, for both the API and Kafka |
| `backend/kafka_*.py` | Simulated cameras, consumer, load test and shared settings |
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

### The Kafka pipeline

The live demo takes events over HTTP. For many cameras, the same events can go through Kafka instead, so a slow or
stopped database delays them but does not lose them. This part runs in Docker only:

```bash
docker compose --profile kafka up --build
```

Simulated cameras then send events every second or so, and the dashboard changes as they arrive.

```
cameras ──▶ camera-events (3 partitions) ──▶ consumers ──▶ Postgres ──▶ "changed"
                                                 └──▶ camera-events-rejected
```

- **Nothing is lost.** A consumer tells Kafka that a batch is done only after the events are stored. If it dies first, the batch is read again.
- **Nothing is counted twice.** The database's unique constraint ignores an event it already has, so reading a batch again is harmless.
- **Bad events do not block good ones.** They go to `camera-events-rejected` with the reason and where they came from.
- **More consumers share the work,** up to one per partition. Events are keyed by worker, so each worker's events stay in order.
- **Same rules as the API.** Both use `ingest.py`.

`kafka_loadtest.py` sends 111,000 messages (100,000 different events, 10,000 sent twice, 1,000 broken) and counts what arrives.
Results on one laptop, with everything in Docker:

| Run | Time until all were stored | Lost | Counted twice |
|---|---|---|---|
| 1 consumer | 28.9 s (3,837 messages/s) | 0 | 0 |
| 3 consumers | 16.7 s (6,628 messages/s) | 0 | 0 |
| 3 consumers, the busiest killed with 41,335 messages waiting | 27.0 s | 0 | 0 |
| 3 consumers, database restarted halfway | 24.4 s | 0 | 0 |

Three consumers are less than three times as fast because six workers do not divide evenly over the partitions: one gets half of the messages.

To run it yourself, use a separate project, because it fills the database:

```bash
docker compose -p factory-load --profile kafka up -d --build --wait --scale consumer=3 backend kafka consumer
docker compose -p factory-load --profile kafka run --rm consumer python kafka_loadtest.py
docker compose -p factory-load --profile kafka down -v
```

To replay every event Kafka still holds, for example after fixing a rule that rejected good ones, stop the consumers, move them back to the start and start them again:

```bash
docker compose --profile kafka stop consumer
docker compose --profile kafka exec kafka /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server localhost:9092 \
  --group event-writer --topic camera-events --reset-offsets --to-earliest --execute
docker compose --profile kafka start consumer
```

### The assistant

"Who had the most idle time yesterday?" is a question about data the dashboard already has, so the model's job is only to
pick the right numbers and explain them.

- **It does not calculate.** It chooses from four read-only tools, and each one calls `metrics.py`. Its figures are the dashboard's figures. The backend also ranks the results, because the model misread close numbers.
- **It shows its source.** Every answer lists what was looked up.
- **It cannot change anything.** There is no tool that writes, so a trick question can at worst get an odd answer.
- **It cannot run up a bill.** Questions, conversations, model calls per question and questions per day are all capped.
- **It is not tied to one AI company.** `ai_models.py` has a small adapter for Groq and one for Claude. The tools, limits and tests are shared.
- **It is optional.** Without a key, the tab says so and everything else works.

`backend/evals/ask_eval.py` asks 19 questions whose right answers come from `metrics.py`. It checks that each answer is
correct and that every number in it was really looked up. It calls the real AI service, so CI does not run it.

#### Recording answers with AgentTrace

[AgentTrace](https://github.com/amit-kumar81/agenttrace) is a separate project of mine that records what an AI agent did
and turns its mistakes into tests. With `AGENTTRACE_KEY` set, each question, the data looked up and the answer are sent
there, and the tab tells visitors so. Sending happens in the background. If AgentTrace is slow or down, the assistant
still answers and only the recording is lost.

To replay the tests saved on the AgentTrace website, with the real AI model but the saved data:

```bash
cd backend
python evals/replay_tests.py   # needs AGENTTRACE_KEY and an AI key
```

A replay also fails if the model looks up something the saved run did not, because there is no saved data for it.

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
| `GROQ_API_KEY` or `ANTHROPIC_API_KEY` | backend | Turns the assistant on. Keep it on the server only. Claude is used if both are set. |
| `ASSISTANT_MODEL` | backend | Model for the assistant. Default `openai/gpt-oss-120b` on Groq and `claude-haiku-5-5` on Claude. |
| `AGENTTRACE_KEY` | backend | An AgentTrace project key. Turns on recording of the assistant's answers. Optional. |
| `AGENTTRACE_URL` | backend | The AgentTrace server. Default `https://agenttrace-th7j.onrender.com`. |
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

### Screen sizes

The layout is checked from a 320 px phone to a 4K TV. On phones, table rows become cards. On large screens, text and
charts scale up. Everything can be reached with a keyboard or a TV remote's arrow keys.

## Known limits

- Metrics are recalculated from every event on each request. That is simple and always current, but it slows down as events grow. The next step would be date filters or stored running totals.
- Event `confidence` is stored but not used yet.
- Each open dashboard holds a server thread. Up to 20 can be live at once (10 per process) and the rest check every 30 seconds. An async server would lift that.
- One shared token protects writes. Real cameras would each need their own.
