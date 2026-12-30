# Cortex operator guide

[English](../README.md) · [Русский](i18n/README.ru.md) · [Security](../.github/SECURITY.md) · [Release checks](../.github/CONTRIBUTING.md)

Cortex is a CLI and a Model Context Protocol (MCP) server, not a chat client. A local Git snapshot feeds the SQLite text index and a syntax graph. Task records are separate from chat history. None of the following navigation commands requires a model. Installing dependencies may require network access.

[Architecture](architecture.md) · [Code map](../cortex/README.md) · [All guides](README.md)

## CLI

Start with a **fresh Git clone** as in the [quick start](../README.md). Run inside the Cortex checkout. The `cortex-demo` name below is for this clone only. Use another unique name for every other working tree. A ZIP has no commit history and is not an indexable Git repository by itself.

```sh
uv sync --locked
uv run --locked python dev.py --project cortex-demo index . HEAD
uv run --locked python dev.py --project cortex-demo doctor
uv run --locked python dev.py --project cortex-demo impact next_action --path cortex/workflow/flow.py
uv run --locked python dev.py --project cortex-demo context next_action --budget 4000
```

`index` reads committed blobs, not unsaved edits. Repeat it after committing to refresh that project's snapshot. `doctor` checks an actual local stdio round trip, tool names and project health. Inspect `state.workspace.state`, not just the exit code. This is not a provider login check. A new clone should report `matches`.

| Need | How to interpret the result |
| --- | --- |
| Find the relevant lines | `context` returns a selection. The budget limits **characters of compact JSON**, not billed tokens. Check `limited`, `gaps` and `blocked` before relying on it. |
| Estimate change impact | `impact` gives one hop. For a wider view use the MCP `workbench` operation `map`. Use a path to disambiguate duplicate definitions. Dynamic calls and generated code may not be represented. |
| Read a range | CLI `inspect` corresponds to MCP `inspect_file`. Start at line 1 or higher; request at most 30 lines per call. |
| Work with edits | A mismatching worktree can block context. Recheck the root and SHA. Use `--mode overlay` for local edits or `--mode snapshot` for committed history. Never reset someone else's tree to make a check green. |
| Analyse TypeScript | Run `npm ci --ignore-scripts` for the optional compiler-based pass. Other languages have varying levels of [static analysis and task-scoped replay](universal.md). |

### Trace the beacon

