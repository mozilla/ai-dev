# -*- coding: utf-8 -*-
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this file,
# You can obtain one at http://mozilla.org/MPL/2.0/.

from bugbug_http import model_names


def model_name_schema(spec, path, method):
    parameters = spec["paths"][path][method]["parameters"]
    return next(
        parameter["schema"]
        for parameter in parameters
        if parameter["name"] == "model_name"
    )


def test_swagger(client):
    # The spec is generated from the docstrings of all routes, so a single
    # malformed docstring would make it fail for every endpoint.
    rv = client.get("/swagger")

    assert rv.status_code == 200
    spec = rv.json
    batch = spec["paths"]["/{model_name}/predict/broken_site_report/batch"]["post"]
    schema = batch["requestBody"]["content"]["application/json"]["schema"]
    assert schema["properties"]["reports"]["type"] == "array"

    # Each kind of endpoint only advertises model names it accepts.
    bug_paths = [
        ("/{model_name}/predict/{bug_id}", "get"),
        ("/{model_name}/predict/batch", "post"),
    ]
    for path, method in bug_paths:
        schema = model_name_schema(spec, path, method)
        assert set(schema["enum"]) == set(model_names.BUG_MODELS)

    issue_paths = [
        ("/{model_name}/predict/github/{owner}/{repo}/{issue_num}", "get"),
        ("/{model_name}/predict/broken_site_report/batch", "post"),
    ]
    for path, method in issue_paths:
        schema = model_name_schema(spec, path, method)
        assert set(schema["enum"]) == set(model_names.ISSUE_MODELS)

    components = spec["components"]["schemas"]
    assert "BugModelName" in components
    assert "IssueModelName" in components
    assert "ModelName" not in components
    assert set(components["BugModelName"]["properties"]["model_name"]["enum"]) == set(
        model_names.BUG_MODELS
    )
    assert set(components["IssueModelName"]["properties"]["model_name"]["enum"]) == set(
        model_names.ISSUE_MODELS
    )

    # The results of the bugs are described by their component, not by its name.
    bugs = spec["paths"]["/{model_name}/predict/bugs/{branch}"]["post"]
    schema = bugs["responses"]["200"]["content"]["application/json"]["schema"]
    assert schema["properties"]["bugs"]["additionalProperties"] == {
        "$ref": "#/components/schemas/BugCommitsPrediction"
    }
    assert "BugCommitsPrediction" in spec["components"]["schemas"]
