# What This Project Actually Does — Explained Simply

This document explains the entire project in plain English.  
No coding knowledge needed to understand it.

---

## The Real-World Problem

Imagine you own a factory. Inside that factory, workers are doing jobs at different stations — assembling products, welding, painting, doing quality checks, packaging, and so on.

You want to answer questions like:
- Which worker is the most productive?
- Which machine station is being used the most?
- How many units are we producing per hour?
- Who is sitting idle and for how long?

Normally, a factory manager would walk around and observe. But that doesn't scale. So instead, the factory installs **AI-powered CCTV cameras**. These cameras watch the workers and automatically figure out what they are doing — working, sitting idle, or absent — using computer vision (a type of AI that understands images/video).

This project is the software that:
1. **Receives** the observations from those cameras
2. **Stores** them in a database
3. **Calculates** productivity numbers from those observations
4. **Displays** everything in a dashboard so a manager can see it all in one place

---

## The Setup

The system assumes:
- **6 workers** — Arjun Sharma, Priya Nair, Rahul Verma, Sneha Pillai, Kiran Desai, Meera Iyer
- **6 workstations** — Assembly Line A, Welding Bay, Painting Booth, Quality Control, Packaging Zone, Assembly Line B

These are hardcoded as sample data. In a real system, you'd manage workers and stations through an admin panel.

---

## How the Data Flows — Step by Step

Think of it like a relay race. Data passes through 3 stages:

```
Camera (AI watching workers)
        ↓
    Backend (receives & stores data, does math)
        ↓
    Dashboard (shows results to the manager)
```

Let's go through each step.

---

### Stage 1 — The Camera Sends an "Event"

Every few seconds (or whenever something changes), the AI camera sends a small message to our system. This message is called an **event**. It looks like this:

```
{
  "timestamp": "2026-01-15T10:15:00Z",   ← when this happened
  "worker_id": "W1",                      ← which worker
  "workstation_id": "S3",                 ← at which station
  "event_type": "working",                ← what they are doing
  "confidence": 0.93,                     ← how sure the AI is (93%)
  "count": 0                              ← units produced (only for product events)
}
```

There are 4 types of events:

| Event Type | What it means |
|---|---|
| `working` | The camera sees the worker actively doing their job |
| `idle` | The worker is at the station but not doing anything |
| `absent` | The worker is not at their station at all |
| `product_count` | A product/unit was completed. The `count` field says how many. |

So throughout an 8-hour shift, the system might receive hundreds of these little messages per worker. It's like a continuous stream of "check-ins" from the cameras.

---

### Stage 2 — The Backend Receives, Stores and Calculates

The **backend** is the brain of the system. It's a Python program running on a server. It does three things:

#### 2a. Receives events
When the camera sends an event, it hits an **API endpoint** — think of it as a specific address the camera sends data to:
- `POST /events` — send one event
- `POST /events/batch` — send many events at once

The backend checks the event is valid (timestamp looks right, worker ID exists, event type is one of the four allowed ones) and then saves it to the database.

#### 2b. Stores them in a database
The database is like a giant spreadsheet saved on disk. It has 3 tables (sheets):

**Workers table** — the list of workers
| worker_id | name |
|---|---|
| W1 | Arjun Sharma |
| W2 | Priya Nair |
| ... | ... |

**Workstations table** — the list of stations
| station_id | name | type |
|---|---|---|
| S1 | Assembly Line A | assembly |
| S2 | Welding Bay | welding |
| ... | ... | ... |

**Events table** — every single camera observation ever recorded
| id | timestamp | worker_id | workstation_id | event_type | confidence | count |
|---|---|---|---|---|---|---|
| 1 | 2026-01-15T08:00:00Z | W1 | S1 | working | 0.91 | 0 |
| 2 | 2026-01-15T08:25:00Z | W1 | S1 | product_count | 0.95 | 3 |
| 3 | 2026-01-15T08:25:00Z | W1 | S1 | idle | 0.88 | 0 |
| ... | ... | ... | ... | ... | ... | ... |

**Important:** The system automatically ignores duplicate events. If the same event is accidentally sent twice (same worker, same station, same second, same type), only one copy is saved. This is called **deduplication**.

