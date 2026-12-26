"""Replays the tests saved on the AgentTrace website against the assistant.

The real AI model answers again, but its tools return the data saved with each test, so no
database is needed. Set AGENTTRACE_KEY, and GROQ_API_KEY or ANTHROPIC_API_KEY.

    python evals/replay_tests.py
"""
import sys
from pathlib import Path

import agenttrace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ai_models  # noqa: E402
import assistant  # noqa: E402


def replay(model):
    """Run every saved test. Returns whether they all passed."""
    def answer(question):
        # A follow-up question was recorded as the whole conversation.
        messages = question if isinstance(question, list) else [{"role": "user", "content": question}]
        return assistant.ask(model, None, messages)
    return agenttrace.run_tests(answer)


if __name__ == "__main__":
    model = ai_models.from_environment(max_retries=5)
    if model is None:
        sys.exit("Set GROQ_API_KEY or ANTHROPIC_API_KEY first. This script makes real calls.")
    if not assistant.start_recording():
        sys.exit("Set AGENTTRACE_KEY first. The tests are saved in that AgentTrace project.")
    sys.exit(0 if replay(model) else 1)
