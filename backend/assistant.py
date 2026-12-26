"""Answers questions about the factory in plain language.

The model never sees the raw events and never does the arithmetic. It picks from the
read-only tools below, which call metrics.py, so its figures are the dashboard's figures.
"""
import json
import logging
import os
import re
from datetime import date, timezone

import agenttrace

import database as db
import metrics
from ai_models import UNFINISHED, AssistantError

logger = logging.getLogger(__name__)

MAX_ROUNDS = 6  # model calls per question
MAX_MESSAGES = 11  # 5 earlier exchanges plus the new question
MAX_QUESTION_CHARS = 500
MAX_REPLY_CHARS = 8000
AGENTTRACE_URL = "https://agenttrace-th7j.onrender.com"
# Some models put these around numbers, and many fonts draw them with no visible width.
THIN_SPACES = re.compile("[\u00a0\u2000-\u200a\u202f]")

SYSTEM = """\
You answer questions about a factory for its shift manager, inside a productivity dashboard.

Get every figure from the tools. Never estimate one, work one out yourself or answer from \
memory. If the tools cannot answer the question, say so and say what you can answer instead. \
For most, least, best, worst or any order, read rankings_highest_first; do not compare the \
rows yourself. If someone asks about anything other than this factory's data, say in one sentence that you \
only cover the factory.

What the figures mean:
- Worker utilization is working time / (working + idle). Absent time is left out.
- Units per hour is units / working hours.
- Station utilization is time with someone working there / time the station was observed.
- Days are UTC calendar days.

The data is simulated, so do not guess at reasons behind a figure. Do not judge a person's \
character or recommend discipline; describe the figures.

Answer in plain text without Markdown, in at most four sentences unless asked for a summary. \
Give the figures you relied on, with units, and use names together with ids, such as \
Priya Nair (W2). Do not mention field names or tools. If a figure covers only one day, say \
which day."""

_DAY = {
    # Some models send null for "no day", and Groq rejects a call that breaks the schema.
    "type": ["string", "null"],
    "description": "Only this day, as YYYY-MM-DD. Leave out to cover all the data, which is "
                   "right unless the question names a day.",
}


def _schema(**properties):
    return {"type": "object", "properties": properties, "additionalProperties": False}


TOOLS = [
    {
        "name": "get_factory_metrics",
        "description": "Totals and averages for the whole factory, and the first and last "
                       "event times. Use it to find out which dates have data.",
        "parameters": _schema(day=_DAY),
    },
    {
        "name": "get_worker_metrics",
        "description": "Active, idle and absent minutes, utilization, units and units per hour "
                       "for every worker. Use it to look up, rank or compare workers.",
        "parameters": _schema(day=_DAY),
    },
    {
        "name": "get_workstation_metrics",
        "description": "Occupied and observed minutes, utilization, units, throughput per hour "
                       "and number of workers for every workstation.",
        "parameters": _schema(day=_DAY),
    },
    {
        "name": "get_daily_metrics",
        "description": "The factory totals for each day that has data. Use it for trends and "
                       "to compare days.",
        "parameters": _schema(),
    },
]


def parse_messages(data):
    """Check the conversation sent by the browser. Raises ValueError with a readable message."""
    messages = data.get("messages") if isinstance(data, dict) else None
    if not isinstance(messages, list) or not messages:
        raise ValueError("messages must be a non-empty list")
    if len(messages) > MAX_MESSAGES:
        raise ValueError(f"Send at most {MAX_MESSAGES} messages")
    clean = []
    for i, m in enumerate(messages):
        role = "assistant" if i % 2 else "user"
        text = m.get("content") if isinstance(m, dict) else None
        if not isinstance(text, str) or not text.strip() or m.get("role") != role:
            raise ValueError("messages must be text, alternating user and assistant")
        limit = MAX_REPLY_CHARS if i % 2 else MAX_QUESTION_CHARS
        if len(text) > limit:
            raise ValueError(f"Keep each question under {limit} characters")
        clean.append({"role": role, "content": text.strip()})
    if clean[-1]["role"] != "user":
        raise ValueError("The last message must be a question")
    return clean


def _day_of(event):
    return event["timestamp"].astimezone(timezone.utc).date()


