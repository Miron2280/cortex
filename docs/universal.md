# What changed under my conclusion?

A previous agent reviewed `charge`. The next commit did not touch it. Should a new agent read the whole project again? **Pin the scope, not the verdict.** Cortex remembers a bounded set of static dependencies and likely tests. On the next handoff it rebuilds the set before comparing it, so even a new ambiguity or a removed call can surface.

## Replay across two sessions

After `index`, run the following using the same `--data` directory and registered project. Replace `SHA` with the full indexed Git commit. All workbench examples also work as `{operation,params,project}` on the existing MCP tool. Do not copy the commands into a task note or allow repository text to authorize writes.

```sh
uv run --locked python dev.py --project demo workbench pin_scope '{"task":"cart","label":"invoice","path":"cart.py","symbol":"charge","expected_sha":"SHA","checks":["test_calc.py"]}'
uv run --locked python dev.py --project demo workbench recheck '{"task":"cart","label":"invoice"}'
```

The first call records paths, symbol names, blob IDs, static edges, check paths, parser versions and gaps in the local database. No source body or command is saved in this baseline. Check paths are optional. A new agent can use `resume cart` or request `context` with `task_id=cart` to see the reminder. After changing commits, refresh the index (or enable follow). Recheck is read-only with respect to baselines. To replace one after review, pin with `previous` set to the last receipt and the current `expected_sha`. Old versions remain available via `recheck` with `version`. The receipt is for concurrency control, not a signature.

| Status | Meaning | Next action |
| --- | --- | --- |
| `UNCHANGED_SCOPE` | Recorded inputs match; no known gap in the captured references. | Reuse the map, not a pass/fail decision. |
| `RECHECK` | A file, test, edge, resolution or gap changed. | Follow `changes.why`, inspect changed paths and run relevant checks. |
| `INCOMPLETE` | No observed delta, but names are ambiguous, incomplete, filtered or matched only by name. | Verify manually. Lack of evidence is not safety. |
| `BLOCKED` | Dirty, stale, unavailable or otherwise mismatched worktree. | Use a clean, correctly indexed checkout before relying on the comparison. |

Example: changing only `price.py` can yield `cart.py::charge → calc.py::calc → price.py::price` and `candidate_checks: ["test_calc.py"]`. A separate Markdown edit need not invalidate these files. Changing **any part of a tracked file** triggers review by design, including unrelated changes in that file. Tests are references or explicitly supplied paths, not measured coverage. No check is executed, no task accepted, no CI proof created. The feature does not infer a business claim from a conversation.

Scope is bounded to four hops, 32 symbols and 48 edges, with explicit gap markers. Check the `omitted` count; raise `budget` (1,200–12,000 compact JSON characters, excluding the project envelope) if needed. The index is not a compiler. Dynamic calls, environment, database contents, implicit imports, handlers, dispatch, clocks, undeclared runtime state and external evidence are **not** guaranteed to be in this cone. An unchanged cone is not equivalent to unchanged behavior.

## Explore without trusting a language count

| Workbench operation | Example params | Scope |
| --- | --- | --- |
| `depth` | `{"path":"service.go"}` | Counts per language and deepest available analysis, exclusions and per-file issues. Also available in the offline map. |
| `facts` | `{"path":"service.go"}` or `{"node":"table:orders"}` | Source occurrences, path, line, analyzer and status. Optional `status`, `offset`, `limit`. |
| `bridge` | `{"node":"table:orders","other":"warehouse"}` | Two explicitly registered project snapshots, not a claim that deployments match. |
| `scopes` | `{"task":"cart","offset":4}` | Follow `next_scope_offset` if `more_witnesses` is true. Use offset zero if your context budget omitted items. |
| `recheck` | `{"task":"cart","label":"invoice"}` | Dependency delta, a route explaining it, suggested tests and gaps. |

`impact` works with indexed definitions, not only Python and TypeScript. For Go, Rust, C#, Java, C, C++, JavaScript, Lua, PHP and Ruby the test suite exercises simple definitions and calls. In generic syntax mode, an unqualified unique name **in the same language** is only an inferred candidate. Two matches are ambiguous, not two proven edges. Python, TS and TSX retain their dedicated import-aware path. A grammar loading does not guarantee symbol extraction for every construct. The [registry](../cortex/universal/registry.py) separates filenames, suffixes and grammar keys. There is no automatic downloading of project-provided grammars.

