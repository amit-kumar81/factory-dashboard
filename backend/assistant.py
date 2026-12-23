"""Answers questions about the factory in plain language.

The model never sees the raw events and never does the arithmetic. It picks from the
read-only tools below, which call metrics.py, so its figures are the dashboard's figures.
"""
import json
import logging
from datetime import date, timezone

import anthropic

import database as db
import metrics

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "claude-haiku-5-5"
MAX_ROUNDS = 6  # model calls per question
MAX_MESSAGES = 11  # 5 earlier exchanges plus the new question
MAX_QUESTION_CHARS = 500
MAX_REPLY_CHARS = 8000

SYSTEM = """\
You answer questions about a factory for its shift manager, inside a productivity dashboard.

Get every figure from the tools. Never estimate one, work one out yourself or answer from \
memory. If the tools cannot answer the question, say so and say what you can answer instead. \
If someone asks about anything other than this factory's data, say in one sentence that you \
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
Priya Nair (W2)."""

_DAY = {
    "type": "string",
    "description": "Only this day, as YYYY-MM-DD. Leave out to cover all the data.",
}


def _schema(**properties):
    return {"type": "object", "properties": properties, "additionalProperties": False}


TOOLS = [
    {
        "name": "get_factory_metrics",
        "description": "Totals and averages for the whole factory, and the first and last "
                       "event times. Use it to find out which dates have data.",
        "input_schema": _schema(day=_DAY),
    },
    {
        "name": "get_worker_metrics",
        "description": "Active, idle and absent minutes, utilization, units and units per hour "
                       "for every worker. Use it to look up, rank or compare workers.",
        "input_schema": _schema(day=_DAY),
    },
    {
        "name": "get_workstation_metrics",
        "description": "Occupied and observed minutes, utilization, units, throughput per hour "
                       "and number of workers for every workstation.",
        "input_schema": _schema(day=_DAY),
    },
    {
        "name": "get_daily_metrics",
        "description": "The factory totals for each day that has data. Use it for trends and "
                       "to compare days.",
        "input_schema": _schema(),
    },
]


class AssistantError(Exception):
    """The question could not be answered. The message is safe to show to the user."""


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


def _tool_result(engine, call):
    result = {"type": "tool_result", "tool_use_id": call.id}
    try:
        with engine.connect() as conn:
            output = run_tool(conn, call.name, call.input)
    except ValueError as exc:
        return {**result, "content": str(exc), "is_error": True}
    return {**result, "content": json.dumps(output, default=str)}


def ask(client, engine, messages, model=DEFAULT_MODEL):
    """Answer the last message. Returns the answer, the tools used and the tokens spent."""
    messages = list(messages)
    system = f"{SYSTEM}\n\nToday is {db.utc_now().date()}."
    used, results = [], []
    tokens = {"input": 0, "output": 0}
    for _ in range(MAX_ROUNDS):
        try:
            response = client.messages.create(
                model=model,
                max_tokens=4000,  # includes the model's thinking
                output_config={"effort": "low"},
                cache_control={"type": "ephemeral"},
                system=system,
                tools=TOOLS,
                messages=messages,
            )
        except anthropic.RateLimitError as exc:
            logger.warning("Claude API rate limit: %s", exc)
            raise AssistantError("The assistant is busy. Try again in a minute.") from exc
        except anthropic.APIStatusError as exc:
            logger.error("Claude API returned %s: %s", exc.status_code, exc)
            raise AssistantError("The assistant is not available right now.") from exc
        except anthropic.APIConnectionError as exc:
            logger.error("Could not reach the Claude API: %s", exc)
            raise AssistantError("The assistant is not available right now.") from exc

        u = response.usage
        tokens["input"] += (u.input_tokens + (u.cache_read_input_tokens or 0)
                            + (u.cache_creation_input_tokens or 0))
        tokens["output"] += u.output_tokens

        if response.stop_reason == "end_turn":
            answer = "".join(b.text for b in response.content if b.type == "text").strip()
            if not answer:
                raise AssistantError("The assistant gave no answer. Try rephrasing the question.")
            return {"answer": answer, "tools": used, "tool_results": results, "tokens": tokens}
        if response.stop_reason == "refusal":
            raise AssistantError("The assistant declined to answer that question.")
        if response.stop_reason != "tool_use":
            logger.error("Unexpected stop reason: %s", response.stop_reason)
            raise AssistantError("The assistant could not finish its answer. Try a simpler question.")

        calls = [b for b in response.content if b.type == "tool_use"]
        outputs = [_tool_result(engine, call) for call in calls]
        used += [{"name": call.name, "input": call.input} for call in calls]
        results += [o["content"] for o in outputs]
        messages += [{"role": "assistant", "content": response.content},
                     {"role": "user", "content": outputs}]
    logger.error("No answer after %s model calls", MAX_ROUNDS)
    raise AssistantError("The assistant could not finish its answer. Try a simpler question.")
