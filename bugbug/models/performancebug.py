# -*- coding: utf-8 -*-
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this file,
# You can obtain one at http://mozilla.org/MPL/2.0/.

import logging
import random
import re

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline

from bugbug import bug_features, bugzilla
from bugbug.model import BugModel
from bugbug.text_embedding import (
    BUG_EMBEDDINGS_DB,
    NeighborBlendClassifier,
    granite_embedder,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

NEGATIVES_PER_POSITIVE = 2.5

PROFILE_LINK = re.compile(r"profiler\.firefox\.com|share\.firefox\.dev|perfht\.ml")
PERFORMANCE_DATA_FILE = re.compile(
    r"memory-report|profile.*\.json|\.json\.gz$|perf.*\.(?:json|html)", re.IGNORECASE
)


def has_performance_evidence(bug: bugzilla.BugDict) -> bool:
    """Whether the bug is a hang or memory bug, or a profile or memory report was added to it."""
    return (
        "hang" in bug["keywords"]
        or bug_features.is_memory_bug(bug)
        or any(PROFILE_LINK.search(comment["text"]) for comment in bug["comments"])
        or any(
            not attachment["is_patch"]
            and PERFORMANCE_DATA_FILE.search(attachment["file_name"])
            for attachment in bug["attachments"]
        )
    )


class PerformanceBugModel(BugModel):
    def __init__(self, lemmatization=False):
        BugModel.__init__(self, lemmatization)

        self.calculate_importance = False

        self.extraction_pipeline = Pipeline(
            [
                # Only the title and first comment are used, as they were written,
                # without the cleanup functions.
                ("bug_extractor", bug_features.BugExtractor([], [])),
                (
                    "embedder",
                    granite_embedder(),
                ),
            ]
        )

        self.clf = Pipeline(
            [
                (
                    "estimator",
                    # The labels of the most similar training bugs complement the
                    # linear classifier.
                    NeighborBlendClassifier(
                        LogisticRegression(C=0.3, max_iter=3000, solver="liblinear")
                    ),
                ),
            ]
        )
        self.negative_weight = 1.0
        # The model is evaluated on the most recent bugs (see train_test_split),
        # so it is then retrained with them. Cross-validation is disabled, as its
        # random folds have the same problem as a random test set.
        self.entire_dataset_training = True
        self.cross_validation_enabled = False
        # Bugs already embedded by the bug-embeddings task are not embedded again.
        self.training_dbs.append(BUG_EMBEDDINGS_DB)

    def get_rollback_point(self, item, label):
        return "creation"

    def items_gen(self, classes):
        self.creation_times = []
        for bug, label in super().items_gen(classes):
            self.creation_times.append(bug["creation_time"])
            yield bug, label

    def train_test_split(self, X, y):
        # Test on the most recent bugs, as the model is used to classify new bugs.
        # A random split also puts bugs reported more than once on both sides,
        # which makes the nearest neighbors look better than they are.
        order = np.argsort(self.creation_times[: len(y)], kind="stable")
        train_idx, test_idx = np.split(order, [int(len(y) * 0.9)])
        return X[train_idx], X[test_idx], y[train_idx], y[test_idx]

    def get_labels(self):
        classes = {}
        is_performance_bug = bug_features.IsPerformanceBug()

        for bug_data in bugzilla.get_bugs():
            bug_id = int(bug_data["id"])

            # The model looks for defects describing a performance problem.
            if bug_data["type"] != "defect":
                continue

            # Bugs pending performance triage have no label yet.
            if bug_data.get("cf_performance_impact") in (None, "?", "pending-needinfo"):
                continue

            # Perf alert bugs (and the bugs which caused them) are handled by
            # the perf sheriffs instead of performance triage.
            if "perf-alert" in bug_data["keywords"]:
                continue

            # Same for telemetry alert bugs, which are handled by the owners of
            # the probes.
            if "telemetry-alert" in bug_data["keywords"]:
                continue

            # Only a minority of the defects describing a performance problem are
            # tagged as such, so evidence collected during the bug's life also
            # counts.
            classes[bug_id] = (
                1
                if is_performance_bug(bug_data) or has_performance_evidence(bug_data)
                else 0
            )

        # Only a sample of the negatives is used, weighted to stand for all of
        # them, as the neighbor classifier keeps the embeddings of its training
        # bugs in the model: with all of them, the model would be ~5x larger,
        # for no difference in quality (of the classifier or the neighbors).
        negatives = sorted(bug_id for bug_id, label in classes.items() if label == 0)
        sample_size = round((len(classes) - len(negatives)) * NEGATIVES_PER_POSITIVE)
        if len(negatives) > sample_size:
            sampled = set(random.Random(0).sample(negatives, sample_size))
            classes = {
                bug_id: label
                for bug_id, label in classes.items()
                if label == 1 or bug_id in sampled
            }
            self.negative_weight = len(negatives) / sample_size

        logger.info(
            "%d performance bugs",
            sum(label == 1 for label in classes.values()),
        )
        logger.info(
            "%d non-performance bugs (sampled from %d, weight %.2f)",
            sum(label == 0 for label in classes.values()),
            len(negatives),
            self.negative_weight,
        )

        return classes, [0, 1]

    def get_sample_weights(self, X, y):
        return np.where(y == 1, 1.0, self.negative_weight)

    def get_evaluation_weights(self, X, y):
        return self.get_sample_weights(X, y)

    def overwrite_classes(self, bugs, classes, probabilities):
        is_performance_bug = bug_features.IsPerformanceBug()

        for i, bug in enumerate(bugs):
            if is_performance_bug(bug):
                classes[i] = [0.0, 1.0] if probabilities else 1

        return classes
