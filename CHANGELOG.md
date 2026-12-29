# Changelog

## Unreleased

- Grouped the implementation by responsibility under `cortex/`. The CLI and MCP entry point remains `dev.py`. Tests live under `tests/`. Use `python -m scripts.<name>` for maintenance.
- Added localized navigation, an architecture map and a reproducible offline graph exercise.
- Use canonical temporary paths in Windows test fixtures, including runners that return short path names.

## 2.4.0 — first public snapshot

- Local, commit-aware context and syntax graphs for Python, TypeScript and TSX.
- CLI and stdio MCP access to a shared task journal, change checks and handoffs.
- Optional Hermes Desktop integration with observation, guidance and guard modes.
- Eight localized quick starts, an offline call-graph exercise and a machine-readable citation.

The public history starts at this snapshot; it does not contain prior private development history.
