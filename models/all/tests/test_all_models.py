# -*- coding: utf-8 -*-
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this file,
# You can obtain one at http://mozilla.org/MPL/2.0/.

import tomllib
from logging import INFO, basicConfig, getLogger
from pathlib import Path

import pytest
from sklearn.utils.validation import check_is_fitted

from bugbug import model
from bugbug.models import get_model_class, get_model_names

basicConfig(level=INFO)
logger = getLogger(__name__)

MODELS_DIR = Path(__file__).resolve().parents[2]


def test_bugbug_models_depends_on_every_model():
    """The images only install the models bugbug-models depends on."""
    with (MODELS_DIR / "all" / "pyproject.toml").open("rb") as f:
        dependencies = tomllib.load(f)["project"]["dependencies"]

    names = []
    for pyproject in MODELS_DIR.glob("*/pyproject.toml"):
        with pyproject.open("rb") as f:
            names.append(tomllib.load(f)["project"]["name"])
    names.remove("bugbug-models")

    assert sorted(dependencies) == sorted(names)


def test_import_all_models():
    """Try loading all defined models to ensure that their full qualified names are still good.

    Iterates over all known model names and attempts to import them.
    """
    model_names = get_model_names()
    assert model_names, "No model is registered"

    for model_name in model_names:
        logger.info("Try loading model %s", model_name)
        get_model_class(model_name)


@pytest.mark.parametrize("model_name", get_model_names())
def test_extraction_pipeline_is_stateless(model_name):
    """The extraction pipelines are applied before splitting, so they must not need fitting (#3818)."""
    # Some models (e.g. transformer-based ones) have no extraction pipeline.
    extraction_pipeline = getattr(
        get_model_class(model_name)(), "extraction_pipeline", None
    )
    if extraction_pipeline is not None:
        check_is_fitted(extraction_pipeline)


def test_component_is_bugmodel():
    model_class = get_model_class("component")
    assert issubclass(model_class, model.BugModel)
    model_class = get_model_class("regression")
    assert issubclass(model_class, model.BugModel)


def test_backout_is_commitmodel():
    model_class = get_model_class("backout")
    assert issubclass(model_class, model.CommitModel)