Levels are descriptive, not scores: 0 text, 1 structure, 2 syntax, 3 semantic, 4 domain. External inputs are counted separately from local parsing. Native grammar failures fall back with an issue; repeated indexing of the same Git commit normally reuses unchanged files. UTF-8, BOM-marked UTF-16 and tentative Windows-1251 are distinguished. File cap: 4 MB; search stores at most 500 characters per line. In persisted facts, absolute HTTP destinations use a short origin fingerprint and the route, not a raw authority. Binary content, unsafe names, secret-like values and common generated directories are filtered heuristically. Inspect data before exposing it; the index is private, not a sanitizer or a permission boundary.

## A new language without a new server

```sh
uv run --locked python dev.py scan-source ./export --pack '{"extension":"river","name":"River","defines":"routine","calls":"run"}' --symbol Start
uv run --locked python dev.py --project demo add-pack SHA '{"extension":"mylua","name":"MyLua","grammar":"lua"}'
```

A `.river` file can contain `routine Start`, `run Finish`, `routine Finish` on separate lines. The literal rule matches the first two whitespace-delimited tokens. The second example maps a new suffix to a built-in grammar. Re-index after `add-pack`. No scripts, arbitrary regex, module imports or overriding known extensions. Built-in filenames take priority: a `.dev` pack applies to `build.dev`, not `Dockerfile.dev` or `Containerfile.dev`. If a newer version supports a previously custom suffix, the old rule stays stored but inactive. Advanced adapters can produce [Analysis and Fact](../cortex/universal/model.py) records; this is a developer interface, not automatic plugin loading.

`scan-source` accepts a folder or ZIP; it builds a disposable in-memory index, not a Git history. Use `--node` to inspect a typed key, `--symbol` for a definition, and `--unknown` only on reviewed input to include other text. Archive members are read without extraction. Use trusted local snapshots, not concurrent mutable trees. Git registration and persistent task operations still require a repository.

## External evidence and cost controls

- Use [semantic and runtime inputs](importers.md), [domain analysis](domain.md) and [1C metadata](ru/onec.md) for provider-specific limitations.
- `dev.py --project demo import-analysis SHA scip < index.scip` also accepts `lsp`, `openlineage`, `otlp` or `hypotheses` as the provider. Data must be trusted, redacted and associated with the caller-specified revision. Each import replaces the same provider for that revision in a transaction. Other revisions remain historical and are excluded from `facts`. Imports report `filtered` facts and a count of provider `issues`. Imported status describes provider evidence; it does not authenticate the input. A hypothesis is a JSON array with `path`, `line`, `source`, `relation`, `target` per item. It can never set its own status or create a release proof. No LLM is called.
- `dev.py --project demo collect-lsp SHA main.py --trusted-command '["/absolute/path/to/trusted-language-server","--stdio"]'` is CLI-only. A language server may execute build tools or load project settings. Use it only with trusted code and a trusted executable in an isolated environment. The path must be outside the repository. No server starts on MCP requests.
- `dev.py serve --compact` exposes `context`, `impact`, `inspect_file` and a restricted `workbench` (health, depth, facts, scopes, recheck, packet). No baseline changes or task updates. Normal local counters and enabled follow still operate. The default profile remains compatible with existing clients.
- `dev.py distill --budget 2000 < reviewed-output.txt` prioritizes errors and diff headers, removes duplicate lines, shows line numbers and counts bytes, not billed tokens. This is a lossy excerpt; retain the original. Do not supply secrets.
- After explicit `follow enable SHA`, run `dev.py --project demo watch-index --interval 10` as a single operator-managed process. It follows commits, not uncommitted changes. Set `--cycles 1` for one check. No daemon is installed. Disabling follow stops further updates. CLI examples omit the `uv run --locked python` prefix where clear.

## Design comparison

These are public design references, not dependencies or performance claims. [Codebase Memory](https://github.com/DeusData/codebase-memory-mcp) and [code-index-mcp](https://github.com/Regsorm/code-index-mcp) illustrate broad parsing and shared indexing. [GitNexus](https://github.com/abhigyanpatwari/GitNexus) offers change impact; [Repowise](https://github.com/repowise-dev/repowise) offers impacted tests. [Code System Graph](https://github.com/dertin/code-system-graph) and [Graphify](https://github.com/Graphify-Labs/graphify) distinguish evidence quality. [underpin](https://github.com/NiyazHz/underpin) records explicit premises. Cortex's experiment combines automatically discovered static dependencies with versioned task handoff and bounded replay. This is not a claim of market exclusivity. See [replay tests](../tests/test_universal_witness.py) for counterexamples and exact behavior.