#### 2c. Calculates metrics on demand
When the dashboard asks "what are the productivity numbers?", the backend reads all the stored events and runs calculations. These aren't stored — they are recalculated fresh every time someone asks.

---

### How the Math Works (Explained Simply)

The camera sends *observations* (snapshots in time), not durations. So we have to figure out time from them.

**The trick:** If Worker W1 was seen "working" at 9:00 AM, and the next observation for W1 is at 9:20 AM — we assume W1 was working for those 20 minutes.

**The cap:** We never assume a gap longer than 30 minutes counts as continuous work. If there's a 3-hour gap (maybe the shift ended, or the camera lost connection), we don't count those 3 hours as "working". We cut it off at 30 minutes.

#### Worker-level numbers

- **Active time** = total time the worker was seen as "working"
- **Idle time** = total time the worker was seen as "idle"  
- **Utilization %** = `active time ÷ (active time + idle time) × 100`
  - Example: 5 hours working, 1 hour idle → `5 ÷ 6 × 100 = 83%` utilization
  - Note: "absent" time is NOT counted in this formula. If someone is absent, they're not "available" to be utilized.
- **Units produced** = sum of all `count` values from `product_count` events
- **Units per hour** = units produced ÷ hours actively working

#### Workstation-level numbers

- **Occupancy time** = total time at least one worker was seen "working" at that station. Two people working at once is counted once.
- **Utilization %** = `time someone was working there ÷ time the station was observed × 100`. Gaps longer than 30 minutes, such as nights, are not counted as observed time.
- **Throughput rate** = units produced at that station ÷ hours it was occupied

#### Factory-level numbers

- **Total productive time** = add up active time across all 6 workers
- **Total production count** = add up all units produced by all workers
- **Average utilization** = average the utilization % of all 6 workers
- **Average production rate** = total units ÷ total active hours across all workers

---

### Stage 3 — The Dashboard Shows It All

The **frontend** is the visual website that a manager opens in their browser. It has 5 tabs:

#### Tab 1 — Factory Overview
Shows the big picture numbers at the top (total units, average utilization, total productive hours, etc.) and two bar charts:
- Worker utilization % for each worker
- Units produced at each workstation

Below the charts is a quick summary table of all 6 workers.

#### Tab 2 — Workers
A detailed table of all 6 workers with every metric. You can type a name or worker ID in the search box to filter the list. Each worker has a coloured badge showing their utilization:
- Green = 70%+ (good)
- Yellow = 40–70% (moderate)
- Red = below 40% (low)

#### Tab 3 — Workstations
Same idea but for the 6 stations. Filter by name, ID, or station type. Shows occupancy time, utilization, units, and throughput.

#### Tab 4 — Ask the Factory
Type a question such as "Who was idle the longest?" and an AI model answers it. The model does not do the maths. It asks the backend for the same numbers the other tabs show, then puts them into words, and each answer lists what it looked up. The model runs on Groq or on Claude, and this tab only works if the server has a key for one of them.

#### Tab 5 — Event Ingestion
This tab is for testing. It lets you:
- Manually submit a fake event (pretend to be a camera). Changing data needs the API token.
- Reseed the database — wipe all existing data and generate fresh fake data for X days of history

The dashboard **updates by itself within about 2 seconds** of a new event. The backend uses Redis, a fast message service, to tell every open dashboard that something changed. If Redis is not running, the dashboard checks every 30 seconds instead.

---

## The Code Files and What Each One Does

