# -*- coding: utf-8 -*-
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this file,
# You can obtain one at http://mozilla.org/MPL/2.0/.

import functools
import hashlib
import logging
import os
from typing import Any

import numpy as np
from sklearn.base import BaseEstimator, ClassifierMixin, TransformerMixin, clone

from bugbug import db, utils

logger = logging.getLogger(__name__)

# Embeddings of the bugs' text at creation, built by scripts/bug_embedder.py.
BUG_EMBEDDINGS_DB = "data/bug_embeddings.npz"
db.register(
    BUG_EMBEDDINGS_DB,
    utils.lazy_index_url(
        "project.bugbug.data_bug_embeddings.latest/artifacts/public/bug_embeddings.npz.zst"
    ),
    1,
)


def text_key(text: str) -> int:
    """Return the key of a text in the embeddings DB."""
    return int.from_bytes(
        hashlib.sha256(text.encode()).digest()[:8], "little", signed=True
    )


def read_embeddings(identity: str) -> tuple[np.ndarray, np.ndarray]:
    """Read the embeddings DB: its sorted text keys and their embeddings.

    Returns empty arrays if the DB is missing or was built by another encoder.
    """
    if os.path.exists(BUG_EMBEDDINGS_DB):
        with np.load(BUG_EMBEDDINGS_DB) as data:
            if str(data["identity"]) == identity:
                return data["keys"], data["embeddings"]

            logger.info("Ignoring the embeddings of %s", data["identity"])

    return np.zeros(0, dtype=np.int64), np.zeros((0, 0), dtype=np.float16)


@functools.lru_cache(maxsize=1)
def _read_embeddings_once(identity: str, version: tuple[int, int, int]):
    return read_embeddings(identity)


def write_embeddings(identity: str, keys: np.ndarray, embeddings: np.ndarray) -> None:
    order = np.argsort(keys, kind="stable")
    with open(BUG_EMBEDDINGS_DB, "wb") as f:
        np.savez(
            f,
            identity=np.array(identity),
            keys=keys[order],
            embeddings=embeddings[order].astype(np.float16, copy=False),
        )


# The encoder of the bug models, whose embeddings are in the DB.
GRANITE_MODEL = "ibm-granite/granite-embedding-english-r2"
GRANITE_REVISION = "47ea694b257b703fee9253d75c2b1f2985180498"


def granite_embedder(**kwargs) -> "BugTextEmbedder":
    """Return the embedder used by the bug models, whose embeddings are in the DB."""
    return BugTextEmbedder(
        model_name=GRANITE_MODEL, revision=GRANITE_REVISION, **kwargs
    )


def download_encoders() -> None:
    """Download the encoders of the bug models to the Hugging Face cache.

    The images using the models run this, so that the models load without network access.
    """
    from huggingface_hub import snapshot_download

    snapshot_download(GRANITE_MODEL, revision=GRANITE_REVISION)


@functools.cache
def load_encoder(model_name: str, revision: str) -> tuple[Any, Any]:
    """Load a Hugging Face tokenizer and encoder, once per process.

    The models using the same encoder share it. It is loaded from the Hugging Face
    cache if it is there (see download_encoders), otherwise downloaded.
    """
    import torch
    from transformers import AutoModel, AutoTokenizer

    def load(**kwargs):
        tokenizer = AutoTokenizer.from_pretrained(
            model_name, revision=revision, **kwargs
        )
        encoder = AutoModel.from_pretrained(
            model_name, revision=revision, dtype=torch.float32, **kwargs
        )
        return tokenizer, encoder

    try:
        tokenizer, encoder = load(local_files_only=True)
    except OSError:
        tokenizer, encoder = load()

    encoder.eval()
    return tokenizer, encoder


