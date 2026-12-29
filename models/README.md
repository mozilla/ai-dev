# Models

The machine learning models of [bugbug](../docs/bugbug/README.md). Each subdirectory is one
package, which depends on bugbug for the data, the feature extractors and the base classes, and
can depend on other models.

They aren't published to PyPI: they ship in the bugbug images, which install all of them through
the `bugbug-models` package in [all](all/pyproject.toml), which also has the tests covering every model.

Their version is bugbug's, read from [libs/bugbug/VERSION](../libs/bugbug/VERSION).

## What's in a model folder

```
models/<name>/
  README.md               # optional: what it does and how it was evaluated
  pyproject.toml          # the package "bugbug-model-<name>" and its dependencies
  bugbug_models/          # a shared namespace package: never add an __init__.py here
    <name_snake>.py       # the model
  tests/
```

## Training a model

```sh
uv sync --package bugbug-models
uv run --no-sync bugbug-train <model>
```

`uv run --no-sync bugbug-train --help` lists the models. Those using PyTorch also need
`--extra nn` when syncing.

## Adding a model

1. Create `models/<name>/`, as in [defect](defect/pyproject.toml). Only list the dependencies
   that bugbug doesn't already have.
2. Register the model class in its `pyproject.toml`, under the name used to train and load it:

   ```toml
   [project.entry-points."bugbug.models"]
   defect = "bugbug_models.defect:DefectModel"
   ```

3. Add the package to the `dependencies` and `tool.uv.sources` of
   [all/pyproject.toml](all/pyproject.toml), and run `uv lock`.
4. Sync again: a model is only found once its package is installed.

## Testing

```sh
uv sync --package bugbug --package bugbug-models --group test
uv run --no-sync pytest models/
```
