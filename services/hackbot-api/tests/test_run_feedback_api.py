import uuid

import pytest
from app.database.models import RunFeedbackRating
from app.routers import feedback
from app.schemas import Identity, IdentityProvider
from conftest import _statement_values

RUN_ID = uuid.uuid4()
IDENTITY = {"provider": "bugzilla", "id": "793376", "nick": "adiouri"}


class _FakeDB:
    def __init__(self):
        self.statements = []
        self.added = []
        self.commits = 0

    async def execute(self, stmt):
        self.statements.append(stmt)

    def add(self, row):
        self.added.append(row)

    async def commit(self):
        self.commits += 1


@pytest.fixture
def db():
    return _FakeDB()


@pytest.fixture(autouse=True)
def accounts(monkeypatch):
    accounts = []

    async def fake_find_or_create_account(db, identity):
        accounts.append(identity)
        return 17

    monkeypatch.setattr(feedback, "find_or_create_account", fake_find_or_create_account)
    return accounts


def test_rating_is_stored(client, db, accounts):
    response = client.post(
        "/feedback/bugzilla/rating",
        json={
            "run_id": str(RUN_ID),
            "action_id": 42,
            "rating": "helpful",
            "identity": IDENTITY,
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
    assert db.added == []
    assert db.commits == 1


def test_comment_is_stored(client, db):
    response = client.post(
        "/feedback/bugzilla/comment",
        json={
            "run_id": str(RUN_ID),
            "action_id": 42,
            "text": "It edited the wrong file.",
            "identity": IDENTITY,
        },
    )

    assert response.status_code == 204
    (comment,) = db.added
    assert (comment.action_id, comment.account_id, comment.text) == (
        42,
        17,
        "It edited the wrong file.",
    )
    assert db.statements == []
    assert db.commits == 1


def test_comment_with_only_categories_is_stored(client, db):
    response = client.post(
        "/feedback/bugzilla/comment",
        json={
            "run_id": str(RUN_ID),
            "action_id": 42,
            "categories": ["wrong-file", "shallow-fix"],
            "identity": IDENTITY,
        },
    )

    assert response.status_code == 204
    (comment,) = db.added
    assert (comment.text, comment.categories) == (None, ["wrong-file", "shallow-fix"])


def test_comment_without_text_or_categories_is_rejected(client):
    response = client.post(
        "/feedback/bugzilla/comment",
        json={"run_id": str(RUN_ID), "identity": IDENTITY},
    )

    assert response.status_code == 422
