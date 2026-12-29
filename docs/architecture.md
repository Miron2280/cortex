# Inside Cortex

[Quick start](../README.md#quick-start) · [Русский](ru/architecture.md) · [Source map](../cortex/README.md) · [All guides](README.md)

**A code question reads a snapshot. A handoff reads a journal.** They can use the same project and Git revision, but they answer different questions.

```mermaid
flowchart TD
  Git["Local Git repository"] -->|index HEAD| Index["Text and symbol index"]
  Index --> DB[("Local SQLite")]
  Task["Versioned task updates"] --> DB
  DB --> Query["Context and impact queries"]
  DB --> Journal["Decisions, checks and handoffs"]
  Query --> CLI["dev.py"]
  Journal --> CLI
  CLI --> Terminal["CLI output"]
  CLI --> MCP["MCP over stdio"]
  CLI -->|atlas| File["Private HTML map"]
```

| If you want to… | Start here | Read next |
| --- | --- | --- |
| Find the relevant lines for a change | [Context selection](../cortex/index/brief.py) | [Ranking](../cortex/index/context_rank.py) |
| Trace callers and dependencies | [References](../cortex/index/graph.py) | [Parsers](../cortex/index/symbols.py) |
| Resume work in another client | [Task records](../cortex/workflow/tasks.py) | [Handoff](../cortex/workflow/handoff.py) |
| Connect Claude Code, Codex or Hermes | [Configuration](guide.md#connect) | [Client adapter](../cortex/integrations/clients.py) |

<a name="atlas"></a>

## Explore a real graph offline

Run the [quick start](../README.md#quick-start) first. From the root of your Git clone, use a **new output file outside the repository**. This command works in Bash and PowerShell:

```sh
uv run --locked python dev.py --project cortex-demo atlas ../cortex-map.html "$(git rev-parse HEAD)" --focus beacon_2280
```

Open `cortex-map.html` in the parent folder. Select a symbol to move along its links. The current offline viewer uses Russian labels. No server is needed. The map can include local paths, change excerpts and task history. **Keep the export private.** If the SHA changed, refresh the index and choose a new output name.

### Read the same path on GitHub

[beacon_2280](../examples/beacon.py#L12) → [follow_signal](../examples/beacon.py#L8) → [cortex_origin](../examples/beacon.py#L4)

This path comes from the example's actual outgoing calls. [The test](../tests/test_documentation.py) indexes the file and walks both hops. Static edges are navigation hints, not execution traces.