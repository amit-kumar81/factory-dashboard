"""The real Claude and Groq SDKs run here against a scripted server, so nothing is sent or billed.

Tests that use `ask` run once for each service.
"""
import json

import anthropic
import groq
import httpx
import httpx2
import pytest

import assistant
import database as db
from ai_models import ClaudeModel, GroqModel, from_environment
from limits import MemoryLimiter
from main import create_app


class ScriptedClaude:
    """Replies with the given responses in order and keeps the requests it received."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []
        self.model = ClaudeModel(anthropic.Anthropic(
            api_key="not-a-real-key", max_retries=0,
            http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(self.handle))))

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

    def results(self):
        """The tool results in the second request, as (call id, text, marked as failed)."""
        return [(x["tool_use_id"], x["content"], x.get("is_error", False))
                for x in self.requests[1]["messages"][-1]["content"]]

    def conversation(self):
        return self.requests[0]["messages"]


class ScriptedGroq(ScriptedClaude):
    """Takes the same scripted replies and sends them in Groq's format."""

    FINISH = {"end_turn": "stop", "tool_use": "tool_calls", "max_tokens": "length"}

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []
        self.model = GroqModel(groq.Groq(
            api_key="not-a-real-key", max_retries=0,
            http_client=httpx.Client(transport=httpx.MockTransport(self.handle))))

    def handle(self, request):
        self.requests.append(json.loads(request.content))
        reply = self.replies.pop(0)
        if reply == "bad call":
            return self.bad_call()
        if isinstance(reply, int):
            return httpx.Response(reply, json={"error": {"message": "internal detail"}})
        stop_reason, content = reply
        if not self.calls_fit_the_schema(content):
            return self.bad_call()
        message = {"role": "assistant", "reasoning": "thinking",
                   "content": "".join(b["text"] for b in content if b["type"] == "text") or None}
        calls = [{"id": b["id"], "type": "function", "function": {
                     "name": b["name"],
                     "arguments": b["input"] if isinstance(b["input"], str) else json.dumps(b["input"])}}
                 for b in content if b["type"] == "tool_use"]
        if calls:
            message["tool_calls"] = calls
        return httpx.Response(200, json={
            "id": "chat_test", "object": "chat.completion", "created": 0, "model": "test",
            "choices": [{"index": 0, "message": message, "logprobs": None,
                         "finish_reason": self.FINISH[stop_reason]}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}})

    @staticmethod
    def bad_call():
        return httpx.Response(400, json={"error": {
            "message": "internal detail", "code": "tool_use_failed"}})

    def calls_fit_the_schema(self, content):
        """Groq itself rejects a null argument unless the tool's schema allows null."""
        tools = {t["function"]["name"]: t["function"] for t in self.requests[-1]["tools"]}
        return all(
            value is not None or "null" in tools[b["name"]]["parameters"]["properties"][key]["type"]
            for b in content if b["type"] == "tool_use" and isinstance(b["input"], dict)
            for key, value in b["input"].items())

    def results(self):
        return [(m["tool_call_id"], m["content"], m["content"].startswith("Error: "))
                for m in self.requests[1]["messages"] if m["role"] == "tool"]

    def conversation(self):
        system, *rest = self.requests[0]["messages"]
        assert system["role"] == "system"
        return rest


def text(value):
    return "end_turn", [{"type": "text", "text": value}]


def call(*calls):
    return "tool_use", [{"type": "tool_use", "id": f"toolu_{i}", "name": name, "input": args}
                        for i, (name, args) in enumerate(calls)]


@pytest.fixture(params=[ScriptedClaude, ScriptedGroq])
def ask(tmp_path, request):
    """Ask one question of an app whose model gives the scripted replies."""
    def run(*replies, body=None):
        ai = request.param(*replies)
        app = create_app(f"sqlite:///{tmp_path / 'ai.db'}", ai_model=ai.model).test_client()
        body = body or {"messages": [{"role": "user", "content": "How are we doing?"}]}
        return app.post("/assistant/ask", json=body), ai, app
    return run


def test_the_model_gets_the_same_figures_as_the_dashboard(ask):
    r, ai, app = ask(call(("get_worker_metrics", {}), ("get_factory_metrics", {})), text("Fine."))
    assert r.status_code == 200
    assert r.json == {"answer": "Fine.", "tools": [
        {"name": "get_worker_metrics", "input": {}}, {"name": "get_factory_metrics", "input": {}}]}

    # Both results go back together, matched to the calls.
    results = ai.results()
    assert [call_id for call_id, _, _ in results] == ["toolu_0", "toolu_1"]
    assert json.loads(results[0][1])["rows"] == app.get("/metrics/workers").json
    factory = app.get("/metrics/factory").json
    assert json.loads(results[1][1])["total_production_count"] == factory["total_production_count"]


