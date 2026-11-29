# -*- coding: utf-8 -*-
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this file,
# You can obtain one at http://mozilla.org/MPL/2.0/.

import importlib.util
import json
import os
import shutil

import jsone
import jsonschema
import pytest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
INFRA_DIR = os.path.join(REPO_ROOT, "infra", "bugbug")

_spec = importlib.util.spec_from_file_location(
    "set_hook_version", os.path.join(INFRA_DIR, "set_hook_version.py")
)
assert _spec is not None and _spec.loader is not None
_set_hook_version = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_set_hook_version)
set_hook = _set_hook_version.set_hook

with open(os.path.join(REPO_ROOT, "libs", "bugbug", "VERSION")) as f:
    version = f.read().strip()

parameters = [
    (
        os.path.realpath(
            os.path.join(INFRA_DIR, "taskcluster-hook-data-pipeline.json")
        ),
        {},
    ),
    (
        os.path.realpath(
            os.path.join(INFRA_DIR, "taskcluster-hook-check-models-start.json")
        ),
        {},
    ),
    (
        os.path.realpath(
            os.path.join(INFRA_DIR, "taskcluster-hook-classify-patch.json")
        ),
        {"PHABRICATOR_DEPLOYMENT": "prod", "DIFF_ID": 123},
    ),
    (
        os.path.realpath(
            os.path.join(INFRA_DIR, "taskcluster-hook-landings-risk-report.json")
        ),
        {},
    ),
]

for infra_path in os.listdir(INFRA_DIR):
    if not infra_path.startswith("taskcluster-hook-"):
        continue

    assert any(
        path == os.path.realpath(os.path.join(INFRA_DIR, infra_path))
        for path, payload in parameters
    ), f"{infra_path} not found"


@pytest.mark.parametrize("hook_file,payload", parameters)
def test_jsone_validates(tmp_path, hook_file, payload):
    tmp_hook_file = tmp_path / "hook.json"

    shutil.copyfile(hook_file, tmp_hook_file)

    set_hook(tmp_hook_file, version)

    with open(tmp_hook_file, "r") as f:
        hook_content = json.load(f)

    jsonschema.validate(instance=payload, schema=hook_content["triggerSchema"])

    jsone.render(hook_content, context={"payload": payload})
