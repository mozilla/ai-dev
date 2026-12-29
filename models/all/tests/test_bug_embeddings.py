# -*- coding: utf-8 -*-
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this file,
# You can obtain one at http://mozilla.org/MPL/2.0/.

from sklearn.base import clone

from bugbug import bugzilla
from bugbug_models.component import ComponentModel
from bugbug_models.performancebug import PerformanceBugModel
from scripts import bug_embedder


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
