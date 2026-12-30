# Changelog

## Unreleased

- [Business rules](docs/business.md): refresh the Git index once for version 7. Track observed formulas separately from reviewed decisions, compare scalar and grouped outcomes, and check approved sources on a clean revision. The Atlas shows conflicts without storing sample rows in the map.

- Rebuild older indexes once to apply YAML list redaction and built-in analyzer precedence. Saved packs for newly supported extensions are retained but inactive. Desktop links remain readable for legacy Python and TypeScript snapshots before reindexing.
- Track a task's static dependency scope with `pin_scope`. Recompute it with `recheck` after an index refresh. See removed edges, changed tests and a path to changed dependencies in the next session. A matching footprint is not an approval.
- Added local multi-language and domain analysis, CLI-only evidence imports, in-memory folder/ZIP analysis, literal language packs, `depth`, `facts`, `bridge`, and coverage in the existing map. Indexing now includes common configuration formats; review exclusions and permissions before use.
- Optional `serve --compact`, `watch-index` and `distill` reduce schema and output overhead without replacing the default client workflow. See [limits and examples](docs/universal.md).

- Grouped the implementation by responsibility under `cortex/`. The CLI and MCP entry point remains `dev.py`. Tests live under `tests/`. Use `python -m scripts.<name>` for maintenance.
- Added localized navigation, an architecture map and a reproducible offline graph exercise.
- Use canonical temporary paths in Windows test fixtures, including runners that return short path names.

## 2.4.0 — first public snapshot

- Local, commit-aware context and syntax graphs for Python, TypeScript and TSX.
- CLI and stdio MCP access to a shared task journal, change checks and handoffs.
- Optional Hermes Desktop integration with observation, guidance and guard modes.
- Eight localized quick starts, an offline call-graph exercise and a machine-readable citation.

The public history starts at this snapshot; it does not contain prior private development history.
