# -*- coding: utf-8 -*-
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this file,
# You can obtain one at http://mozilla.org/MPL/2.0/.

import logging
from collections import Counter
from datetime import datetime, timezone
from typing import NamedTuple

import dateutil.parser
import numpy as np
from dateutil.relativedelta import relativedelta
from sklearn.base import BaseEstimator, ClassifierMixin, clone
from sklearn.calibration import CalibratedClassifierCV
from sklearn.compose import ColumnTransformer
from sklearn.feature_extraction import DictVectorizer
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.multiclass import OneVsRestClassifier
from sklearn.pipeline import Pipeline
from sklearn.svm import LinearSVC
from xgboost import XGBClassifier

from bugbug import bug_features, bugzilla, feature_cleanup
from bugbug.bugzilla import get_product_component_count
from bugbug.model import BugModel, drop_vectorizers_stop_words
from bugbug.text_embedding import BUG_EMBEDDINGS_DB, granite_embedder

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


GENERIC_COMPONENTS = {"General", "Untriaged"}


def get_initial_component(bug):
    for history in bug["history"]:
        for change in history["changes"]:
            if change["field_name"] == "component":
                return change["removed"]

    return bug["component"]


def sparsify_component_pipeline(pipeline: Pipeline) -> None:
    """Store the weights of the component pipeline's classifiers as sparse matrices.

    Most weights are zero thanks to the L1 penalty, so this reduces the model size.
    """
    for calibrated_classifier in pipeline.named_steps[
        "estimator"
    ].calibrated_classifiers_:
        for estimator in calibrated_classifier.estimator.estimators_:
            estimator.sparsify()


class StackedClassifiers(NamedTuple):
    """The classifiers of ComponentStackClassifier and their training bug counts.

    `reporters` and `prior` are the (log) numbers of bugs of each reporter and
    component among the bugs the classifiers were trained on.
    """

    pipeline: Pipeline
    embedding_classifier: LogisticRegression
    reporters: Counter
    prior: np.ndarray


