# -*- coding: utf-8 -*-
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this file,
# You can obtain one at http://mozilla.org/MPL/2.0/.

import os

import numpy as np
import pytest
from sklearn.base import clone

from bugbug import bugzilla, db, utils
from bugbug.models.component import ComponentModel
from bugbug.models.performancebug import PerformanceBugModel
from bugbug.text_embedding import (
    BUG_EMBEDDINGS_DB,
    BugTextEmbedder,
    granite_embedder,
    read_embeddings,
    text_key,
)
from scripts import bug_embedder


def test_bug_embedder(monkeypatch):
    # The bugs DB is the fixture, there are no previous embeddings to download.
    monkeypatch.setattr(db, "download", lambda path: True)
    monkeypatch.setattr(bug_embedder, "load_previous_snapshot", lambda path: False)

    embedded = []

    def fake_embed(self, texts):
        embedded.extend(texts)
        return np.array([[len(text), 1.0] for text in texts], dtype=np.float32)

    monkeypatch.setattr(BugTextEmbedder, "embed", fake_embed)
    identity = granite_embedder().identity

    # A run cut short embeds the newest bugs, the next one embeds the others.
    with pytest.raises(SystemExit) as exc_info:
        bug_embedder.embed(time_budget=None, limit=10)
    assert exc_info.value.code == bug_embedder.INCOMPLETE_EXIT_CODE
    assert os.path.exists(f"{BUG_EMBEDDINGS_DB}.zst")
    keys, _ = read_embeddings(identity)
    assert len(keys) == len(embedded) == 10
    first_run = list(embedded)

    bug_embedder.embed(time_budget=None, limit=None)
    keys, embeddings = read_embeddings(identity)
    assert not set(first_run) & set(embedded[10:])
    assert len(keys) == len(set(embedded))
    assert np.all(np.diff(keys) > 0)
    for text in embedded:
        position = np.searchsorted(keys, text_key(text))
        np.testing.assert_allclose(embeddings[position], [len(text), 1.0])

    # Nothing is left to embed.
    embedded.clear()
    bug_embedder.embed(time_budget=None, limit=None)
    assert embedded == []


def test_previous_run_url(monkeypatch, responses):
    monkeypatch.delenv("RUN_ID", raising=False)
    assert bug_embedder.previous_run_url() is None

    monkeypatch.setenv("TASK_ID", "abc")
    monkeypatch.setenv("RUN_ID", "2")
    root_url = utils.get_taskcluster_root_url()
    urls = [
        f"{root_url}/api/queue/v1/task/abc/runs/{run_id}/artifacts/public/bug_embeddings.npz.zst"
        for run_id in range(2)
    ]

    # The last run has no DB, e.g. because its worker died.
    responses.add(responses.HEAD, urls[0])
    responses.add(responses.HEAD, urls[1], status=404)
    assert bug_embedder.previous_run_url() == urls[0]

    responses.replace(responses.HEAD, urls[1])
    assert bug_embedder.previous_run_url() == urls[1]


def test_models_embed_the_same_texts():
    """The bug-embeddings task embeds the texts the models embed, with their encoder."""
    bugs = list(bugzilla.get_bugs())[:20]
    expected = bug_embedder.granite_embedder()
    expected_texts = expected.texts(
        bug_embedder.bug_features.BugExtractor([], []).transform(lambda: iter(bugs))
    )

    performancebug = PerformanceBugModel()
    component = ComponentModel()
    for extractor, embedder in [
        (
            performancebug.extraction_pipeline.named_steps["bug_extractor"],
            performancebug.extraction_pipeline.named_steps["embedder"],
        ),
        (
            # Without its features, which don't change the text and need the
            # file->component mapping.
            clone(
                component.extraction_pipeline.named_steps["bug_extractor"]
            ).set_params(feature_extractors=[]),
            component.clf.named_steps["estimator"].embedder,
        ),
    ]:
        assert embedder.identity == expected.identity
        assert embedder.texts(extractor.transform(lambda: iter(bugs))) == expected_texts