def test_the_backend_does_the_ranking(ask):
    _, ai, app = ask(call(("get_worker_metrics", {}), ("get_workstation_metrics", {}),
                          ("get_daily_metrics", {})), text("Fine."))
    workers, stations, days = (
        json.loads(content)["rankings_highest_first"] for _, content, _ in ai.results())
    rows = sorted(app.get("/metrics/workers").json, key=lambda w: -w["units_per_hour"])
    assert workers["units_per_hour"] == [
        f"{w['name']} ({w['worker_id']}): {w['units_per_hour']}" for w in rows]
    assert "(S" in stations["utilization_pct"][-1]
    assert days["total_production_count"][0].startswith("20")


def test_a_rate_without_any_time_behind_it_is_not_ranked():
    rows = [{"worker_id": "W1", "name": "A", "active_time_min": 0, "idle_time_min": 0,
             "utilization_pct": 0.0, "units_per_hour": 0.0},
            {"worker_id": "W2", "name": "B", "active_time_min": 30, "idle_time_min": 30,
             "utilization_pct": 50.0, "units_per_hour": 8.0}]
    ranked = assistant.with_rankings(rows)["rankings_highest_first"]
    assert ranked["utilization_pct"] == ["B (W2): 50.0"]
    assert ranked["units_per_hour"] == ["B (W2): 8.0"]
    assert ranked["idle_time_min"] == ["B (W2): 30", "A (W1): 0"]


def test_thin_spaces_become_normal_ones(ask):
    r, _, _ = ask(text("At\u202f24.31\u202funits/hr."))
    assert r.json["answer"] == "At 24.31 units/hr."


def test_daily_figures_add_up_to_the_total(ask):
    r, ai, app = ask(call(("get_daily_metrics", {})), text("Three days."))
    days = json.loads(ai.results()[0][1])["rows"]
    assert len(days) >= 3
    total = app.get("/metrics/factory").json["total_production_count"]
    assert sum(d["total_production_count"] for d in days) == total

    r, ai, _ = ask(call(("get_factory_metrics", {"day": days[0]["day"]})), text("One day."))
    one = json.loads(ai.results()[0][1])
    assert one["total_production_count"] == days[0]["total_production_count"]


@pytest.mark.parametrize("name,args", [
    ("get_worker_metrics", {"day": "yesterday"}), ("get_worker_metrics", {"day": 5}),
    ("get_factory_metrics", {"day": "1999-01-01"}), ("drop_tables", {}),
])
def test_a_bad_tool_call_is_reported_to_the_model(ask, name, args):
    r, ai, _ = ask(call((name, args)), text("Sorry, no data for that."))
    assert r.status_code == 200
    assert ai.results()[0][2]


@pytest.mark.parametrize("reply", [
    429, 500, 401, ("max_tokens", [{"type": "text", "text": "The to"}]),
    ("end_turn", []),
])
def test_model_failures_become_a_clean_error(ask, reply):
    r, _, _ = ask(reply)
    assert r.status_code == 502
    assert r.json["error"] and "internal detail" not in r.json["error"]


def test_claude_declining_is_a_clean_error():
    with pytest.raises(assistant.AssistantError, match="declined"):
        ScriptedClaude(("refusal", [])).model.reply("", [], [Q])


@pytest.mark.parametrize("arguments", ["{not json", "[1]", '"x"'])
def test_unreadable_groq_arguments_are_reported_to_the_model(tmp_path, arguments):
    ai = ScriptedGroq(call(("get_factory_metrics", arguments)), text("Sorry."))
    app = create_app(f"sqlite:///{tmp_path / 'ai.db'}", ai_model=ai.model).test_client()
    assert app.post("/assistant/ask", json={"messages": [Q]}).status_code == 200
    assert ai.results()[0][2]


def test_a_null_day_covers_all_the_data(tmp_path):
    ai = ScriptedGroq(call(("get_factory_metrics", {"day": None})), text("2246 units."))
    app = create_app(f"sqlite:///{tmp_path / 'ai.db'}", ai_model=ai.model).test_client()
    r = app.post("/assistant/ask", json={"messages": [Q]})
    assert r.json["tools"] == [{"name": "get_factory_metrics", "input": {}}]
    total = app.get("/metrics/factory").json["total_production_count"]
    assert json.loads(ai.results()[0][1])["total_production_count"] == total