class ComponentStackClassifier(BaseEstimator, ClassifierMixin):
    """Combine the component pipeline with a classifier on text embeddings.

    A gradient boosted stacker re-ranks the union of the components the two
    classifiers rank highest, from their probabilities, the component's number of
    bugs, whether a mentioned path belongs to it, and the bug's context (whether
    it is in one of `products`, reporter's number of bugs, number of mentioned
    paths, length of its text, and whether it is in a General/Untriaged
    component). The stacker is trained on the most recent bugs (`holdout`),
    classified by the two classifiers trained on the older ones, which are then
    retrained on all bugs. The numbers of bugs of the reporters and components
    are counted on the bugs the classifiers are trained on, so the stacker
    doesn't see the labels of the bugs it is trained on. The input is the output
    of BugExtractor with `raw_text`.
    """

    def __init__(
        self,
        pipeline,
        embedder,
        products: tuple[str, ...] = (),
        embedding_C: float = 10.0,
        holdout: float = 0.15,
        n_candidates: int = 5,
    ) -> None:
        self.pipeline = pipeline
        self.embedder = embedder
        self.products = products
        self.embedding_C = embedding_C
        self.holdout = holdout
        self.n_candidates = n_candidates

    def _fit_classifiers(self, X, E, y) -> StackedClassifiers:
        # The pipeline's calibration needs 3 examples of each class.
        keep = np.bincount(y, minlength=len(self.classes_))[y] >= 3
        pipeline = clone(self.pipeline).fit(X.iloc[keep], y[keep])
        sparsify_component_pipeline(pipeline)
        drop_vectorizers_stop_words(pipeline)
        embedding_classifier = LogisticRegression(C=self.embedding_C, max_iter=300)
        embedding_classifier.fit(E, y)
        return StackedClassifiers(
            pipeline,
            embedding_classifier,
            reporters=Counter(data.get("Bug reporter") for data in X["data"]),
            prior=np.log(np.bincount(y, minlength=len(self.classes_)) + 1),
        )

    def _probabilities(self, classifiers: StackedClassifiers, X, E):
        probabilities = []
        for classifier, inputs in (
            (classifiers.pipeline, X),
            (classifiers.embedding_classifier, E),
        ):
            proba = np.zeros((len(X), len(self.classes_)))
            proba[:, classifier.classes_] = classifier.predict_proba(inputs)
            probabilities.append(proba)
        return probabilities

    def _candidates(self, probabilities, X, classifiers: StackedClassifiers):
        """Return the stacker's features of the candidate components of each bug."""
        features, owners, candidates = [], [], []
        tops = [np.argsort(-p, axis=1)[:, : self.n_candidates] for p in probabilities]
        for i, (data, component, title, comment) in enumerate(
            zip(
                X["data"],
                X["component"],
                X["raw_title"],
                X["raw_first_comment"],
                strict=True,
            )
        ):
            reporter_bugs = classifiers.reporters[data.get("Bug reporter")]
            paths = [
                key.split(" (")[0]
                for key in data
                if key.endswith("in Component of mentioned paths")
            ]
            context = [
                np.log1p(reporter_bugs),
                len(paths),
                np.log1p(len(title) + len(comment)),
                float(component in GENERIC_COMPONENTS),
            ] + [float(data.get("Product") == product) for product in self.products]

            for c in sorted(set(np.concatenate([top[i] for top in tops]).tolist())):
                name = self.class_names_[c]
                path_match = any(
                    name.startswith(path) or path.startswith(name) for path in paths
                )
                features.append(
                    [p[i, c] for p in probabilities]
                    + [classifiers.prior[c], float(path_match)]
                    + context
                )
                owners.append(i)
                candidates.append(c)

        return (
            np.array(features, dtype=np.float32),
            np.array(owners),
            np.array(candidates),
        )

    def fit(self, X, y, class_names=None):
        """Fit on the labels `y`, the indexes of the classes named `class_names`."""
        n_classes = len(class_names) if class_names is not None else y.max() + 1
        self.classes_ = np.arange(n_classes)
        self.class_names_ = (
            [str(name) for name in class_names]
            if class_names is not None
            else [str(c) for c in self.classes_]
        )
        E = self.embedder.transform(X)

        order = np.argsort(X["creation_time"].to_numpy(), kind="stable")
        n_holdout = int(len(order) * self.holdout)
        older, recent = order[:-n_holdout], order[-n_holdout:]

        classifiers = self._fit_classifiers(X.iloc[older], E[older], y[older])
        features, owners, candidates = self._candidates(
            self._probabilities(classifiers, X.iloc[recent], E[recent]),
            X.iloc[recent],
            classifiers,
        )
        self.stacker_ = XGBClassifier(
            n_estimators=400,
            max_depth=6,
            learning_rate=0.05,
            subsample=0.8,
            colsample_bytree=0.8,
            tree_method="hist",
        )
        self.stacker_.fit(features, (candidates == y[recent][owners]).astype(int))

        self.classifiers_ = self._fit_classifiers(X, E, y)
        # The number of features of the component pipeline, logged by the trainer.
        self.n_features_in_ = self.classifiers_.pipeline.steps[-1][1].n_features_in_
        return self

    def predict_proba(self, X) -> np.ndarray:
        E = self.embedder.transform(X)
        features, owners, candidates = self._candidates(
            self._probabilities(self.classifiers_, X, E), X, self.classifiers_
        )
        proba = np.zeros((len(X), len(self.classes_)))
        proba[owners, candidates] = self.stacker_.predict_proba(features)[:, 1]
        # The scores are the probabilities that each candidate is right. Rows
        # summing to less than 1 are left as they are: the missing mass is the
        # chance that no candidate is right, so the confidence thresholds skip
        # those bugs (normalizing them would move ~8% more bugs at a ~3 points
        # lower precision). Only rows summing to more than 1 are normalized.
        totals = proba.sum(axis=1, keepdims=True)
        return np.where(totals > 1, proba / np.maximum(totals, 1e-9), proba)

    def predict(self, X) -> np.ndarray:
        return self.classes_[self.predict_proba(X).argmax(axis=1)]


