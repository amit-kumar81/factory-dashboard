import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import database as db  # noqa: E402
from main import create_app  # noqa: E402

TOKEN = "test-token"


@pytest.fixture(autouse=True)
def no_real_ai(monkeypatch):
    """Tests must never call, or bill, the real AI service, or record to the real AgentTrace."""
    for key in ("ANTHROPIC_API_KEY", "GROQ_API_KEY", "ASSISTANT_MODEL", "AGENTTRACE_KEY", "AGENTTRACE_URL"):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def client(tmp_path):
    """A freshly seeded app. Set TEST_DATABASE_URL to run on Postgres.

    Every table in that database is dropped, so never point it at real data.
    """
    url = os.getenv("TEST_DATABASE_URL") or f"sqlite:///{tmp_path / 'test.db'}"
    engine = db.make_engine(url)
    db.metadata.drop_all(engine)
    engine.dispose()
    return create_app(url, TOKEN).test_client()


@pytest.fixture
def auth():
    return {"X-API-Token": TOKEN}