class BugTextEmbedder(BaseEstimator, TransformerMixin):
    """Embed the title and first comment of bugs with a Hugging Face encoder.

    Takes the output of BugExtractor and returns L2-normalized CLS embeddings.
    With `from_db`, i.e. until the model is saved, the embeddings are read from
    the embeddings DB, which must have all the texts. Otherwise, e.g. when
    serving, the texts are encoded, even if the DB exists. The encoder is
    loaded on first use (see load_encoder) and is not pickled with the model.
    """

    def __init__(
        self,
        model_name: str,
        revision: str,
        max_length: int = 512,
        max_comment_length: int = 1500,
        batch_size: int = 16,
        title_column: str = "title",
        comment_column: str = "first_comment",
        from_db: bool = True,
    ) -> None:
        self.model_name = model_name
        self.revision = revision
        self.max_length = max_length
        self.max_comment_length = max_comment_length
        self.batch_size = batch_size
        self.title_column = title_column
        self.comment_column = comment_column
        self.from_db = from_db

    def __getstate__(self):
        # The DB only has the bugs known when training, so a saved model encodes
        # the texts it is given.
        return super().__getstate__() | {"from_db": False}

    def fit(self, X, y=None):
        return self

    def __sklearn_tags__(self):
        tags = super().__sklearn_tags__()
        tags.requires_fit = False
        return tags

    @property
    def identity(self) -> str:
        """The encoder settings the embeddings in the DB must have been computed with."""
        return f"{self.model_name}@{self.revision} max_length={self.max_length}"

    def texts(self, X) -> list[str]:
        return [
            f"{title}\n{first_comment[: self.max_comment_length]}"
            for title, first_comment in zip(
                X[self.title_column], X[self.comment_column], strict=True
            )
        ]

    def embed(self, texts: list[str]) -> np.ndarray:
        import torch
        import torch.nn.functional as F

        tokenizer, encoder = load_encoder(self.model_name, self.revision)
        device = "cuda" if torch.cuda.is_available() else "cpu"
        encoder = encoder.to(device)

        embeddings = np.zeros(
            (len(texts), encoder.config.hidden_size), dtype=np.float32
        )
        # Batching texts of similar length reduces the padding to encode.
        order = np.argsort([len(text) for text in texts], kind="stable")
        with torch.inference_mode():
            for i, start in enumerate(range(0, len(texts), self.batch_size)):
                batch = order[start : start + self.batch_size]
                inputs = tokenizer(
                    [texts[j] for j in batch],
                    truncation=True,
                    max_length=self.max_length,
                    padding=True,
                    return_tensors="pt",
                ).to(device)
                cls = encoder(**inputs).last_hidden_state[:, 0]
                embeddings[batch] = F.normalize(cls, dim=-1).cpu().numpy()

                if i % 1000 == 0 and i > 0:
                    logger.info("Embedded %d/%d texts", start, len(texts))

        return embeddings

    def transform(self, X) -> np.ndarray:
        texts = self.texts(X)

        if not self.from_db:
            return self.embed(texts)

        # The same bugs are transformed several times when training (fit,
        # evaluation, retraining), so the DB is only read again when it changes.
        stat = os.stat(BUG_EMBEDDINGS_DB)
        db_keys, db_embeddings = _read_embeddings_once(
            self.identity, (stat.st_ino, stat.st_mtime_ns, stat.st_size)
        )
        keys = np.array([text_key(text) for text in texts], dtype=np.int64)
        if len(db_keys) == 0:
            missing = len(texts)
        else:
            positions = np.minimum(np.searchsorted(db_keys, keys), len(db_keys) - 1)
            missing = int((db_keys[positions] != keys).sum())
        if missing:
            raise ValueError(
                f"{missing}/{len(texts)} texts are not in {BUG_EMBEDDINGS_DB} (for "
                f"{self.identity}): the bug-embeddings task hasn't embedded all bugs"
            )
        return db_embeddings[positions].astype(np.float32)


class NeighborBlendClassifier(BaseEstimator, ClassifierMixin):
    """Average a classifier's probabilities with those of the nearest training items.

    The neighbors' labels are weighted by their (sample-weighted) similarity,
    exp(cosine / temperature), so the inputs must be L2-normalized embeddings.
    The training embeddings are kept with the model, in float16. Training items
    nearly identical to the input (cosine >= `max_similarity`) are not neighbors:
    an item is not its own neighbor when predicting the training items, so the
    scores on the training set are not inflated.
    """

    def __init__(
        self,
        estimator,
        n_neighbors: int = 20,
        temperature: float = 0.05,
        weight: float = 0.7,
        max_similarity: float = 0.999,
    ) -> None:
        self.estimator = estimator
        self.n_neighbors = n_neighbors
        self.temperature = temperature
        self.weight = weight
        self.max_similarity = max_similarity

    def fit(self, X, y, sample_weight=None):
        self.estimator_ = clone(self.estimator).fit(X, y, sample_weight=sample_weight)
        self.classes_ = self.estimator_.classes_
        self.n_features_in_ = self.estimator_.n_features_in_
        self.X_ = np.asarray(X, dtype=np.float16)
        self.y_ = np.searchsorted(self.classes_, y)
        self.sample_weight_ = (
            np.ones(len(self.y_), dtype=np.float32)
            if sample_weight is None
            else np.asarray(sample_weight, dtype=np.float32)
        )
        return self

    def neighbor_proba(self, X) -> np.ndarray:
        X = np.asarray(X, dtype=np.float32)
        k = min(self.n_neighbors, len(self.y_))
        proba = np.zeros((len(X), len(self.classes_)), dtype=np.float32)
        train = self.X_.astype(np.float32)
        # Chunks bound the memory used by the similarity matrix.
        for start in range(0, len(X), 1000):
            similarities = X[start : start + 1000] @ train.T
            similarities[similarities >= self.max_similarity] = -np.inf
            top = np.argpartition(-similarities, k - 1, axis=1)[:, :k]
            weights = (
                np.exp(
                    (np.take_along_axis(similarities, top, 1) - 1) / self.temperature
                )
                * self.sample_weight_[top]
            )
            rows = np.arange(len(top))[:, None]
            np.add.at(proba[start : start + len(top)], (rows, self.y_[top]), weights)

        # Items with only nearly identical training items have no neighbors.
        totals = proba.sum(axis=1, keepdims=True)
        return np.divide(
            proba, totals, out=np.full_like(proba, np.nan), where=totals > 0
        )

    def predict_proba(self, X) -> np.ndarray:
        proba = self.estimator_.predict_proba(X)
        neighbor_proba = self.neighbor_proba(X)
        neighbor_proba = np.where(np.isnan(neighbor_proba), proba, neighbor_proba)
        return self.weight * proba + (1 - self.weight) * neighbor_proba

    def predict(self, X) -> np.ndarray:
        return self.classes_[self.predict_proba(X).argmax(axis=1)]
