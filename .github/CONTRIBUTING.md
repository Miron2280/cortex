# Testing and feedback

See the [code map](../cortex/README.md) to find the module and its tests. Run maintenance commands from the repository root using `python -m scripts.<name>`.

Use [Issues](https://github.com/Miron2280/cortex/issues) for reproducible bugs and feature requests. Include the commit, OS, Python version, command, expected result and actual result. Use a minimal synthetic repository. Never attach a real database, credentials, session logs or private source. Report sensitive problems [privately](SECURITY.md).

## Local checks

Use a fresh Git clone with Git, uv, Python 3.12+ and Node.js with npm. From the project root:

```sh
uv sync --locked
npm ci --ignore-scripts
uv run --locked python -m scripts.build_desktop --check
uv run --locked python -m unittest discover -q
uv run --locked python -m scripts.smoke
uv run --locked python -m scripts.smoke_tasks
git diff --check
```

The tests use disposable workspaces. Core checks do not need a model key. The two optional plugin integration tests require an installed Hermes environment and the Desktop SDK with a browser; see [Desktop](../docs/ru/desktop.md). Edit the modules in `extensions/dev-system/ui/`, then regenerate `extensions/dev-system/desktop/plugin.js` with `uv run --locked python -m scripts.build_desktop`.

## Documentation

Each README has the same language switcher, commands and privacy caveats. Use relative links so the docs work on forks. Add new public filenames explicitly to the snapshot allowlist and to the navigation test. Do not copy private task IDs or measurements into examples. See [publication and reuse](../docs/publication.md).
