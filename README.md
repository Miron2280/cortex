<p align="center"><strong>English</strong> · <a href="docs/i18n/README.ru.md">Русский</a> · <a href="docs/i18n/README.zh-CN.md">简体中文</a> · <a href="docs/i18n/README.es.md">Español</a> · <a href="docs/i18n/README.ja.md">日本語</a> · <a href="docs/i18n/README.de.md">Deutsch</a> · <a href="docs/i18n/README.pt-BR.md">Português (BR)</a> · <a href="docs/i18n/README.fr.md">Français</a></p>

<p align="center"><img src="docs/assets/cortex.svg" width="896" alt="Cortex · Local project memory for coding agents"></p>

<p align="center"><strong>Local project memory for coding agents</strong></p>

<p align="center">
  <a href="#quick-start"><img height="40" alt="Quick start" src="docs/assets/en/start.svg"></a>
  <a href="#mcp"><img height="40" alt="Connect MCP" src="docs/assets/en/connect.svg"></a>
  <a href="docs/architecture.md"><img height="40" alt="Code map" src="docs/assets/en/map.svg"></a>
</p>

<p align="center">
  <a href="https://github.com/Miron2280/cortex/actions/workflows/check.yml"><img src="https://github.com/Miron2280/cortex/actions/workflows/check.yml/badge.svg?branch=main" alt="Checks: Windows + Linux"></a>
  · <a href="docs/guide.md">Guide</a> · <a href="docs/README.md">Docs</a> · <a href="examples/beacon.py">Beacon 2280</a> · <a href="https://github.com/Miron2280/cortex/issues">Issues</a>
</p>

Cortex tracks Git commits, code references and unfinished checks. A new agent can pick up the task without the whole chat. Indexing runs locally without a model key.

<a name="quick-start"></a>

## Quick start

You need Git, Python 3.12+ and [uv](https://docs.astral.sh/uv/). Run these commands in a new directory. Use a Git clone, not a ZIP.

```sh
git clone https://github.com/Miron2280/cortex.git
cd cortex
uv sync --locked
uv run --locked python dev.py --project cortex-demo index . HEAD
uv run --locked python dev.py --project cortex-demo doctor
uv run --locked python dev.py --project cortex-demo context next_action --budget 4000
```

Look for `workspace.state = matches` in the health check. `model_called = false` is expected. For TypeScript semantic references, also run `npm ci --ignore-scripts` with Node.js installed.

<a name="mcp"></a>

## Connect a client · MCP

Pick one. Each command prints configuration, **not** an installation. Review the generated `install` line, run it, then use `check`. Other stdio MCP clients can use `configuration`. Only the optional Hermes integration adds automatic hooks.

```sh
uv run --locked python dev.py connect claude
uv run --locked python dev.py connect codex
uv run --locked python dev.py connect hermes
```

## Code map

```mermaid
flowchart LR
    G["Git commit"] --> I["Local index"] --> C["Code context"]
    T["Task journal"] --> H["Handoff"]
    C --> A["CLI / MCP"]
    H --> A
```

[Try the interactive graph](docs/architecture.md#atlas) · [Code map](cortex/README.md) · [API](dev.py)

<details>
<summary><strong>Where is this defined?</strong></summary>

Start with a short, size-limited context packet, then open the exact lines you need.

`context → inspect_file` · [brief.py](cortex/index/brief.py)

</details>

<details>
<summary><strong>What might break?</strong></summary>

Trace calls across supported languages, including Go, Rust, C# and Java. Links are candidates, not runtime proof. [Pin a scope and see what changed under an earlier conclusion](docs/universal.md).

[Compare business rules](docs/business.md) before changing a metric. An index records formula candidates; a person decides which definitions or exceptions apply. Compare sample outcomes without running project code.

`impact → workbench map` · [graph.py](cortex/index/graph.py)

</details>

<details>
<summary><strong>Where did the last agent stop?</strong></summary>

Read the decisions, open requirements and checks for a task. Verify the commit before continuing.

`task_status → workbench handover` · [handoff.py](cortex/workflow/handoff.py)

</details>

<details>
<summary><strong>Cortex Beacon 2280 · Walk the graph</strong></summary>

Follow the two outgoing calls starting at `beacon_2280`. Which profile is at the other end? You can read the sample without executing it.

```sh
uv run --locked python dev.py --project cortex-demo impact beacon_2280 --direction outgoing
uv run --locked python dev.py --project cortex-demo impact follow_signal --direction outgoing
uv run --locked python dev.py --project cortex-demo inspect examples/beacon.py --start 4 --count 2
```

[Sample: examples/beacon.py](examples/beacon.py)

</details>

## Data and limits

The SQLite database contains unencrypted source text. Only index trusted repositories. A connected client can send excerpts to its model. Keep different trust domains in separate databases. Fewer reads do not guarantee a lower bill.

[Security](.github/SECURITY.md) · [Testing](.github/CONTRIBUTING.md) · [License and reuse](docs/publication.md) · [Changelog](CHANGELOG.md)

---

Author: [Miron2280](https://github.com/Miron2280) · [CITATION.cff](CITATION.cff) · [llms.txt](llms.txt)