@pytest.mark.parametrize("replies,status", [
    (["bad call", text("Fine.")], 200), (["bad call", "bad call"], 502),
])
def test_a_rejected_groq_call_is_tried_once_more(tmp_path, replies, status):
    ai = ScriptedGroq(*replies)
    app = create_app(f"sqlite:///{tmp_path / 'ai.db'}", ai_model=ai.model).test_client()
    r = app.post("/assistant/ask", json={"messages": [Q]})
    assert r.status_code == status and "internal detail" not in r.text
    assert len(ai.requests) == 2


def test_groq_gets_its_own_tool_call_back():
    ai = ScriptedGroq(call(("get_factory_metrics", {})))
    message = ai.model.reply("", assistant.TOOLS, [Q]).message
    assert set(message) == {"role", "reasoning", "tool_calls"}
    assert message["tool_calls"][0]["id"] == "toolu_0"


@pytest.mark.parametrize("env,kind,name", [
    ({}, type(None), None),
    ({"GROQ_API_KEY": "x"}, GroqModel, "openai/gpt-oss-120b"),
    ({"ANTHROPIC_API_KEY": "x"}, ClaudeModel, "claude-haiku-5-5"),
    ({"ANTHROPIC_API_KEY": "x", "GROQ_API_KEY": "x"}, ClaudeModel, "claude-haiku-5-5"),
    ({"GROQ_API_KEY": "x", "ASSISTANT_MODEL": "other"}, GroqModel, "other"),
    ({"GROQ_API_KEY": "", "ANTHROPIC_API_KEY": ""}, type(None), None),
])
def test_the_key_decides_which_service_is_used(monkeypatch, env, kind, name):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    model = from_environment()
    assert isinstance(model, kind) and getattr(model, "name", None) == name


def test_the_model_cannot_loop_forever(ask):
    r, ai, _ = ask(*[call(("get_factory_metrics", {}))] * 20)
    assert r.status_code == 502
    assert len(ai.requests) == assistant.MAX_ROUNDS


Q = {"role": "user", "content": "Who is fastest?"}
A = {"role": "assistant", "content": "Priya Nair (W2)."}


@pytest.mark.parametrize("messages", [
    None, [], "hi", ["hi"], [A], [Q, A], [Q, Q], [{**Q, "role": "system"}], [{**Q, "content": " "}],
    [{**Q, "content": "x" * 501}], [{**Q, "content": [{"type": "text", "text": "hi"}]}],
    [Q, A] * 6 + [Q],
])
def test_bad_conversations_are_rejected_before_the_model_is_called(ask, messages):
    r, ai, _ = ask(body={"messages": messages})
    assert r.status_code == 400
    assert ai.requests == []


def test_follow_up_questions_keep_the_conversation(ask):
    r, ai, _ = ask(text("She made 100 units."), body={"messages": [Q, A, Q]})
    assert r.status_code == 200
    assert ai.conversation() == [Q, A, Q]


def test_daily_question_limit(tmp_path, monkeypatch):
    monkeypatch.setenv("QUESTIONS_PER_DAY", "2")
    ai = ScriptedClaude(text("1"), text("2"), text("3"))
    app = create_app(f"sqlite:///{tmp_path / 'ai.db'}", ai_model=ai.model).test_client()
    codes = [app.post("/assistant/ask", json={"messages": [Q]}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    assert len(ai.requests) == 2


def test_one_visitor_cannot_use_up_the_day(tmp_path, monkeypatch):
    monkeypatch.setattr("main.MemoryLimiter", lambda: MemoryLimiter(clock=lambda: 0))
    ai = ScriptedClaude(*[text("ok")] * 11)
    app = create_app(f"sqlite:///{tmp_path / 'ai.db'}", ai_model=ai.model).test_client()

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
    assert client.get("/assistant").json == {"enabled": False, "recorded": False}
    assert client.post("/assistant/ask", json={"messages": [Q]}).status_code == 503
    assert client.get("/metrics/factory").status_code == 200


def test_every_offered_tool_works(tmp_path):
    create_app(f"sqlite:///{tmp_path / 'ai.db'}")
    with db.make_engine(f"sqlite:///{tmp_path / 'ai.db'}").connect() as conn:
        for tool in assistant.TOOLS:
            assert assistant.run_tool(conn, tool["name"], {})
