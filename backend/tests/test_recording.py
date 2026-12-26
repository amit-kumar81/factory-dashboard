"""What the assistant sends to AgentTrace, and that it never gets in the way."""
import json
import time

import agenttrace
import pytest
from test_assistant import A, Q, ScriptedGroq, call, text

from evals.replay_tests import replay
from main import create_app

ANSWER = text("Meera Iyer (W6) made the most.")


@pytest.fixture(autouse=True)
def stop_recording():
    yield
    agenttrace.flush()
    agenttrace.init()


@pytest.fixture
def ask(tmp_path):
    def run(*replies, messages=(Q,)):
        app = create_app(f"sqlite:///{tmp_path / 'ai.db'}", ai_model=ScriptedGroq(*replies).model)
        return app.test_client().post("/assistant/ask", json={"messages": list(messages)})
    return run


@pytest.fixture
def recorded(tmp_path):
    path = tmp_path / "runs.jsonl"
    agenttrace.init(file=path)

    def read():
        assert agenttrace.flush()
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    return read


def test_the_question_data_and_answer_are_recorded(ask, recorded):
    ask(call(("get_worker_metrics", {}), ("get_factory_metrics", {"day": "1999-01-01"})), ANSWER)
    [run] = recorded()
    assert run["question"] == Q["content"]
    assert run["answer"] == "Meera Iyer (W6) made the most."
    workers, factory = run["steps"]
    assert workers["tool"] == "get_worker_metrics"
    assert len(workers["result"]["rows"]) == 6
    assert "rankings_highest_first" in workers["result"]
    assert factory["inputs"] == {"args": {"day": "1999-01-01"}}
    assert "no events" in factory["result"]["error"]


def test_a_follow_up_is_recorded_with_its_conversation(ask, recorded):
    ask(ANSWER, messages=[Q, A, Q])
    assert recorded()[0]["question"] == [Q, A, Q]


def test_a_failed_question_is_recorded(ask, recorded):
    assert ask(500).status_code == 502
    assert recorded()[0]["error"].startswith("AssistantError")


@pytest.mark.parametrize("messages", [[Q], [Q, A, Q]])
def test_a_saved_run_can_be_replayed_without_the_database(ask, recorded, monkeypatch, messages):
    lookup = call(("get_worker_metrics", {}), ("get_factory_metrics", {"day": "1999-01-01"}))
    ask(lookup, ANSWER, messages=messages)
    [run] = recorded()
    sent = []

    def server(method, path, body=None):
        if method == "GET":
            return [{"run_id": "1", "question": run["question"], "steps": run["steps"]}]
        sent.append(body)
        return {"status": "passed", "checks": []}
    monkeypatch.setattr("agenttrace._sender.request", server)

    ai = ScriptedGroq(lookup, ANSWER)
    assert replay(ai.model)
    assert sent[0]["error"] is None
    assert sent[0]["answer"] == run["answer"]
    # The model saw the saved data, and the failed lookup failed again.
    assert json.loads(ai.results()[0][1]) == run["steps"][0]["result"]
    assert ai.results()[1][2]


def test_the_assistant_still_answers_quickly_when_agenttrace_is_down(ask, monkeypatch):
    monkeypatch.setenv("AGENTTRACE_KEY", "test-key")
    monkeypatch.setenv("AGENTTRACE_URL", "http://10.255.255.1")  # never replies
    started = time.perf_counter()
    r = ask(call(("get_factory_metrics", {})), ANSWER)
    assert r.status_code == 200
    assert time.perf_counter() - started < 5


@pytest.mark.parametrize("key,recording", [("", False), ("test-key", True)])
def test_visitors_are_told_about_recording(tmp_path, monkeypatch, key, recording):
    monkeypatch.setenv("AGENTTRACE_KEY", key)
    app = create_app(f"sqlite:///{tmp_path / 'ai.db'}", ai_model=ScriptedGroq().model)
    assert app.test_client().get("/assistant").json == {"enabled": True, "recorded": recording}
