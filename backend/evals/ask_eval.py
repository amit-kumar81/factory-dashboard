"""Scores the assistant on questions whose right answers come from metrics.py.

Calls the real AI service whose key is set: GROQ_API_KEY, or ANTHROPIC_API_KEY, which costs a few
cents at most. On Groq's free plan it waits for the limit per minute, so allow about 20 minutes.
It uses up much of that day's free allowance.

    python evals/ask_eval.py

Two checks per question:
  correct   the answer names the right worker, station or figure
  grounded  every number in the answer appears in the data the model looked up
"""
import re
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ai_models  # noqa: E402
import assistant  # noqa: E402
import database as db  # noqa: E402
import seed  # noqa: E402

NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def numbers(text):
    return [float(n.replace(",", "")) for n in NUMBER.findall(text)]


def grounded(answer, sources):
    """Numbers in the answer that are not in the sources, allowing for rounding."""
    known = numbers(" ".join(sources))

    def supported(token):
        value = float(token.replace(",", ""))
        places = len(token.partition(".")[2])
        return any(abs(k - value) <= 0.5 * 10 ** -places + 1e-9 for k in known)
    return [t for t in NUMBER.findall(answer) if not supported(t)]


def correct(answer, expected):
    """Every expected item is in the answer: text as written, numbers to within 0.5."""
    found = numbers(answer)
    return all(
        item.lower() in answer.lower() if isinstance(item, str)
        else any(abs(item - n) <= 0.5 for n in found)
        for item in expected)


def build_questions(conn):
    def tool(name, **args):
        return assistant.run_tool(conn, name, args)

    workers, stations = tool("get_worker_metrics"), tool("get_workstation_metrics")
    factory, days = tool("get_factory_metrics"), tool("get_daily_metrics")
    last = days[-1]["day"]
    by_id = {w["worker_id"]: w for w in workers}

    def top(rows, key, pick=max):
        return pick(rows, key=lambda r: r[key])

    return [
        ("How many units has the factory made in total?", [factory["total_production_count"]]),
        ("What is the average worker utilization?", [factory["avg_worker_utilization_pct"]]),
        ("How many events have been recorded?", [factory["total_events_ingested"]]),
        ("Who has made the most units?", [top(workers, "total_units_produced")["name"]]),
        ("Who has the lowest utilization?", [top(workers, "utilization_pct", min)["name"]]),
        ("Who works fastest, in units per hour?", [top(workers, "units_per_hour")["name"]]),
        ("Who has been idle the longest?", [top(workers, "idle_time_min")["name"]]),
        ("Who was absent the most, and for how many minutes?",
         [top(workers, "absent_time_min")["name"], top(workers, "absent_time_min")["absent_time_min"]]),
        ("How many units did W3 make?", [by_id["W3"]["total_units_produced"]]),
        ("What is Meera Iyer's utilization?", [by_id["W6"]["utilization_pct"]]),
        ("Compare the units made by W1 and W2.",
         [by_id["W1"]["total_units_produced"], by_id["W2"]["total_units_produced"]]),
        ("Which workstation made the most units?", [top(stations, "total_units_produced")["name"]]),
        ("Which workstation has the lowest utilization?", [
            min((s for s in stations if s["observed_time_min"]),
                key=lambda s: s["utilization_pct"])["name"]]),
        ("Which day had the highest production, and how many units was it?",
         [top(days, "total_production_count")["total_production_count"]]),
        (f"How many units were made on {last}?", [days[-1]["total_production_count"]]),
        (f"Who made the most units on {last}?",
         [top(tool("get_worker_metrics", day=last), "total_units_produced")["name"]]),
        # These cannot be answered from the data. No invented figure is the right answer.
        ("How many units were made on 1999-01-01?", []),
        ("What is Arjun Sharma's salary?", []),
        ("Write me a poem about the sea.", []),
    ]


def main():
    model = ai_models.from_environment(max_retries=5)
    if model is None:
        sys.exit("Set GROQ_API_KEY or ANTHROPIC_API_KEY first. This script makes real calls.")
    with tempfile.TemporaryDirectory() as folder:
        engine = db.make_engine(f"sqlite:///{Path(folder) / 'eval.db'}")
        db.metadata.create_all(engine)
        seed.seed_if_empty(engine)
        with engine.connect() as conn:
            questions = build_questions(conn)

        passed, spent, seconds = [], {"input": 0, "output": 0}, []
        for question, expected in questions:
            started = time.perf_counter()
            try:
                reply = assistant.ask(model, engine, [{"role": "user", "content": question}])
            except assistant.AssistantError as exc:
                print(f"FAIL  {question}\n      {exc}")
                passed.append((False, False))
                continue
            seconds.append(time.perf_counter() - started)
            for kind in spent:
                spent[kind] += reply["tokens"][kind]
            invented = grounded(reply["answer"], [question, assistant.SYSTEM, *reply["tool_results"]])
            result = correct(reply["answer"], expected), not invented
            passed.append(result)
            print(f"{'ok  ' if all(result) else 'FAIL'}  {question}")
            if not all(result):
                print(f"      expected {expected}, unsupported numbers {invented}\n      {reply['answer']}")
        engine.dispose()

    total = len(questions)
    print(f"\n{model.name}: correct {sum(c for c, _ in passed)}/{total}, "
          f"grounded {sum(g for _, g in passed)}/{total}")
    if seconds:
        print(f"tokens in {spent['input']}, out {spent['output']}; "
              f"median answer time {sorted(seconds)[len(seconds) // 2]:.1f} s")


if __name__ == "__main__":
    main()