class BaseComponentModel(BugModel):
    """Pipeline and evaluation shared by the models that classify bugs into components."""

    def __init__(self, lemmatization=False):
        BugModel.__init__(self, lemmatization)

        self.cross_validation_enabled = False
        self.calculate_importance = False
        # The test set is made of the most recent bugs (see train_test_split), so
        # retrain on all bugs after the evaluation.
        self.entire_dataset_training = True

        feature_extractors = [
            bug_features.HasSTR(),
            bug_features.Severity(),
            bug_features.Keywords(),
            bug_features.HasCrashSignature(),
            bug_features.HasURL(),
            bug_features.HasW3CURL(),
            bug_features.HasGithubURL(),
            bug_features.Whiteboard(),
            bug_features.Patches(),
            bug_features.Landings(),
            bug_features.BugReporter(),
            # Bugs are rolled back to their creation, so this is the product the bug
            # was filed in.
            bug_features.Product(),
            bug_features.OpSys(),
            bug_features.Platform(),
            bug_features.MentionedPathsComponents(),
        ]

        cleanup_functions = [
            feature_cleanup.fileref(),
            feature_cleanup.url(),
            feature_cleanup.synonyms(),
        ]

        self.extraction_pipeline = Pipeline(
            [
                (
                    "bug_extractor",
                    bug_features.BugExtractor(feature_extractors, cleanup_functions),
                ),
            ]
        )

        # A linear model on sparse n-gram features is more accurate (and faster
        # to train) than gradient boosted trees for this task. The L1 penalty
        # keeps the weights sparse, so the model stays small despite the large
        # vocabulary. Probabilities are calibrated on out-of-fold predictions.
        # LinearSVC trains its one-vs-rest problems sequentially, so we wrap it
        # in OneVsRestClassifier to train them in parallel on all cores.
        estimator = CalibratedClassifierCV(
            OneVsRestClassifier(LinearSVC(penalty="l1", dual=False), n_jobs=-1),
            method="isotonic",
            cv=3,
            ensemble=False,
        )

        self.clf = Pipeline(
            [
                (
                    "union",
                    ColumnTransformer(
                        [
                            ("data", DictVectorizer(), "data"),
                            (
                                "title",
                                self.text_vectorizer(
                                    min_df=2,
                                    ngram_range=(1, 2),
                                    sublinear_tf=True,
                                    max_features=30000,
                                ),
                                "title",
                            ),
                            (
                                "title_char",
                                TfidfVectorizer(
                                    min_df=3,
                                    analyzer="char_wb",
                                    ngram_range=(2, 5),
                                    sublinear_tf=True,
                                    max_features=30000,
                                ),
                                "title",
                            ),
                            (
                                "comments",
                                self.text_vectorizer(
                                    min_df=2,
                                    ngram_range=(1, 2),
                                    sublinear_tf=True,
                                    max_features=80000,
                                ),
                                "comments",
                            ),
                        ]
                    ),
                ),
                (
                    "estimator",
                    estimator,
                ),
            ]
        )

    def get_rollback_point(self, item, label):
        return "creation"

    def items_gen(self, classes):
        # Remember when each bug was filed and in which component, for the evaluation.
        self.items_metadata = []
        for bug, label in super().items_gen(classes):
            self.items_metadata.append(
                (bug["creation_time"], get_initial_component(bug) in GENERIC_COMPONENTS)
            )
            yield bug, label

    def train_test_split(self, X, y):
        # Test on the most recent bugs, as the model is used to classify new bugs.
        # A random split overestimates the accuracy, e.g. it ignores the drift in the
        # bugs that are filed and the creation of new components.
        creation_times, filed_in_generic = zip(
            *self.items_metadata[: len(y)], strict=True
        )
        order = np.argsort(creation_times, kind="stable")
        train_size = int(len(y) * 0.9)

        # Make sure every component has at least 3 examples in the training set, by
        # moving the oldest test bugs of recently created components to it.
        train_idx = list(order[:train_size])
        test_idx = []
        counts = Counter(y[train_idx])
        for i in order[train_size:]:
            if counts[y[i]] < 3:
                counts[y[i]] += 1
                train_idx.append(i)
            else:
                test_idx.append(i)

        # Bugs filed in a General/Untriaged component are the ones the model is mostly
        # used for, i.e. the ones that need to be moved to the right component.
        self.test_subsets = {
            "Bugs filed in General/Untriaged": np.array(filed_in_generic)[test_idx]
        }

        return X.iloc[train_idx], X.iloc[test_idx], y[train_idx], y[test_idx]

    def get_test_subsets(self):
        return self.test_subsets

    def fit_classifier(self, X, y):
        estimator = self.clf.named_steps["estimator"]
        if isinstance(estimator, ComponentStackClassifier):
            # The stacker matches the class names with the mentioned paths.
            self.clf.fit(X, y, estimator__class_names=self.le.classes_)
        else:
            super().fit_classifier(X, y)
            sparsify_component_pipeline(self.clf)

    def get_feature_names(self):
        estimator = self.clf.named_steps["estimator"]
        if isinstance(estimator, ComponentStackClassifier):
            return estimator.classifiers_.pipeline.named_steps[
                "union"
            ].get_feature_names_out()

        return self.clf.named_steps["union"].get_feature_names_out()


