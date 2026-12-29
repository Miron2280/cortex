# Importing semantic and runtime evidence

Use `cortex.universal.importers.load(kind, data)` for **offline bytes**. It returns a mapping of canonical project-relative paths to `Analysis` objects. Runtime observations use the virtual path `@events`. This API never runs a tool, follows an artifact URI, opens a named source, updates storage or contacts a collector.

```python
from cortex.universal.importers import load

payload = b'{"eventType":"COMPLETE","job":{"name":"refresh"},"outputs":[{"name":"orders"}]}'
observations = load('openlineage', payload)['@events']
assert any(f.relation == 'WRITES' and f.target == 'dataset:orders' for f in observations.facts)
```

This is a projection, not full protocol validation. Check `issues` for skipped or unsupported records. Invalid envelopes, invalid document paths and exceeded input limits raise `ValueError` rather than returning a partial import. Use forward slashes, no absolute paths, `..`, drive prefixes, reserved devices or virtual paths. The caller must match paths and evidence to the intended project revision. The byte limit is 16 MiB per artifact. A conservative pre-decode guard also rejects unusually dense inputs (over 600,000 container markers, including marks inside strings). Split large exports **at document or event boundaries**; keep related trace spans in the same import.

## Semantic evidence (level 3)

- `scip`: binary `Index` or its protobuf JSON representation. The reader projects document and external symbol information, relationships, occurrence roles and typed or legacy ranges from the SCIP schema.[1] Typed ranges take precedence. Scope local symbols to their document; resolve global display names across all documents before emitting edges. Metadata without a definition occurrence is a declaration, not a fabricated definition at line one.
- `lsp`: a Cortex JSON envelope containing recorded document-symbol and reference results. LSP defines the individual requests, not this envelope.[2] Place the reference locations on the symbol that was queried. Include **all** selected documents, even if they have no definitions. A single document object is also accepted.

```json
{
  "documents": [
    {"path": "lib.py", "languageId": "python", "symbols": [
      {"name": "double", "kind": 12,
       "range": {"start": {"line": 0, "character": 0}, "end": {"line": 1, "character": 16}},
       "selectionRange": {"start": {"line": 0, "character": 4}, "end": {"line": 0, "character": 10}},
       "references": [{"path": "app.py", "range": {"start": {"line": 3, "character": 7}, "end": {"line": 3, "character": 13}}}]}
    ]},
    {"path": "app.py", "symbols": []}
  ]
}
```

`symbols` accepts hierarchical `children` or flat entries with `location`. A location may use `uri` instead of `path` if the envelope provides a local `rootUri`. Only URIs matching the selected documents are mapped. Locations outside the selection are ignored with an issue. Do not feed a raw JSON-RPC transcript to `load`.

Both formats convert zero-based positions to positive, one-based source lines and inclusive definition spans. `symbol:name@…` preserves a scoped identity alongside the unqualified name in `definitions`. The suffix distinguishes SCIP identities or LSP definition positions; it is **not** an equivalence assertion between tools or revisions. `REFERENCES` means a reported reference, not necessarily a call. Semantic imports allow up to 4,096 documents and 100,000 primary records. Keep SCIP symbols and their references together so display metadata is available.

### Live LSP is separate and opt-in

`cortex.universal.lsp.collect(command, root, paths, *, timeout=20)` is for a trusted **local CLI** only. Supply a nonempty argument list beginning with an absolute executable outside the project. Trust every argument, including any interpreter script and flags. Never derive them from a repository, MCP request or imported bytes. Windows batch wrappers are not accepted. No server is discovered or installed.

The client copies only selected, regular UTF-8 source files into a temporary workspace. It rejects symlinks, junctions, unsupported extensions and binary inputs. The server starts outside the copied source tree with a minimal environment, temporary home, no shell and no inherited stderr. It receives `initialize`, `initialized`, all `didOpen` notifications, then document-symbol and reference requests, `shutdown` and `exit` over framed stdio.[2] Other server requests cannot read arbitrary files or apply edits through this client. The watchdog terminates the process group or Windows job on timeout (`TimeoutError`); server or protocol errors fail the collection.

Limits: 128 selected files, 1 MiB each, 16 MiB total, 256 reference queries, 4 MiB per response, 32 MiB of received payloads, and at most 300 seconds per session. References may be incomplete with missing project configuration, omitted dependencies or servers without reference support. This **is not an OS sandbox**: the server itself has the caller's permissions. Use a trusted offline server and an externally restricted environment where necessary.

## Runtime evidence (level 5)

Pass one JSON object, an array or newline-delimited objects. JSONL facts carry the input record's line; otherwise they use line one. Repeated equivalent facts on the same line collapse. These are graph observations, not a time series.

- `openlineage`: run, job and dataset events.[3] `READS` and `WRITES` link jobs to datasets. Only `COMPLETE` promotes those edges to `OBSERVED`; intended outputs on failed or starting runs remain `DECLARED`. The importer also reads `columnLineage.fields` for `DERIVED_FROM`. Namespace fingerprints distinguish like-named jobs and datasets. Non-identifier names such as object keys are opaque. Recognized SQL and Kafka namespaces produce `INFERRED` links to `table:` and `topic:` names, not proof of shared physical storage.
- `otlp`: OTLP JSON trace exports using `resourceSpans`, `scopeSpans`, resource `service.name` and span attributes.[4][5] Cross-service `CALLS` links join parent and child by trace and span identifiers within the import, even out of order. An observed parent relationship need not be a synchronous source-code call. Ambiguous owners are not joined. Missing IDs do not prevent attribute-based evidence.
- Structured database operations and collection names, HTTP methods and route templates, and messaging destinations connect services to the same typed names as static evidence.[6][7][8] For example, an OTLP `READS table:public.orders` can meet a SQL `WRITES table:public.orders`. Service and logical resource names can collide across environments. Do not mix unrelated projects or environments.

The importer does not export source bodies, documentation, trace IDs, span names, raw SQL, URLs with query strings, arbitrary attribute values or protocol logs. **Sanitize artifacts before import**: identifier fields, file paths and declared route templates are visible graph data. Hash suffixes are disambiguators, not anonymization.

## Sources

[1] https://raw.githubusercontent.com/sourcegraph/scip/main/scip.proto — SCIP schema

[2] https://microsoft.github.io/language-server-protocol/specifications/lsp/3.17/specification — Language Server Protocol 3.17

[3] https://openlineage.io/docs/spec/object-model — OpenLineage object model

[4] https://opentelemetry.io/docs/specs/otlp — OTLP JSON

[5] https://raw.githubusercontent.com/open-telemetry/opentelemetry-proto/main/opentelemetry/proto/trace/v1/trace.proto — OTLP trace schema

[6] https://opentelemetry.io/docs/specs/semconv/db/database-spans — OTel db spans

[7] https://opentelemetry.io/docs/specs/semconv/http/http-spans — OTel http spans

[8] https://opentelemetry.io/docs/specs/semconv/messaging/messaging-spans — OTel messaging spans
