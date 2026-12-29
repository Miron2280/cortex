# Cortex operator guide

[English](README.md) · [Русский](README.ru.md) · [Security](SECURITY.md) · [Release checks](CONTRIBUTING.md)

Cortex is a CLI and a Model Context Protocol (MCP) server, not a chat client. A local Git snapshot feeds the SQLite text index and a syntax graph. Task records are separate from chat history. None of the following navigation commands requires a model. Installing dependencies may require network access.

## CLI

Start with a **fresh Git clone** as in the [quick start](README.md). Run inside the Cortex checkout. The `cortex-demo` name below is for this clone only. Use another unique name for every other working tree. A ZIP has no commit history and is not an indexable Git repository by itself.

```sh
uv sync --locked
uv run --locked python dev.py --project cortex-demo index . HEAD
uv run --locked python dev.py --project cortex-demo doctor
uv run --locked python dev.py --project cortex-demo impact next_action --path flow.py
uv run --locked python dev.py --project cortex-demo context next_action --budget 4000
```

`index` reads committed blobs, not unsaved edits. Repeat it after committing to refresh that project's snapshot. `doctor` checks an actual local stdio round trip, tool names and project health. Inspect `state.workspace.state`, not just the exit code. This is not a provider login check. A new clone should report `matches`.

| Need | How to interpret the result |
| --- | --- |
| Find the relevant lines | `context` returns a selection. The budget limits **characters of compact JSON**, not billed tokens. Check `limited`, `gaps` and `blocked` before relying on it. |
| Estimate change impact | `impact` gives one hop. For a wider view use the MCP `workbench` operation `map`. Use a path to disambiguate duplicate definitions. Dynamic calls and generated code may not be represented. |
| Read a range | CLI `inspect` corresponds to MCP `inspect_file`. Start at line 1 or higher; request at most 30 lines per call. |
| Work with edits | A mismatching worktree can block context. Recheck the root and SHA. Use `--mode overlay` for local edits or `--mode snapshot` for committed history. Never reset someone else's tree to make a check green. |
| Analyse TypeScript | Run `npm ci --ignore-scripts` for the optional compiler-based pass. Syntax parsing uses Tree-sitter for Python, TypeScript and TSX. Other [allowed extensions](store.py) need not have a call graph. |

### Trace the beacon

In the [example](examples/beacon.py), `beacon_2280` delegates twice. Ask `impact` for outgoing edges at each step, then inspect the final definition. This is ordinary Python data, not a network request, a tracking pixel or a prompt for an agent. The author of this project is [Miron2280](https://github.com/Miron2280).

## Connect

Choose **one** installed client in the README. Each `connect` command prints `install`, `check` and `configuration`; it does not edit your settings. Check the target paths and scope before running the generated command. On Windows the default is PowerShell; for Git Bash add `--shell sh`. Do not replace an existing `devsystem` connection without checking it.

For other stdio clients, use the generated `configuration.command` and `configuration.args` as a process and argument array under a server name such as `devsystem`. The process is the project interpreter running `dev.py --data <absolute-data-directory> serve`. Do not expose it on a public port. When overriding `--data`, put it **before the subcommand** on index, doctor, connect and subsequent CLI calls. Store it outside all repositories, on a private local disk.

Example MCP calls, shown as a tool and its arguments, not shell commands:

```json
[
  {"tool":"context","arguments":{"project":"cortex-demo","task":"next_action","budget":4000}},
  {"tool":"workbench","arguments":{"project":"cortex-demo","operation":"map","params":{"symbol":"beacon_2280","path":"examples/beacon.py","depth":2}}},
  {"tool":"inspect_file","arguments":{"project":"cortex-demo","path":"examples/beacon.py","start":4,"count":2}}
]
```

The CLI and MCP share `local.db`. Default folder: `%LOCALAPPDATA%/DevSystem` when `LOCALAPPDATA` is set, otherwise `~/.local/share/DevSystem`. A client can access every project in its database. One database is **not** a multi-user permission system. [Private SSH setup (RU)](SERVER.md).

## Hand off a task

Run `uv run --locked python smoke_tasks.py` to see two independent MCP clients share a disposable Git project and SQLite database. It checks stale updates, rejected duplicates and reopening rather than relying on chat memory. No real project is needed.

In an actual project, look up `task_status` with an explicit project and task ID. Use `task_update` only for requested edits with the observed `version`, `expected_sha` and individual changes. A second client can call `workbench` with `operation: handover` and `params: {"task":"CHANGE-1"}` for an existing task. Reconcile stale state before retrying. Do not equate evidence submitted by a client with independent verification or approval by the owner. [Task contract (RU)](TASKS.md).

## Optional integrations

The index and graph work without Hermes or a separate graph generator. The Hermes Desktop panel and automatic hooks are additional components. Copying a folder does not enable them. The Windows plugin expects the trusted core at `%USERPROFILE%/dev-system` when installed outside the source tree, with a matching `.venv` and the default data directory. Do not overwrite an existing installation. The regular MCP connection does not have this restriction. See [Desktop (RU)](DESKTOP.md) and [policy modes (RU)](CONTROL.md).

The policy is off by default. Observation, guidance and guards are different modes. Guards constrain specific tool use, not the provider's final bill. To compare behavior, keep the same model, task and starting commit, repeat both modes and reject mismatched patches or failed checks. Report fresh input, output and cache reads separately; include child agents. The [pilot](pilot.py) is an optional, environment-specific example. Running its generated agent commands can use paid quota. It is not part of the quick start or CI.

## Code map

| Concern | Entry points |
| --- | --- |
| CLI, MCP and configuration | [dev.py](dev.py), [clients.py](clients.py), [navigator.py](navigator.py) |
| Snapshot and graph | [store.py](store.py), [symbols.py](symbols.py), [graph.py](graph.py) |
| Context selection and edits | [brief.py](brief.py), [context_rank.py](context_rank.py), [overlay.py](overlay.py) |
| Journal and checks | [tasks.py](tasks.py), [flow.py](flow.py), [evidence.py](evidence.py) |
| Local usage and UI | [usage.py](usage.py), [behavior.py](behavior.py), [Hermes plugin](extensions/dev-system/) |

Use [the CLI reference in Russian](GUIDE-RU.md) for additional operations and the [security policy](SECURITY.md) before indexing sensitive work.
