# -*- coding: utf-8 -*-
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this file,
# You can obtain one at http://mozilla.org/MPL/2.0/.

import pickle

import numpy as np
import pandas as pd

from bugbug import bug_features, feature_cleanup
from bugbug.models.component import ComponentModel, ComponentStackClassifier

COMPONENTS = ["Core::Audio/Video", "Core::Networking", "Firefox::Address Bar"]
WORDS = ["video playback stutters", "http request fails", "urlbar suggestion missing"]


class FakeEmbedder:
    """Embeds a text as the one-hot of the component its words describe."""

    def transform(self, X):
        return np.array(
            [
                [float(words.split()[0] in title) for words in WORDS]
                for title in X["raw_title"]
            ]
        )


def make_bugs(n_per_component):
    rows = []
    rng = np.random.default_rng(0)
    for i in range(n_per_component):
        for c, words in enumerate(WORDS):
            title = f"{words} {rng.integers(1000)}"
            rows.append(
                (
                    c,
                    {
                        "data": {
                            "Bug reporter": f"reporter{c}@example.com",
                            "Product": COMPONENTS[c].split("::")[0],
                        },
                        "title": title,
                        "comments": f"{title} when testing",
                        "raw_title": title,
                        "raw_first_comment": f"{title} when testing",
                        "component": "General",
                        "creation_time": f"2026-01-{1 + i % 28:02d}T00:00:{c:02d}Z",
                    },
                )
            )
    y = np.array([c for c, _ in rows])
    return pd.DataFrame([row for _, row in rows]), y


def test_component_stack_classifier():
    pipeline = ComponentModel().clf.named_steps["estimator"].pipeline
    clf = ComponentStackClassifier(
        pipeline, FakeEmbedder(), products=("Core", "Firefox"), holdout=0.3
    )
    X, y = make_bugs(30)
    clf.fit(X, y, class_names=COMPONENTS)
    assert clf.n_features_in_ > 0

    X_test, y_test = make_bugs(5)
    proba = clf.predict_proba(X_test)
    assert proba.shape == (len(X_test), len(COMPONENTS))
    assert np.all(proba.sum(axis=1) <= 1 + 1e-6)
    assert (clf.predict(X_test) == y_test).mean() > 0.9

    restored = pickle.loads(pickle.dumps(clf))
    np.testing.assert_allclose(restored.predict_proba(X_test), proba)


def test_bug_extractor_raw_text():
    bug = {
        "summary": "Crash on https://example.com",
        "comments": [{"text": "See https://example.com/a"}],
        "creator": "reporter@example.com",
        "component": "Untriaged",
        "creation_time": "2026-01-01T00:00:00Z",
    }
    extractor = bug_features.BugExtractor([], [feature_cleanup.url()], raw_text=True)
    X = extractor.transform(lambda: iter([bug]))

    assert X["title"][0] == "Crash on __URL__"
    assert X["raw_title"][0] == "Crash on https://example.com"
    assert X["raw_first_comment"][0] == "See https://example.com/a"
    assert X["component"][0] == "Untriaged"
    assert X["creation_time"][0] == "2026-01-01T00:00:00Z"
