# -*- coding: utf-8 -*-
"""Registry of the installed models, which live in ``models/`` in the repository.

Packages register their models as entry points in the ``bugbug.models`` group,
which map a model name to its class::

    [project.entry-points."bugbug.models"]
    defect = "bugbug_models.defect:DefectModel"

Entry points are part of a package's installed metadata: after changing them,
reinstall the package (``uv sync``) for the change to take effect.
"""

import functools
from importlib.metadata import EntryPoint, entry_points
from typing import Type

from bugbug.model import Model

ENTRY_POINT_GROUP = "bugbug.models"


@functools.cache
def _registered_models() -> dict[str, EntryPoint]:
    return {
        entry_point.name: entry_point
        for entry_point in entry_points(group=ENTRY_POINT_GROUP)
    }


def get_model_names() -> list[str]:
    """Return the names of the installed models."""
    return sorted(_registered_models())


def get_model_class(model_name: str) -> Type[Model]:
    """Import and return the class of an installed model.

    Raises:
        ValueError: If no installed package registers a model with this name.
    """
    entry_point = _registered_models().get(model_name)
    if not entry_point:
        raise ValueError(f"Invalid name {model_name}, not in {get_model_names()}")

    return entry_point.load()