class ComponentModel(BaseComponentModel):
    PRODUCTS = {
        "Core",
        "External Software Affecting Firefox",
        "DevTools",
        "Firefox for Android",
        "Firefox",
        "Toolkit",
        "WebExtensions",
        "Firefox Build System",
    }

    PRODUCT_COMPONENTS = {
        "Cloud Services": {"Server: Firefox Accounts"},
    }

    CONFLATED_COMPONENTS = [
        "Core::Audio/Video",
        "Core::DOM",
        "Core::Graphics",
        "Core::IPC",
        "Core::JavaScript",
        "Core::Layout",
        "Core::Networking",
        "Core::Print",
        "Core::WebRTC",
        "Toolkit::Password Manager",
        "DevTools",
        "External Software Affecting Firefox",
        "WebExtensions",
        "Firefox Build System",
        "Firefox for Android",
    ]

    CONFLATED_COMPONENTS_MAPPING = {
        "Core::DOM": "Core::DOM: Core & HTML",
        "Core::JavaScript": "Core::JavaScript Engine",
        "Core::Print": "Core::Printing: Output",
        "DevTools": "DevTools::General",
        "External Software Affecting Firefox": "External Software Affecting Firefox::Other",
        "WebExtensions": "WebExtensions::Untriaged",
        "Firefox Build System": "Firefox Build System::General",
        "Firefox for Android": "Firefox for Android::General",
    }

    def __init__(self, lemmatization=False):
        super().__init__(lemmatization)

        # The embeddings of the bugs' text complement the bag of words of the
        # component pipeline, mostly for bugs filed in General/Untriaged.
        self.extraction_pipeline.named_steps["bug_extractor"].set_params(raw_text=True)
        self.clf = Pipeline(
            [
                (
                    "estimator",
                    ComponentStackClassifier(
                        self.clf,
                        granite_embedder(
                            title_column="raw_title", comment_column="raw_first_comment"
                        ),
                        products=tuple(sorted(self.PRODUCTS)),
                    ),
                ),
            ]
        )
        # Bugs already embedded by the bug-embeddings task are not embedded again.
        self.training_dbs.append(BUG_EMBEDDINGS_DB)

        self.CONFLATED_COMPONENTS_INVERSE_MAPPING = {
            v: k for k, v in self.CONFLATED_COMPONENTS_MAPPING.items()
        }

    def filter_component(self, product, component):
        if product == "Firefox for Android" or product == "GeckoView":
            return "Firefox for Android"

        full_comp = f"{product}::{component}"

        if full_comp in self.CONFLATED_COMPONENTS_INVERSE_MAPPING:
            return self.CONFLATED_COMPONENTS_INVERSE_MAPPING[full_comp]

        if (product, component) in self.meaningful_product_components:
            return full_comp

        for conflated_component in self.CONFLATED_COMPONENTS:
            if full_comp.startswith(conflated_component):
                return conflated_component

        return None

    def get_labels(self):
        product_components = {}
        for bug_data in bugzilla.get_bugs():
            if dateutil.parser.parse(bug_data["creation_time"]) < datetime.now(
                timezone.utc
            ) - relativedelta(years=2):
                continue

            product_components[bug_data["id"]] = (
                bug_data["product"],
                bug_data["component"],
            )

        self.meaningful_product_components = self.get_meaningful_product_components(
            (
                (product, component)
                for product, component in product_components.values()
                if self.is_meaningful(product, component)
            )
        )

        classes = {}
        for bug_id, (product, component) in product_components.items():
            component = self.filter_component(product, component)

            if component:
                classes[bug_id] = component

        component_counts = Counter(classes.values()).most_common()
        top_components = set(component for component, count in component_counts)

        logger.info("%d components", len(top_components))
        for component, count in component_counts:
            logger.info("%s: %d", component, count)

        # Assert there is at least one bug for each conflated component.
        for conflated_component in self.CONFLATED_COMPONENTS:
            assert any(
                conflated_component == component
                for component, count in component_counts
            ), f"There should be at least one bug matching {conflated_component}*"

        # Assert there is at least one bug for each component the conflated components are mapped to.
        for conflated_component_mapping in self.CONFLATED_COMPONENTS_MAPPING.values():
            assert any(
                conflated_component_mapping == f"{product}::{component}"
                for product, component in product_components.values()
            ), f"There should be at least one bug in {conflated_component_mapping}"

        # Assert all conflated components are either in conflated_components_mapping or exist as components.
        for conflated_component in self.CONFLATED_COMPONENTS:
            assert conflated_component in self.CONFLATED_COMPONENTS_MAPPING or any(
                conflated_component == f"{product}::{component}"
                for product, component in product_components.values()
            ), f"It should be possible to map {conflated_component}"

        classes = {
            bug_id: component
            for bug_id, component in classes.items()
            if component in top_components
        }

        return classes, set(classes.values())

    def is_meaningful(self, product, component):
        return (
            product in self.PRODUCTS
            and component not in ["General", "Untriaged", "Foxfooding"]
        ) or (
            product in self.PRODUCT_COMPONENTS
            and component in self.PRODUCT_COMPONENTS[product]
        )

    def get_meaningful_product_components(self, full_comp_tuples, threshold_ratio=100):
        """Filter out components which does not have more than 1% of the most common component.

        Returns:
            a set of tuples which have at least 1% of the most common tuple
        """
        product_component_counts = Counter(full_comp_tuples).most_common()

        max_count = product_component_counts[0][1]
        threshold = max_count / threshold_ratio

        active_product_components = bugzilla.get_active_product_components(
            list(self.PRODUCTS) + list(self.PRODUCT_COMPONENTS)
        )

        return set(
            product_component
            for product_component, count in product_component_counts
            if count > threshold and product_component in active_product_components
        )

    def check(self):
        success = super().check()

        # Get the number of bugs per full component to fasten up the check
        bugs_number = get_product_component_count()

        # Check number 1, check that the most meaningful product components
        # still have at least a bug in this component. If the check is failing
        # that could mean that:
        # - A component has been renamed / removed
        # - A component is not used anymore by developers

        for product, component in self.meaningful_product_components:
            full_comp = f"{product}::{component}"

            if full_comp not in bugs_number:
                logger.warning(
                    "Component %r of product %r doesn't exists, failure",
                    component,
                    product,
                )
                success = False

            elif bugs_number[full_comp] <= 0:
                logger.warning(
                    "Component %r of product %r have 0 bugs or less in it, failure",
                    component,
                    product,
                )
                success = False

        # Check number 2, check that conflated components in
        # CONFLATED_COMPONENTS match at least one component which has more
        # than 0 bugs

        for conflated_component in self.CONFLATED_COMPONENTS:
            matching_components = [
                full_comp
                for full_comp in bugs_number
                if full_comp.startswith(conflated_component)
            ]

            if not matching_components:
                logger.warning("%s doesn't match any component", conflated_component)
                success = False
                continue

            matching_components_values = [
                bugs_number[full_comp]
                for full_comp in matching_components
                if bugs_number[full_comp] > 0
            ]

            if not matching_components_values:
                logger.warning(
                    "%s should match at least one component with more than 0 bugs",
                    conflated_component,
                )
                success = False

        # Check number 3, check that values of CONFLATED_COMPONENTS_MAPPING
        # still exist as components and have more than 0 bugs

        for full_comp in self.CONFLATED_COMPONENTS_MAPPING.values():
            if full_comp not in bugs_number:
                logger.warning(
                    "%s from conflated component mapping doesn't exists, failure",
                    full_comp,
                )
                success = False
            elif bugs_number[full_comp] <= 0:
                logger.warning(
                    "%s from conflated component mapping have less than 1 bug, failure",
                    full_comp,
                )
                success = False

        # Check number 4, conflated components in CONFLATED_COMPONENTS either
        # exist as components or are in CONFLATED_COMPONENTS_MAPPING

        for conflated_component in self.CONFLATED_COMPONENTS:
            in_mapping = conflated_component in self.CONFLATED_COMPONENTS_MAPPING

            matching_components = [
                full_comp
                for full_comp in bugs_number
                if full_comp.startswith(conflated_component)
            ]

            if not (matching_components or in_mapping):
                logger.warning("It should be possible to map %s", conflated_component)
                success = False
                continue

        # Check number 5, there is no component with many bugs that is not in
        # meaningful_product_components

        # Recompute the meaningful components

        def generate_meaningful_tuples():
            for full_comp, count in bugs_number.items():
                product, component = full_comp.split("::", 1)

                if not self.is_meaningful(product, component):
                    continue

                if count > 0:
                    for _ in range(count):
                        yield (product, component)

        meaningful_product_components = self.get_meaningful_product_components(
            generate_meaningful_tuples(), threshold_ratio=10
        )

        if not meaningful_product_components.issubset(
            self.meaningful_product_components
        ):
            logger.warning("Meaningful product components mismatch")

            new_meaningful_product_components = (
                meaningful_product_components.difference(
                    self.meaningful_product_components
                )
            )
            logger.info(
                "New meaningful product components %r",
                new_meaningful_product_components,
            )

            success = False

        return success

    def get_extra_data(self):
        return {"conflated_components_mapping": self.CONFLATED_COMPONENTS_MAPPING}
