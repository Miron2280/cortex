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

### Register new repositories on first use

The separate [cortex-enroll](../extensions/cortex-enroll) hook is **off by default**. It watches no folders. On a direct Desktop or CLI message it checks the session directory and its parents for an eligible Git root. It never uses a path from the prompt. After the first commit it indexes HEAD and enables `follow` and `guide` (30,000 tokens, one worker; guidance only). It does not create commits, register existing projects again or change their policies. The `dev-system` plugin handles subsequent updates on use, not on a timer.

Use a trusted Cortex clone at `%USERPROFILE%/dev-system` with `uv sync --locked` and the default Windows Hermes profile. Use Git for Windows in `%LOCALAPPDATA%/Programs/Git` or `%ProgramFiles%/Git`. Start with a current local database: on a fresh install run `uv run --locked python dev.py --project cortex-demo index . HEAD` once from this clone. Do not copy someone else's database. Install the matching `dev-system` plugin first. The commands below are for **new** plugin directories, not an upgrade. If a folder already exists, preserve its settings and review differences instead of overwriting it.

```powershell
Set-Location "$env:USERPROFILE/dev-system"
$plugins = "$env:LOCALAPPDATA/hermes/plugins"
New-Item -ItemType Directory -Force $plugins | Out-Null
foreach ($name in 'dev-system', 'cortex-enroll') {
    if (Test-Path "$plugins/$name") { throw "Already installed: $name" }
}
Copy-Item -Recurse extensions/dev-system $plugins
Copy-Item -Recurse extensions/cortex-enroll $plugins
hermes plugins enable dev-system --no-allow-tool-override
```

Review [roots.example.json](../extensions/cortex-enroll/roots.example.json) before enabling. Save your selection as `roots.json` **in the installed plugin folder only**. All four keys are required. Paths use `/` and are relative to your home. Use narrow, trusted folders, not the home directory, downloads or repositories from strangers. `trees` allows descendants at any depth; `direct` only immediate child repositories; `exclude` wins. The listed containers themselves are not candidates. No settings file means no automatic enrollment. Set `panel` to `true` only if you also want local Desktop projections, which may contain working diffs. The sample leaves this off.

```powershell
$addon = "$plugins/cortex-enroll"
Copy-Item "$addon/roots.example.json" "$addon/roots.json"
notepad "$addon/roots.json"
# After reviewing and saving the file:
hermes plugins validate $addon
hermes plugins enable cortex-enroll --no-allow-tool-override
```

Open a new chat **in** the repository, not a home chat mentioning its name. For example, with the sample settings, open `~/work/beacon` with a committed file. After the first turn check `uv run --locked python dev.py workbench health '{}'` from the Cortex clone. Registration uses a random `repo-` ID, never the directory name. If the Desktop data folder is missing, the project registers without a panel. Use the actual project ID from the first hint or list with `--project NAME workbench health '{}'`; compare the SHA with `git rev-parse HEAD` in the project. Allow a large first index to finish. Use `overlay` to inspect uncommitted changes. A parent directory is not a security sandbox: only allow repositories you trust to open with Git. Primary checkouts only; links, worktrees, submodules, directories for private data and unsupported Git configuration (including custom filters) are skipped or refused.

Put `.cortex-noindex` at a repository root before first use to opt out. `hermes plugins disable cortex-enroll` stops new registrations; it does not erase existing data. To stop following a registered project use `uv run --locked python dev.py --project NAME follow disable SHA` with its indexed SHA. If Desktop was unavailable during registration, start Desktop and run `uv run --locked python dev.py --project NAME panel enable SHA` after verifying the project and HEAD. Use `panel refresh SHA` only for an already enabled panel.

### Find a workspace before starting another one

This opt-in catalog is separate from Git indexing. With `cortex-enroll` installed, run the commands below from the trusted Cortex clone in the default Windows profile. The local database and `roots.json` must already exist. Upgrade the core and the plugin together without replacing your settings.

```powershell
$library = "$env:LOCALAPPDATA/hermes/plugins/cortex-enroll/library.py"
$python = ".venv/Scripts/python.exe"
& $python -IB -X utf8 $library refresh --sessions
& $python -IB -X utf8 $library list
& $python -B -X utf8 dev.py workbench workspace_lookup '{"text":"lantern"}'
```

`refresh` inventories trusted folders only. A Git root, README or supported project marker identifies a candidate. The scanner skips worktrees, excluded or redirected directories and `.cortex-noindex`. It never runs project code, initializes a folder or registers it for automatic indexing. `--sessions` is an explicit one-time local join: count direct, non-hidden sessions in this profile whose working directory, Git root or structured file/working-directory arguments point inside an existing candidate. Messages and command strings are not searched. No transcript or session ID is copied. Plain `refresh` preserves those counts without reopening history. Re-run it when folders or settings change.

For names you use in conversation, optionally put `library.local.json` beside the installed `roots.json` and refresh. Keys are home-relative; metadata does not grant access. These files and the database are private. The following is an example, not a required folder:

```json
{"work/beacon":{"label":"Beacon","summary":"Route planner","aliases":["lantern","route planner"]}}
```

A direct message in the home chat can now suggest a local match. It never switches folders or grants authorization. `workbench workspace_lookup {text}` needs no `project`: it matches whole names and alias phrases, ignoring case and punctuation. Use generic keys such as `demo`, `app` or `project` alone, not as part of a sentence. It returns opaque references, not private labels or paths. Use `library.py show REF` locally to check the path and description. `resume` means verify the registered project and HEAD; `open` means verify an existing checkout before opening it; `files` means leave Git alone. For `ask`, resolve the ambiguity with the user. For `check` or `refresh`, check the original path and configuration. An absent match alone is not consent to create anything.

For a genuinely new product, follow the [approved blueprint workflow](ru/greenfield.md). Only after confirmation, run `& $python -IB -X utf8 $library new KEY FINGERPRINT` with `projects` in `trees` or `direct`. This refreshes the catalog, refuses collisions and uses the existing materializer in `~/projects/KEY`. It creates a local contract, initial Git commit, snapshot, follow and guide, not a remote repository. The optional panel follows your settings. A second call cannot overwrite the first folder.

## Code map

| Concern | Entry points |
| --- | --- |
| CLI, MCP and configuration | [dev.py](../dev.py), [clients.py](../cortex/integrations/clients.py), [navigator.py](../cortex/navigator.py) |
| Snapshot and graph | [store.py](../cortex/index/store.py), [symbols.py](../cortex/index/symbols.py), [graph.py](../cortex/index/graph.py) |
| Context selection and edits | [brief.py](../cortex/index/brief.py), [context_rank.py](../cortex/index/context_rank.py), [overlay.py](../cortex/index/overlay.py) |
| Journal and checks | [tasks.py](../cortex/workflow/tasks.py), [flow.py](../cortex/workflow/flow.py), [evidence.py](../cortex/quality/evidence.py) |
| Local usage and UI | [usage.py](../cortex/agents/usage.py), [behavior.py](../cortex/agents/behavior.py), [Hermes plugin](../extensions/dev-system) |

Use [the CLI reference in Russian](ru/guide.md) for additional operations and the [security policy](../.github/SECURITY.md) before indexing sensitive work.
