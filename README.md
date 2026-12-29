**English** · [Русский](README.ru.md) · [简体中文](README.zh-CN.md) · [Español](README.es.md) · [日本語](README.ja.md) · [Deutsch](README.de.md) · [Português (BR)](README.pt-BR.md) · [Français](README.fr.md)

# Cortex

**Local project memory for coding agents**

A second agent can pick up a change without rereading the entire chat. Cortex indexes a Git commit, follows code references and keeps a record of what was decided, what failed and what still needs checking. Use the CLI or connect an MCP client. No model key is needed to build the index.

[Guide](GUIDE.md) · [Security](SECURITY.md) · [Testing](CONTRIBUTING.md) · [MCP](GUIDE.md#connect) · [CLI](GUIDE.md#cli) · [CITATION.cff](CITATION.cff)

## What can I ask?

| | CLI / MCP |
| :--- | :--- |
| **Where is this defined?** | `context` → `inspect_file` · Start with a short, size-limited context packet, then open the exact lines you need. |
| **What might break?** | `impact` → `workbench map` · Trace callers and references in Python, TypeScript and TSX. These are candidates, not proof of runtime behavior. |
| **Where did the last agent stop?** | `task_status` → `workbench handover` · Read the decisions, open requirements and checks for a task. Verify the commit before continuing. |

## Try it on Cortex itself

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

### Cortex Beacon 2280

Follow the two outgoing calls starting at `beacon_2280`. Which profile is at the other end? You can read the sample without executing it.

```sh
uv run --locked python dev.py --project cortex-demo impact beacon_2280 --direction outgoing
uv run --locked python dev.py --project cortex-demo impact follow_signal --direction outgoing
uv run --locked python dev.py --project cortex-demo inspect examples/beacon.py --start 4 --count 2
```

[Sample: examples/beacon.py](examples/beacon.py)

## Connect a client

Pick one. Each command prints configuration, **not** an installation. Review the generated `install` line, run it, then use `check`. Other stdio MCP clients can use `configuration`. Only the optional Hermes integration adds automatic hooks.

```sh
uv run --locked python dev.py connect claude
uv run --locked python dev.py connect codex
uv run --locked python dev.py connect hermes
```

## Data and limits

The SQLite database contains unencrypted source text. Only index trusted repositories. A connected client can send excerpts to its model. Keep different trust domains in separate databases. Fewer reads do not guarantee a lower bill.

<details>
<summary>More references in Russian</summary>

[GUIDE-RU](GUIDE-RU.md) · [CLIENTS](CLIENTS.md) · [CONTEXT](CONTEXT.md) · [CONTINUITY](CONTINUITY.md) · [TASKS](TASKS.md) · [INSIGHTS](INSIGHTS.md) · [CONTROL](CONTROL.md) · [DESKTOP](DESKTOP.md) · [SERVER](SERVER.md) · [WORKBENCH](WORKBENCH.md) · [PROCESS](PROCESS.md) · [GREENFIELD](GREENFIELD.md)

</details>

---

Author: [Miron2280](https://github.com/Miron2280) · [License and reuse](PUBLIC.md) · [llms.txt](llms.txt) · [Changelog](CHANGELOG.md)
