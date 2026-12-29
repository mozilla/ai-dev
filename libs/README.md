# Shared libraries

Reusable Python packages. Any project can use them, inside or outside this repository: they are
members of its uv workspace, and are published to PyPI under the `name` in their
`pyproject.toml`, which can differ from the directory name.

## Using a library in this repository

Add it to the `pyproject.toml` of the package that needs it, by its name on PyPI, then run
`uv lock`:

```toml
[project]
dependencies = [
    "lando-client",
]

[tool.uv.sources]
lando-client = { workspace = true }
```

This uses the code in this repository, not the release on PyPI, so changing a library doesn't
need a release for the rest of the repository to use it.

## Testing

```sh
cd libs/<name>
uv run --all-extras pytest
```

## Releasing

Change the library's `VERSION` file. When that reaches `master`, the
[publish-libs.yml](../.github/workflows/publish-libs.yml) workflow builds the library and
publishes that version to PyPI. Changes that don't touch `VERSION` aren't published.

A version can be published only once. To fix a bad release, publish a new version.

To publish without changing `VERSION`, such as after a failed run, start the workflow from the
[Actions tab](https://github.com/mozilla/ai-dev/actions/workflows/publish-libs.yml). Give it
the library's directory name to publish its current version, or `all` to publish every current
version that isn't on PyPI yet.

The exception is [bugbug](bugbug/): this workflow skips it, and Taskcluster publishes it when a
version tag is pushed.

## Adding a library

1. Create `libs/<name>/` with a `VERSION` file and a `pyproject.toml` that reads its version
   from it, as in [lando-client](lando-client/pyproject.toml). The workspace includes it
   automatically.
2. Check that its name is free on PyPI. If it's taken, add a `moz-` prefix to the name in
   `pyproject.toml`; the directory doesn't need it.
3. Run `uv lock`.
4. Add its tests to the libs tests task in [.taskcluster.yml](../.taskcluster.yml).
5. If a different team should review its changes, add it to
   [CODEOWNERS](../.github/CODEOWNERS).
6. [Set up publishing](#setting-up-publishing-on-pypi) **before merging**. Adding the `VERSION`
   file already triggers a release, which fails without this.

### Setting up publishing on PyPI

The workflow uses [Trusted Publishing](https://docs.pypi.org/trusted-publishers/) instead of a
token, so each project on PyPI has to trust this repository. Add a GitHub publisher in:

- **For a new project**: the publishing page of the
  [ai4dev organization](https://pypi.org/manage/organization/ai4dev/publishing/). The first
  release creates the project. Until then, the name isn't reserved.
- **For a project that is already on PyPI**:
  `https://pypi.org/manage/project/<name on PyPI>/settings/publishing/`. Only an owner of the
  project can do this. Set `VERSION` to a version that isn't on PyPI yet, or the first run fails.

Use these values:

| Field             | Value                                              |
| ----------------- | -------------------------------------------------- |
| PyPI project name | The `name` in `pyproject.toml` (new projects only) |
| Owner             | `mozilla`                                          |
| Repository name   | `ai-dev`                                           |
| Workflow name     | `publish-libs.yml`                                 |
| Environment name  | `pypi`                                             |
