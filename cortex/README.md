# Source map

[Architecture](../docs/architecture.md) · [Карта на русском](../docs/ru/architecture.md) · [Run the tests](../.github/CONTRIBUTING.md)

Follow a request from [dev.py](../dev.py) through [navigator.py](navigator.py). Choose the behavior you want to change:

| Package | Responsibility | Start reading | Test |
| --- | --- | --- | --- |
| [index](index/) | Git snapshots, definitions and call edges | [store](index/store.py) · [graph](index/graph.py) | [Index](../tests/test_local.py) |
| [workflow](workflow/) | Tasks, decisions and next actions | [tasks](workflow/tasks.py) · [flow](workflow/flow.py) · [catalog](workflow/workspaces.py) | [Journal](../tests/test_tasks.py) · [catalog](../tests/test_workspace_library.py) |
| [agents](agents/) | Routing, behavior controls and metering | [behavior](agents/behavior.py) · [usage](agents/usage.py) | [Policy](../tests/test_behavior.py) |
| [business](business/) | Metric observations, differences, human decisions and CI | [registry](business/registry.py) · [guide](../docs/business.md) | [Lifecycle](../tests/test_business.py) |
| [quality](quality/) | Checks, execution and evidence | [evidence](quality/evidence.py) | [Evidence](../tests/test_evidence.py) |
| [release](release/) | Assembly, delivery and release gates | [delivery](release/delivery.py) | [Delivery](../tests/test_delivery.py) |
| [integrations](integrations/) | MCP clients and optional bridges | [clients](integrations/clients.py) | [Clients](../tests/test_clients.py) |
| [visualization](visualization/) | Local graph export and panel data | [atlas](visualization/atlas.py) | [Map](../tests/test_atlas.py) |

## Outside the package

- [tests/](../tests/) — temporary repositories and isolated databases.
- [scripts/](../scripts/) — smoke tests, benchmarks, Desktop build and public export. Run from the repository root with `python -m scripts.<name>`.
- [extensions/](../extensions/dev-system/) — optional Hermes integration. [server/](../server/) — SSH launcher.
- [examples/](../examples/) — trace the [two-hop beacon](../examples/beacon.py). [docs/](../docs/README.md) — guides and translations.