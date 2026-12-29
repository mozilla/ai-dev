# -*- coding: utf-8 -*-
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this file,
# You can obtain one at http://mozilla.org/MPL/2.0/.

"""Embed the text of every bug at creation, for the models using text embeddings.

Writes ``bug_embeddings.npz``, keyed by the text, where the models read the
embeddings of their training bugs (see ``bugbug.text_embedding``). Each run
embeds the texts that are not in the previous snapshot, newest bugs first, so
a run cut short by its time budget is resumed by the next one. The models can
only be trained once all the bugs are embedded: such a run exits with
``INCOMPLETE_EXIT_CODE`` after writing its snapshot, so that Taskcluster retries
the task, which resumes it, and the training tasks don't start before.
"""

import argparse
import logging
import os
import sys
import time
from multiprocessing import Pool

import numpy as np

from bugbug import bug_features, bug_snapshot, bugzilla, db, utils
from bugbug.perf.datasets import load_previous_snapshot
from bugbug.text_embedding import (
    BUG_EMBEDDINGS_DB,
    granite_embedder,
    read_embeddings,
    text_key,
    write_embeddings,
)
from bugbug.utils import zstd_compress

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

CHUNK_SIZE = 2000

# The exit code when bugs are left to embed, on which the task is retried (see
# onExitStatus in the data pipeline).
INCOMPLETE_EXIT_CODE = 75


def creation_texts(extractor, embedder):
    """Yield the creation time and text at creation of every bug."""
    bugs = []

    def flush():
        X = extractor.transform(lambda: iter(bugs))
        yield from zip(
            (bug["creation_time"] for bug in bugs), embedder.texts(X), strict=True
        )
        bugs.clear()

    with Pool() as p:
        for bug in p.imap(bug_snapshot.rollback, bugzilla.get_bugs(), chunksize=256):
            bugs.append(bug)
            if len(bugs) == CHUNK_SIZE:
                yield from flush()

    if bugs:
        yield from flush()


def previous_run_url() -> str | None:
    """Return the URL of the DB written by the last run of this task that has one.

    The index doesn't have the tasks that failed, and for a task that is rerun it
    looks for the DB in the current run.
    """
    for run_id in reversed(range(int(os.environ.get("RUN_ID", 0)))):
        url = (
            f"{utils.get_taskcluster_root_url()}/api/queue/v1/task/{os.environ['TASK_ID']}"
            f"/runs/{run_id}/artifacts/public/{os.path.basename(BUG_EMBEDDINGS_DB)}.zst"
        )
        if utils.get_session("taskcluster").head(url, allow_redirects=True).ok:
            return url

    return None


def embed(time_budget: float | None, limit: int | None) -> None:
    deadline = None if time_budget is None else time.monotonic() + time_budget * 3600

    assert db.download(bugzilla.BUGS_DB)
    if url := previous_run_url():
        db.DATABASES[BUG_EMBEDDINGS_DB]["url"] = url
    load_previous_snapshot(BUG_EMBEDDINGS_DB)

    # The title and first comment as written, without the cleanup functions.
    extractor = bug_features.BugExtractor([], [])
    embedder = granite_embedder()

    old_keys, old_embeddings = read_embeddings(embedder.identity)
    old_positions = {key: i for i, key in enumerate(old_keys.tolist())}

    kept = []
    pending = {}
    for creation_time, text in creation_texts(extractor, embedder):
        key = text_key(text)
        if key in old_positions:
            kept.append(old_positions[key])
        else:
            pending[key] = (creation_time, text)

    # Texts which are no longer the text of a bug at creation are dropped.
    kept_positions = np.unique(np.array(kept, dtype=np.int64))
    keys = [old_keys[kept_positions]]
    embeddings = [old_embeddings[kept_positions]]
    # The embeddings are large, so the copies that are no longer needed are freed.
    del old_keys, old_embeddings, old_positions
    logger.info(
        "%d texts already embedded, %d to embed", len(kept_positions), len(pending)
    )

    # The newest bugs are the most useful, as models are trained on recent bugs.
    todo = sorted(pending.items(), key=lambda item: item[1][0], reverse=True)
    if limit is not None:
        todo = todo[:limit]

    done = 0
    for start in range(0, len(todo), CHUNK_SIZE):
        if deadline is not None and time.monotonic() > deadline:
            logger.info("Time budget exhausted, the next run will continue")
            break

        chunk = todo[start : start + CHUNK_SIZE]
        keys.append(np.array([key for key, _ in chunk], dtype=np.int64))
        embeddings.append(
            embedder.embed([text for _, (_, text) in chunk]).astype(np.float16)
        )
        done += len(chunk)
        logger.info("Embedded %d/%d texts", done, len(todo))

    all_keys = np.concatenate(keys)
    parts = [e for e in embeddings if len(e)]
    del embeddings
    all_embeddings = (
        np.concatenate(parts) if parts else np.zeros((0, 0), dtype=np.float16)
    )
    del parts
    write_embeddings(embedder.identity, all_keys, all_embeddings)
    zstd_compress(BUG_EMBEDDINGS_DB)
    logger.info("%d texts embedded", len(all_keys))

    # The artifacts are uploaded in this case too, so the next run can resume.
    if done < len(pending):
        logger.warning("%d texts are left to embed", len(pending) - done)
        sys.exit(INCOMPLETE_EXIT_CODE)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--time-budget",
        type=float,
        metavar="HOURS",
        help="Stop embedding after this long and write what was embedded; the next run continues.",
    )
    parser.add_argument(
        "--limit", type=int, help="Embed at most this many texts, newest first."
    )
    args = parser.parse_args()
    embed(args.time_budget, args.limit)


if __name__ == "__main__":
    main()