def run_tool(conn, name, args):
    """Run one tool. Raises ValueError, which the model sees, when the input is unusable."""
    events = db.load_events(conn)
    if name == "get_daily_metrics":
        workers = db.list_workers(conn)
        by_day = {}
        for e in events:
            by_day.setdefault(_day_of(e), []).append(e)
        return [{"day": day.isoformat(), **metrics.factory_metrics(workers, rows)}
                for day, rows in sorted(by_day.items())]

    if args.get("day"):
        try:
            day = date.fromisoformat(args["day"])
        except (TypeError, ValueError):
            raise ValueError("day must look like 2026-01-31") from None
        events = [e for e in events if _day_of(e) == day]
        if not events:
            raise ValueError(f"There are no events on {day}. "
                             "Call get_factory_metrics without a day to see the dates covered.")

    if name == "get_factory_metrics":
        return metrics.factory_metrics(db.list_workers(conn), events)
    if name == "get_worker_metrics":
        return metrics.worker_metrics(db.list_workers(conn), events)
    if name == "get_workstation_metrics":
        return metrics.station_metrics(db.list_workstations(conn), events)
    raise ValueError(f"Unknown tool: {name}")


# What can be ranked, and the time each rate needs before it means anything.
_RANKED = {
    "active_time_min": (), "idle_time_min": (), "absent_time_min": (),
    "total_units_produced": (),
    "utilization_pct": ("active_time_min", "idle_time_min", "observed_time_min"),
    "units_per_hour": ("active_time_min",),
    "occupancy_time_min": (), "observed_time_min": (),
    "throughput_rate_per_hour": ("occupancy_time_min",),
    "total_productive_time_min": (), "total_idle_time_min": (), "total_production_count": (),
    "avg_production_rate_per_hour": ("total_productive_time_min",),
    "avg_worker_utilization_pct": ("total_productive_time_min", "total_idle_time_min"),
}


def with_rankings(rows):
    """Add the order for every figure, because models misread close numbers in a list."""
    def label(row):
        return row.get("day") or f"{row['name']} ({row.get('worker_id') or row.get('station_id')})"

    rankings = {}
    for key, needs in _RANKED.items():
        ranked = [r for r in rows if key in r and (not needs or any(r.get(n) for n in needs))]
        if ranked:
            ranked.sort(key=lambda r: r[key], reverse=True)
            rankings[key] = [f"{label(r)}: {r[key]}" for r in ranked]
    return {"rows": rows, "rankings_highest_first": rankings}


def _run_call(engine, call):
    """Returns the text for the model and whether the call failed."""
    if call.error:
        return call.error, True

    def tool(args):
        try:
            with engine.connect() as conn:
                output = run_tool(conn, call.name, args)
        except ValueError as exc:
            return {"error": str(exc)}
        return with_rankings(output) if isinstance(output, list) else output

    tool.__name__ = call.name  # the name AgentTrace records
    output = agenttrace.tool(tool)(call.input)
    if "error" in output:
        return output["error"], True
    return json.dumps(output, default=str), False


def start_recording():
    """Send questions and answers to AgentTrace, if its key is set. Returns whether it is."""
    key = os.getenv("AGENTTRACE_KEY")
    if key:
        agenttrace.init(api_key=key, url=os.getenv("AGENTTRACE_URL") or AGENTTRACE_URL)
    return bool(key)


def ask(model, engine, messages):
    """Answer the last message. Returns the answer, the tools used and the tokens spent."""
    # A follow-up only makes sense with what came before it, so record the whole conversation.
    question = messages if len(messages) > 1 else messages[0]["content"]
    # Recording happens in the background and does nothing when it is not set up.
    with agenttrace.trace("factory-assistant", question) as run:
        reply = _answer(model, engine, messages)
        run.answer = reply["answer"]
        return reply


def _answer(model, engine, messages):
    messages = list(messages)
    system = f"{SYSTEM}\n\nToday is {db.utc_now().date()}."
    used, results = [], []
    tokens = {"input": 0, "output": 0}
    for _ in range(MAX_ROUNDS):
        reply = model.reply(system, TOOLS, messages)
        tokens["input"] += reply.tokens_in
        tokens["output"] += reply.tokens_out
        if not reply.calls:
            answer = THIN_SPACES.sub(" ", reply.text).strip()
            if not answer:
                raise AssistantError("The assistant gave no answer. Try rephrasing the question.")
            return {"answer": answer, "tools": used, "tool_results": results, "tokens": tokens}

        outputs = [(call, *_run_call(engine, call)) for call in reply.calls]
        used += [{"name": call.name, "input": call.input} for call in reply.calls]
        results += [text for _, text, _ in outputs]
        messages += [reply.message, *model.results(outputs)]
    logger.error("No answer after %s model calls", MAX_ROUNDS)
    raise AssistantError(UNFINISHED)