In the [example](../examples/beacon.py), `beacon_2280` delegates twice. Ask `impact` for outgoing edges at each step, then inspect the final definition. This is ordinary Python data, not a network request, a tracking pixel or a prompt for an agent. The author of this project is [Miron2280](https://github.com/Miron2280).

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

The CLI and MCP share `local.db`. Default folder: `%LOCALAPPDATA%/DevSystem` when `LOCALAPPDATA` is set, otherwise `~/.local/share/DevSystem`. A client can access every project in its database. One database is **not** a multi-user permission system. [Private SSH setup (RU)](ru/server.md).

## Hand off a task

Run `uv run --locked python -m scripts.smoke_tasks` to see two independent MCP clients share a disposable Git project and SQLite database. It checks stale updates, rejected duplicates and reopening rather than relying on chat memory. No real project is needed.

In an actual project, look up `task_status` with an explicit project and task ID. Use `task_update` only for requested edits with the observed `version`, `expected_sha` and individual changes. A second client can call `workbench` with `operation: handover` and `params: {"task":"CHANGE-1"}` for an existing task. Reconcile stale state before retrying. Do not equate evidence submitted by a client with independent verification or approval by the owner. [Task contract (RU)](ru/tasks.md).

## Optional integrations

The index and graph work without Hermes or a separate graph generator. The Hermes Desktop panel and automatic hooks are additional components. Copying a folder does not enable them. The Windows plugin expects the trusted core at `%USERPROFILE%/dev-system` when installed outside the source tree, with a matching `.venv` and the default data directory. Do not overwrite an existing installation. The regular MCP connection does not have this restriction. See [Desktop (RU)](ru/desktop.md) and [policy modes (RU)](ru/control.md).

The policy is off by default. Observation, guidance and guards are different modes. Guards constrain specific tool use, not the provider's final bill. To compare behavior, keep the same model, task and starting commit, repeat both modes and reject mismatched patches or failed checks. Report fresh input, output and cache reads separately; include child agents. The [pilot](../scripts/pilot.py) is an optional, environment-specific example. Running its generated agent commands can use paid quota. It is not part of the quick start or CI.

### Find a workspace before starting another one

The optional catalog accepts explicit local entries. Cortex does not discover folders, read client history, or register projects from prompts. Without a catalog the normal Git and project creation commands work unchanged. A catalog entry is not a Git index or a grant of access.

A trusted **local Python caller** can publish a complete snapshot. The caller owns `workspace-policy.json` next to `local.db`: a regular, nonempty file of at most 16 KiB, not a link. Cortex compares its exact bytes by digest; it does not interpret the contents. Use a distinct data directory for each policy. This example uses a disposable data directory and a sample folder:

```python
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from cortex.index.store import connect
from cortex.workflow import workspaces as ws

with TemporaryDirectory() as tmp:
    data = Path(tmp).resolve()
    root = data / "sample"
    root.mkdir()  # A disposable stand-in for a selected folder.
    (data / "workspace-policy.json").write_text('{"revision": 1}', encoding="utf-8")
    with closing(connect(data)) as db:
        policy = ws.policy_digest(db)
        entry = ws.Entry(root, ws.identity(root), "Example", aliases=("lantern",))
        ws.replace_catalog(db, [entry], policy=policy)
        print(ws.lookup(db, "lantern"))
```

Use a connection with no active transaction. The writer explicitly commits or rolls back its own transaction, including in SQLite autocommit mode. Supply aliases as a tuple of strings (a single alias needs a trailing comma). Pass **all** permitted folders each time: missing entries are removed, an empty iterable clears the catalog, and failed updates roll back. The producer must enforce its own scope, capture the policy digest before selection and change the policy when that scope changes. A missing or changed policy invalidates an existing catalog and blocks duplicate-sensitive creation until the producer refreshes it. Older installations must have their external adapter publish against the data-local policy. Never publish the data directory, policy or private labels. There is no catalog write operation over MCP.

Use `workbench workspace_lookup {"text":"lantern"}` without a project. It matches whole names and alias phrases, ignoring punctuation and case. Common terms such as `demo` match only alone. Results contain opaque references and, for a registered match, the project ID. `ask` requires a choice; `check` or `refresh` requires verification. A miss does not prove that no folder exists. Check the target and approved blueprint before `materialize`. The caller chooses the parent directory and whether to enable follow.

## Code map

| Concern | Entry points |
| --- | --- |
| CLI, MCP and configuration | [dev.py](../dev.py), [clients.py](../cortex/integrations/clients.py), [navigator.py](../cortex/navigator.py) |
| Snapshot and graph | [store.py](../cortex/index/store.py), [symbols.py](../cortex/index/symbols.py), [graph.py](../cortex/index/graph.py) |
| Context selection and edits | [brief.py](../cortex/index/brief.py), [context_rank.py](../cortex/index/context_rank.py), [overlay.py](../cortex/index/overlay.py) |
| Journal and checks | [tasks.py](../cortex/workflow/tasks.py), [flow.py](../cortex/workflow/flow.py), [evidence.py](../cortex/quality/evidence.py) |
| Local usage and UI | [usage.py](../cortex/agents/usage.py), [behavior.py](../cortex/agents/behavior.py), [Hermes plugin](../extensions/dev-system) |

Use [the CLI reference in Russian](ru/guide.md) for additional operations and the [security policy](../.github/SECURITY.md) before indexing sensitive work.
