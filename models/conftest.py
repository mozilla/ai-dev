# -*- coding: utf-8 -*-
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this file,
# You can obtain one at http://mozilla.org/MPL/2.0/.

import shutil
from pathlib import Path

import pytest

from bugbug import bugzilla, repository

# The models are tested on the same data as bugbug.
FIXTURES_DIR = (
    Path(__file__).resolve().parents[1] / "libs" / "bugbug" / "tests" / "fixtures"
)


@pytest.fixture(autouse=True)
def taskcluster_root_url(monkeypatch):
    # A fake deployment, so that tests don't depend on where they run.
    monkeypatch.setenv("TASKCLUSTER_ROOT_URL", "https://tc.example.com")
    monkeypatch.delenv("BUGBUG_INDEX_ROOT_URL", raising=False)


@pytest.fixture(autouse=True)
def mock_data(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()

    for db_path in (
        bugzilla.BUGS_DB,
        repository.COMMITS_DB,
        "data/github_webcompat_web-bugs_issues.json",
    ):
        name = Path(db_path).name
        shutil.copyfile(FIXTURES_DIR / name, data_dir / name)
        (data_dir / f"{name}.zst.etag").write_text("etag")

    monkeypatch.chdir(tmp_path)
