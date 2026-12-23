"""The scoring rules of evals/ask_eval.py. The model itself is not called here."""
from evals.ask_eval import build_questions, correct, grounded

import database as db
from main import create_app


def test_scoring_rules():
    assert correct("Priya Nair (W2) made 1,234 units.", ["priya nair", 1234])
    assert not correct("Priya Nair made 1,200 units.", [1234])
    assert grounded("About 87% or 87.4%, 1,234 units", ['{"a": 87.42, "b": 1234}']) == []
    assert grounded("87.4% and 91 units", ['{"a": 87.42}']) == ["91"]


def test_every_question_has_its_expected_answer(tmp_path):
    url = f"sqlite:///{tmp_path / 'eval.db'}"
    create_app(url)
    with db.make_engine(url).connect() as conn:
        questions = build_questions(conn)
    assert len(questions) == 19
    assert all(expected for _, expected in questions[:-3])