```
factory-dashboard/
│
├── backend/                     ← The Python server
│   ├── main.py                  ← The "receptionist" — defines all the API addresses
│   │                              (what URLs exist, what they do)
│   │
│   ├── database.py              ← The "librarian" — defines the tables and does all
│   │                              reading and writing
│   │
│   ├── seed.py                  ← The "simulator" — makes the sample data
│   │
│   ├── ingest.py                ← The "front desk" — checks and stores events
│   │
│   ├── kafka_*.py               ← An optional "conveyor belt" for events. If the
│   │                              database stops, events wait on it instead of
│   │                              being lost. Runs in Docker only.
│   │
│   ├── models.py                ← The "security guard" — checks that every incoming
│   │                              event is properly formatted before it gets stored
│   │
│   ├── metrics.py               ← The "mathematician" — turns events into
│   │                              all the productivity metrics
│   │
│   ├── assistant.py             ← The "interpreter" — lets an AI model answer questions
│   │                              using the numbers from metrics.py
│   │
│   ├── live.py                  ← The "loudspeaker" — tells open dashboards when
│   │                              something has changed
│   │
│   ├── limits.py                ← Caps how many questions can be asked
│   │
│   ├── evals/                   ← Scores the AI's answers against the right ones
│   │
│   ├── tests/                   ← Automatic checks for the maths and the API
│   │
│   └── requirements.txt         ← Shopping list of Python libraries needed to run
│
├── frontend/                    ← The React website
│   └── src/
│       ├── App.js               ← The main page — handles tabs, fetches data
│       ├── App.css              ← All the visual styling (colours, fonts, layout)
│       ├── api.js               ← Knows how to talk to the backend (sends requests)
│       └── components/
│           ├── FactoryOverview.js  ← The overview tab with charts and summary table
│           ├── WorkerTable.js      ← The workers tab with filterable table
│           ├── AskPanel.js         ← The question and answer tab
│           ├── StationTable.js     ← The workstations tab with filterable table
│           └── IngestPanel.js      ← The event ingestion & reseed tab
│
├── docker-compose.yml           ← The "launch script" — starts both the backend
│                                  and frontend together with one command
└── README.md                    ← Technical documentation for developers
```

---

## What Happens When You Run It

1. You type `docker-compose up --build` in the terminal
2. Docker starts a Postgres database and Redis, and builds the backend (Python + Flask) and frontend (React + nginx) containers
3. The backend starts up → creates the database → fills it with 3 days of fake camera data (so the dashboard isn't empty on first load)
4. You open `http://localhost:3000` in a browser
5. The dashboard loads, calls the backend APIs, gets the metrics, and displays them
6. Every 30 seconds it silently re-fetches and updates the numbers

---

## The Four "What Would You Do In Real Life" Questions

The assessment also asked how this system would handle real-world challenges. Here's what those mean in plain English:

### Q1 — What if you update the AI camera model?

In real life, the AI model on the camera gets improved over time (better accuracy, recognises more situations). The question is: how do you track *which version* of the model produced which data?

**Answer:** Add a `model_version` label to every event. That way you can compare "did production accuracy improve after we updated from v1 to v2?" and also safely run old and new models side by side during a changeover.

---

### Q2 — How do you know if the camera AI is going wrong?

Over time, conditions change — lighting shifts with seasons, workers get new uniforms, cameras get dusty. The AI starts making more mistakes without anyone realising.

**Answer:** Watch for warning signs automatically:
- Average confidence scores start dropping (AI is less sure of itself)
- The ratio of "working" vs "idle" events changes dramatically for no obvious reason
- The units counted by the camera don't match what the physical counter on the machine says

When any of these drift past a threshold, send an alert to the team.

---

### Q3 — When do you retrain the AI model?

When the warning signs above appear, or on a fixed schedule (e.g. every month), you collect new examples of video + correct labels (a human watches and says "yes this is working, this is idle"), train an improved model, test it, and then gradually roll it out to cameras.

**Answer:** The cycle is: detect drift → collect new labelled examples → train new version → test → slowly roll out to a small number of cameras first → if it's better, roll out to all cameras.

---

### Q4 — What if the factory grows from 5 cameras to 100+ cameras or multiple factory sites?

**5 cameras (now):** The current setup (one Postgres database, one server) is totally fine.

**100+ cameras (one site):** Recalculating everything on each request gets too slow, so you'd store running totals. You'd also add a "message queue" (like a holding room for events) so the cameras don't overwhelm the server during busy periods.

**Multiple factory sites:** Each factory gets its own database. A central dashboard pulls data from all sites and lets managers filter by factory. Data flows from each factory's local system up to a central cloud system.

---

## Summary in One Paragraph

This project simulates what an AI-powered factory monitoring system looks like in practice. AI cameras watch 6 workers across 6 stations and send short messages describing what each worker is doing every few minutes. A Python backend receives those messages, saves them to a database, and does the math to figure out how productive each worker and station is. A React website displays all those numbers in a clean dashboard with charts, tables, and colour-coded indicators. The whole thing runs with one Docker command, starts pre-loaded with realistic fake data, and auto-refreshes every 30 seconds.
