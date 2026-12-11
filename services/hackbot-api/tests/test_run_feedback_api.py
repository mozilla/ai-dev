import uuid
from types import SimpleNamespace

import pytest
from app.database.models import RunFeedbackRating
from app.routers import feedback
from app.schemas import Identity, IdentityProvider
from conftest import _statement_values

RUN_ID = uuid.uuid4()


class _FakeDB:
    def __init__(self):
        self.statements = []
        self.added = []
        self.commits = 0

    async def get(self, model, key):
        return SimpleNamespace(run_id=RUN_ID)

    async def execute(self, stmt):
        self.statements.append(stmt)

    def add(self, row):
        self.added.append(row)

    async def commit(self):
        self.commits += 1


@pytest.fixture
def db():
    return _FakeDB()


def test_feedback_stores_rating_and_comment(client, db, monkeypatch):
    accounts = []

    async def fake_find_or_create_account(db, identity):
        accounts.append(identity)
        return 17

    monkeypatch.setattr(feedback, "find_or_create_account", fake_find_or_create_account)

    response = client.post(
        "/feedback/bugzilla",
        json={
            "run_id": str(RUN_ID),
            "action_id": 42,
            "rating": "helpful",
            "text": "It edited the wrong file.",
            "identity_provider": "bugzilla",
            "user_id": "793376",
            "username": "adiouri",
        },
    )

    assert response.status_code == 204
    assert accounts == [
        Identity(provider=IdentityProvider.bugzilla, id="793376", nick="adiouri")
    ]
    (upsert,) = db.statements
    assert _statement_values(upsert, RunFeedbackRating.__table__) == {
        "run_id": RUN_ID,
        "action_id": 42,
        "source": "bugzilla",
        "account_id": 17,
        "rating": "helpful",
    }
    (comment,) = db.added
    assert (comment.action_id, comment.account_id, comment.text) == (
        42,
        17,
        "It edited the wrong file.",
    )
    assert db.commits == 1
