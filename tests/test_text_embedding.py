# -*- coding: utf-8 -*-
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this file,
# You can obtain one at http://mozilla.org/MPL/2.0/.

import pickle
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from sklearn.base import clone
from sklearn.dummy import DummyClassifier

from bugbug import text_embedding
from bugbug.text_embedding import (
    BugTextEmbedder,
    NeighborBlendClassifier,
    text_key,
    write_embeddings,
)

torch = pytest.importorskip("torch")


class FakeInputs(dict):
    def to(self, device):
        return self


class FakeTokenizer:
    def __call__(self, texts, truncation, max_length, padding, return_tensors):
        assert truncation and padding and return_tensors == "pt"
        lengths = [min(len(text), max_length) for text in texts]
        return FakeInputs(lengths=torch.tensor(lengths, dtype=torch.float32))


class FakeEncoder:
    config = SimpleNamespace(hidden_size=2)

    def to(self, device):
        return self

    def __call__(self, lengths):
        # The CLS position encodes the text length, so the output order can be checked.
        hidden = torch.zeros((len(lengths), 3, 2))
        hidden[:, 0, 0] = lengths
        hidden[:, 0, 1] = 1.0
        return SimpleNamespace(last_hidden_state=hidden)


@pytest.fixture
def fake_encoder(monkeypatch):
    monkeypatch.setattr(
        text_embedding,
        "load_encoder",
        lambda model_name, revision: (FakeTokenizer(), FakeEncoder()),
    )


def test_bug_text_embedder(fake_encoder):
    embedder = BugTextEmbedder(
        "model", "revision", max_comment_length=5, batch_size=2, from_db=False
    )

    X = pd.DataFrame(
        {
            "title": ["a", "bbbb", "cc"],
            "first_comment": ["0123456789", "", "x"],
        }
    )
    embeddings = embedder.transform(X)

    # "a\n01234", "bbbb\n", "cc\nx": the comment is truncated to 5 characters.
    lengths = np.array([7.0, 5.0, 4.0])
    expected = np.stack([lengths, np.ones(3)], axis=1)
    expected /= np.linalg.norm(expected, axis=1, keepdims=True)
    np.testing.assert_allclose(embeddings, expected, rtol=1e-6)

    restored = pickle.loads(pickle.dumps(embedder))
    np.testing.assert_allclose(restored.transform(X), expected, rtol=1e-6)


def test_bug_text_embedder_reads_embeddings_db(monkeypatch):
    encoded = []

    def embed(self, texts):
        encoded.extend(texts)
        return np.full((len(texts), 2), 0.5)

    monkeypatch.setattr(BugTextEmbedder, "embed", embed)
    embedder = BugTextEmbedder("model", "revision", max_comment_length=5)
    X = pd.DataFrame({"title": ["a", "cc"], "first_comment": ["0123456789", "x"]})

    write_embeddings(
        embedder.identity,
        np.array([text_key("cc\nx"), text_key("a\n01234")]),
        np.array([[1.0, 0.0], [0.0, 1.0]]),
    )
    for e in (embedder, clone(embedder)):
        np.testing.assert_allclose(e.transform(X), [[0.0, 1.0], [1.0, 0.0]])
    assert encoded == []

    # A saved model encodes the texts, even if they are in the DB.
    restored = pickle.loads(pickle.dumps(embedder))
    np.testing.assert_allclose(restored.transform(X), [[0.5, 0.5], [0.5, 0.5]])
    assert encoded == ["a\n01234", "cc\nx"]

    # All the texts must be in the DB.
    write_embeddings(
        embedder.identity, np.array([text_key("a\n01234")]), np.array([[0.0, 1.0]])
    )
    with pytest.raises(ValueError, match="1/2 texts are not in"):
        embedder.transform(X)

    # Embeddings computed with another encoder are ignored.
    write_embeddings(
        "other",
        np.array([text_key("cc\nx"), text_key("a\n01234")]),
        np.array([[1.0, 0.0], [0.0, 1.0]]),
    )
    with pytest.raises(ValueError, match="2/2 texts are not in"):
        embedder.transform(X)


def test_neighbor_blend_classifier():
    X = np.array([[1.0, 0.0], [0.8, 0.6], [0.0, 1.0]])
    y = np.array([1, 0, 0])
    clf = NeighborBlendClassifier(
        DummyClassifier(strategy="prior"), n_neighbors=1, weight=0.25
    )
    clf.fit(X, y, sample_weight=np.array([2.0, 1.0, 1.0]))
    # Logged by the trainer.
    assert clf.n_features_in_ == 2

    # The prior is 0.5 with the sample weights, the nearest neighbor is positive.
    np.testing.assert_allclose(
        clf.predict_proba(np.array([[0.96, 0.28]])), [[0.125, 0.875]], rtol=1e-6
    )

    # A training item is not its own neighbor, however it is predicted.
    expected = [[0.875, 0.125], [0.125, 0.875], [0.875, 0.125]]
    np.testing.assert_allclose(clf.predict_proba(X), expected, rtol=1e-6)
    np.testing.assert_allclose(clf.predict_proba(X[1:2]), expected[1:2], rtol=1e-6)

    restored = pickle.loads(pickle.dumps(clf))
    np.testing.assert_allclose(restored.predict_proba(X), expected, rtol=1e-6)


def test_neighbor_blend_classifier_without_neighbors():
    # All training items are identical to the input, only the classifier is left.
    clf = NeighborBlendClassifier(DummyClassifier(strategy="prior"), n_neighbors=1)
    clf.fit(np.array([[1.0, 0.0], [1.0, 0.0]]), np.array([1, 0]))
    np.testing.assert_allclose(
        clf.predict_proba(np.array([[1.0, 0.0]])), [[0.5, 0.5]], rtol=1e-6
    )


def test_load_encoder_is_shared_and_falls_back_to_downloading(monkeypatch):
    transformers = pytest.importorskip("transformers")
    calls = []

    class FakeModel:
        def eval(self):
            pass

    def from_pretrained(name, revision, local_files_only=False, **kwargs):
        calls.append(local_files_only)
        if local_files_only:
            raise OSError("not in the cache")
        return FakeModel()

    monkeypatch.setattr(transformers.AutoTokenizer, "from_pretrained", from_pretrained)
    monkeypatch.setattr(transformers.AutoModel, "from_pretrained", from_pretrained)
    text_embedding.load_encoder.cache_clear()
    try:
        first = text_embedding.load_encoder("model", "revision")
        second = text_embedding.load_encoder("model", "revision")
    finally:
        text_embedding.load_encoder.cache_clear()

    # Loaded once: not found in the cache, then downloaded.
    assert calls == [True, False, False]
    assert first[1] is second[1]
