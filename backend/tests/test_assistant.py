"""The real Anthropic SDK runs here against a scripted server, so nothing is sent or billed."""
import json

import anthropic
import httpx2
import pytest

import assistant
import database as db
from limits import MemoryLimiter
from main import create_app


class ScriptedClaude:
    """Replies with the given responses in order and keeps the requests it received."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []
        self.client = anthropic.Anthropic(
            api_key="not-a-real-key", max_retries=0,
            http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(self.handle)))

    def handle(self, request):
        self.requests.append(json.loads(request.content))
        reply = self.replies.pop(0)
        if isinstance(reply, int):
            return httpx2.Response(reply, json={
                "type": "error", "error": {"type": "api_error", "message": "internal detail"}})
        stop_reason, content = reply
        return httpx2.Response(200, json={
            "id": "msg_test", "type": "message", "role": "assistant", "model": "test",
            "content": content, "stop_reason": stop_reason, "stop_sequence": None,
            "usage": {"input_tokens": 10, "output_tokens": 5}})


def text(value):
    return "end_turn", [{"type": "text", "text": value}]


def call(*calls):
    return "tool_use", [{"type": "tool_use", "id": f"toolu_{i}", "name": name, "input": args}
                        for i, (name, args) in enumerate(calls)]


@pytest.fixture
def ask(tmp_path):
    """Ask one question of an app whose model gives the scripted replies."""
    def run(*replies, body=None):
        claude = ScriptedClaude(*replies)
        app = create_app(f"sqlite:///{tmp_path / 'ai.db'}", ai_client=claude.client).test_client()
        body = body or {"messages": [{"role": "user", "content": "How are we doing?"}]}
        return app.post("/assistant/ask", json=body), claude, app
    return run


def test_the_model_gets_the_same_figures_as_the_dashboard(ask):
    r, claude, app = ask(call(("get_worker_metrics", {}), ("get_factory_metrics", {})), text("Fine."))
    assert r.status_code == 200
    assert r.json == {"answer": "Fine.", "tools": [
        {"name": "get_worker_metrics", "input": {}}, {"name": "get_factory_metrics", "input": {}}]}

    # Both results go back together, matched to the calls.
    results = claude.requests[1]["messages"][-1]["content"]
    assert [x["tool_use_id"] for x in results] == ["toolu_0", "toolu_1"]
    assert json.loads(results[0]["content"]) == app.get("/metrics/workers").json
    factory = app.get("/metrics/factory").json
    assert json.loads(results[1]["content"])["total_production_count"] == factory["total_production_count"]


def test_daily_figures_add_up_to_the_total(ask):
    r, claude, app = ask(call(("get_daily_metrics", {})), text("Three days."))
    days = json.loads(claude.requests[1]["messages"][-1]["content"][0]["content"])
    assert len(days) >= 3
    total = app.get("/metrics/factory").json["total_production_count"]
    assert sum(d["total_production_count"] for d in days) == total

    r, claude, _ = ask(call(("get_factory_metrics", {"day": days[0]["day"]})), text("One day."))
    one = json.loads(claude.requests[1]["messages"][-1]["content"][0]["content"])
    assert one["total_production_count"] == days[0]["total_production_count"]


@pytest.mark.parametrize("name,args", [
    ("get_worker_metrics", {"day": "yesterday"}), ("get_worker_metrics", {"day": 5}),
    ("get_factory_metrics", {"day": "1999-01-01"}), ("drop_tables", {}),
])
def test_a_bad_tool_call_is_reported_to_the_model(ask, name, args):
    r, claude, _ = ask(call((name, args)), text("Sorry, no data for that."))
    assert r.status_code == 200
    assert claude.requests[1]["messages"][-1]["content"][0]["is_error"] is True


@pytest.mark.parametrize("reply", [
    429, 500, 401, ("refusal", []), ("max_tokens", [{"type": "text", "text": "The to"}]),
    ("end_turn", []),
])
def test_model_failures_become_a_clean_error(ask, reply):
    r, _, _ = ask(reply)
    assert r.status_code == 502
    assert r.json["error"] and "internal detail" not in r.json["error"]


def test_the_model_cannot_loop_forever(ask):
    r, claude, _ = ask(*[call(("get_factory_metrics", {}))] * 20)
    assert r.status_code == 502
    assert len(claude.requests) == assistant.MAX_ROUNDS


Q = {"role": "user", "content": "Who is fastest?"}
A = {"role": "assistant", "content": "Priya Nair (W2)."}


@pytest.mark.parametrize("messages", [
    None, [], "hi", ["hi"], [A], [Q, A], [Q, Q], [{**Q, "role": "system"}], [{**Q, "content": " "}],
    [{**Q, "content": "x" * 501}], [{**Q, "content": [{"type": "text", "text": "hi"}]}],
    [Q, A] * 6 + [Q],
])
def test_bad_conversations_are_rejected_before_the_model_is_called(ask, messages):
    r, claude, _ = ask(body={"messages": messages})
    assert r.status_code == 400
    assert claude.requests == []


def test_follow_up_questions_keep_the_conversation(ask):
    r, claude, _ = ask(text("She made 100 units."), body={"messages": [Q, A, Q]})
    assert r.status_code == 200
    assert claude.requests[0]["messages"] == [Q, A, Q]


def test_daily_question_limit(tmp_path, monkeypatch):
    monkeypatch.setenv("QUESTIONS_PER_DAY", "2")
    claude = ScriptedClaude(text("1"), text("2"), text("3"))
    app = create_app(f"sqlite:///{tmp_path / 'ai.db'}", ai_client=claude.client).test_client()
    codes = [app.post("/assistant/ask", json={"messages": [Q]}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    assert len(claude.requests) == 2


def test_one_visitor_cannot_use_up_the_day(tmp_path, monkeypatch):
    monkeypatch.setattr("main.MemoryLimiter", lambda: MemoryLimiter(clock=lambda: 0))
    claude = ScriptedClaude(*[text("ok")] * 11)
    app = create_app(f"sqlite:///{tmp_path / 'ai.db'}", ai_client=claude.client).test_client()

    def status(address):
        return app.post("/assistant/ask", json={"messages": [Q]},
                        headers={"X-Forwarded-For": f"{address}, 10.0.0.1"}).status_code
    assert [status("203.0.113.5") for _ in range(11)] == [200] * 10 + [429]
    assert status("203.0.113.6") == 200


def test_limit_starts_again_in_the_next_window():
    now = [0]
    limiter = MemoryLimiter(clock=lambda: now[0])
    assert [limiter.allow("x", 1, 60) for _ in range(2)] == [True, False]
    assert limiter.allow("y", 1, 60)
    now[0] = 60
    assert limiter.allow("x", 1, 60)


def test_without_a_key_the_rest_of_the_app_still_works(client):
    assert client.get("/assistant").json == {"enabled": False}
    assert client.post("/assistant/ask", json={"messages": [Q]}).status_code == 503
    assert client.get("/metrics/factory").status_code == 200


def test_every_offered_tool_works(tmp_path):
    create_app(f"sqlite:///{tmp_path / 'ai.db'}")
    with db.make_engine(f"sqlite:///{tmp_path / 'ai.db'}").connect() as conn:
        for tool in assistant.TOOLS:
            assert assistant.run_tool(conn, tool["name"], {})
