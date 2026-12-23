"""The two AI services the assistant can use, behind one small interface.

assistant.py decides what to ask and which tools exist. The classes here only translate that
to and from each service, so the rules and the figures are the same whichever one is used.
"""
import json
import logging
import os
from dataclasses import dataclass, field

import anthropic
import groq

logger = logging.getLogger(__name__)

BUSY = "The assistant has reached its limit for now. Try again in a few minutes."
UNAVAILABLE = "The assistant is not available right now."
UNFINISHED = "The assistant could not finish its answer. Try a simpler question."


class AssistantError(Exception):
    """The question could not be answered. The message is safe to show to the user."""


@dataclass
class ToolCall:
    id: str
    name: str
    input: dict
    error: str = ""  # set when the model's request could not be read


@dataclass
class Reply:
    message: dict  # goes back to the service unchanged in the next request
    text: str = ""
    calls: list = field(default_factory=list)  # empty when this is the final answer
    tokens_in: int = 0
    tokens_out: int = 0


def _guard(sdk, service, request, retry_bad_call=False):
    """Run a request and turn the SDK's errors into messages that are safe to show."""
    try:
        return request()
    except sdk.RateLimitError as exc:
        logger.warning("%s rate limit: %s", service, exc)
        raise AssistantError(BUSY) from exc
    except sdk.APIStatusError as exc:
        logger.error("%s returned %s: %s", service, exc.status_code, exc)
        # Groq answers 400 when its model writes a tool call that does not fit the schema.
        # Its output varies from call to call, so it is worth one more try.
        failed_call = "tool_use_failed" in str(exc)
        if failed_call and retry_bad_call:
            return _guard(sdk, service, request)
        raise AssistantError(UNFINISHED if failed_call else UNAVAILABLE) from exc
    except sdk.APIConnectionError as exc:
        logger.error("Could not reach %s: %s", service, exc)
        raise AssistantError(UNAVAILABLE) from exc


class ClaudeModel:
    DEFAULT = "claude-haiku-5-5"

    def __init__(self, client=None, name=None, max_retries=1):
        self.client = client or anthropic.Anthropic(timeout=30, max_retries=max_retries)
        self.name = name or self.DEFAULT

    def reply(self, system, tools, messages):
        response = _guard(anthropic, "Claude API", lambda: self.client.messages.create(
            model=self.name,
            max_tokens=4000,  # includes the model's thinking
            output_config={"effort": "low"},
            cache_control={"type": "ephemeral"},
            system=system,
            tools=[{"name": t["name"], "description": t["description"],
                    "input_schema": t["parameters"]} for t in tools],
            messages=messages,
        ))
        if response.stop_reason == "refusal":
            raise AssistantError("The assistant declined to answer that question.")
        if response.stop_reason not in ("end_turn", "tool_use"):
            logger.error("Unexpected stop reason: %s", response.stop_reason)
            raise AssistantError(UNFINISHED)
        u = response.usage
        return Reply(
            message={"role": "assistant", "content": response.content},
            text="".join(b.text for b in response.content if b.type == "text"),
            calls=[ToolCall(b.id, b.name, b.input) for b in response.content if b.type == "tool_use"],
            tokens_in=(u.input_tokens + (u.cache_read_input_tokens or 0)
                       + (u.cache_creation_input_tokens or 0)),
            tokens_out=u.output_tokens)

    @staticmethod
    def results(outputs):
        """The messages that carry tool results: a list of (call, text, failed)."""
        return [{"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": call.id, "content": text,
             **({"is_error": True} if failed else {})}
            for call, text, failed in outputs]}]


class GroqModel:
    DEFAULT = "openai/gpt-oss-120b"

    def __init__(self, client=None, name=None, max_retries=0):
        # No retries by default: after a rate limit the SDK can wait up to a minute,
        # which is too long for someone watching the page.
        self.client = client or groq.Groq(timeout=30, max_retries=max_retries)
        self.name = name or self.DEFAULT

    def reply(self, system, tools, messages):
        # reasoning_effort is left out for models that may not accept it.
        effort = {"reasoning_effort": "low"} if "gpt-oss" in self.name else {}
        response = _guard(groq, "Groq API", lambda: self.client.chat.completions.create(
            model=self.name,
            max_completion_tokens=2000,  # includes the model's reasoning
            messages=[{"role": "system", "content": system}, *messages],
            tools=[{"type": "function", "function": t} for t in tools],
            **effort,
        ), retry_bad_call=True)
        choice, u = response.choices[0], response.usage
        if choice.finish_reason not in ("stop", "tool_calls"):
            logger.error("Unexpected finish reason: %s", choice.finish_reason)
            raise AssistantError(UNFINISHED)
        return Reply(
            message=choice.message.model_dump(
                include={"role", "content", "reasoning", "tool_calls"}, exclude_none=True),
            text=choice.message.content or "",
            calls=[self._call(c) for c in choice.message.tool_calls or []],
            tokens_in=u.prompt_tokens if u else 0,
            tokens_out=u.completion_tokens if u else 0)

    @staticmethod
    def _call(raw):
        """Groq sends the arguments as JSON text, which the model can get wrong."""
        try:
            args = json.loads(raw.function.arguments or "{}") or {}
        except ValueError:
            args = None
        if isinstance(args, dict):
            args = {key: value for key, value in args.items() if value is not None}
            return ToolCall(raw.id, raw.function.name, args)
        return ToolCall(raw.id, raw.function.name, {}, "The arguments must be a JSON object")

    @staticmethod
    def results(outputs):
        return [{"role": "tool", "tool_call_id": call.id,
                 "content": f"Error: {text}" if failed else text}
                for call, text, failed in outputs]


def from_environment(**options):
    """The model whose key is set, or None. Claude is used when both keys are set."""
    name = os.getenv("ASSISTANT_MODEL")
    if os.getenv("ANTHROPIC_API_KEY"):
        return ClaudeModel(name=name, **options)
    if os.getenv("GROQ_API_KEY"):
        return GroqModel(name=name, **options)
    return None
