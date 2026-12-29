# Static domain evidence

`cortex.universal.domain.analyze(path, text)` inspects one **already filtered** file in memory. It never opens `path`, executes the application or queries a database. Pass the project-relative path so that directory conventions such as `.github/workflows/` work. Keep this result alongside the language syntax analysis, not instead of it.

```python
from cortex.universal.domain import analyze

layer = analyze('example.sql', 'CREATE VIEW summary AS\nSELECT * FROM raw.events;')
assert layer and not layer.issues
assert [(f.source, f.relation, f.target, f.line) for f in layer.facts] == [
    ('@file', 'DEFINES', 'view:summary', 1),
    ('view:summary', 'READS', 'table:raw.events', 2),
]
```

`None` means no usable signal. A result with facts has level 4. Each fact carries its analyzer and a one-based source line; `@file` stands for the caller's file node. `definitions` and `calls` stay empty so the syntax layer remains responsible for symbol definitions and calls. Identical edges on the same line are emitted once. Check `issues` even when facts exist: extraction may be partial.

`DECLARED` records an explicit declaration such as a view, route or manifest dependency. `INFERRED` records a static interpretation, such as a table read in a string or a call to a client. Neither establishes that anything ran. Matching names do not prove that two services, databases, deployments or environments are the same.

## SQL and pipelines

- SQLGlot parses `.sql`, `.ddl`, `.dml`, `.chsql` and `.clickhouse` scripts. ClickHouse is selected by path (including `.ch.sql`), syntax hints or a fallback parse. Supported examples include `FINAL`, `PREWHERE`, `ENGINE`, materialized views with `TO`, and simple `ALTER TABLE [db.]name UPDATE ... WHERE ...`. PostgreSQL-style `%s` and `%(name)s` placeholders are recognized.
- `CREATE TABLE` and `CREATE VIEW` declare targets. A defining query supplies `READS` edges for that object. A materialized view with `TO` also has a `WRITES` edge to its destination. For `INSERT ... SELECT` and `SELECT ... INTO`, `DERIVED_FROM` goes from the destination to the input of that statement. `UPDATE`, `DELETE`, `MERGE` and `TRUNCATE` identify writes without making the target a read. No column lineage or read/write pairing across statements is attempted.
- Unqualified visible common table expressions are excluded. Table functions and dynamic names are not treated as physical tables. Exact view names declared earlier in one script can be reused; otherwise `table:` is a relation name, not a catalog lookup. DDL, context changes and opaque commands can invalidate this local mapping.
- Tree-sitter identifies literal SQL arguments, SQL-specific assignments and tagged templates in Python, JS/TS/TSX, Go, Java, C#, PHP, Ruby and Rust. A `text(...)` wrapper is accepted in a SQL context. Comments, arbitrary prose, concatenation and interpolation are not a SQL source. The nearest named function or recognized task owns the evidence where available. Embedded facts are inferred, including DDL.
- dbt recognizes static `ref` and `source` in relation positions, model files under `models/`, project and schema YAML. It does not render Jinja or assume that a logical model is a physical table. Airflow uses Python imports, `DAG`/`@dag`, operators, sensors and `@task`. Simple `>>`/`<<` links require identifiable tasks in the same block and DAG. No DAG is imported.

## Documents, APIs and infrastructure

| Input | Evidence |
| --- | --- |
| JSON, YAML, XML | Generic key paths (`config:`), XML element paths, IDs and explicit references. Array elements share a key path. Recognized manifests use their own projection instead of repeating generic keys. |
| OpenAPI / Swagger | `EXPOSES http:METHOD /path`, schema declarations and local schema `$ref` edges. External resources are never followed. |
| GraphQL SDL | Type, extension, field and return type relationships; operation documents are not schema declarations. |
| Kubernetes | Resource names with explicit namespaces, container images, environment names, named Secret/ConfigMap references, Service ports and Ingress backends. No selector-to-pod guesses. |
| GitHub Actions | Workflow-scoped jobs, `needs`, `uses`, environment names and simple named expressions. No shell analysis or action execution. |
| Dockerfile / Compose | Base and external copy images, build argument names, environment names, exposed ports; Compose services, images and explicit dependencies. |
| Terraform `.tf` | Named HCL blocks, locals, attribute traversals and `depends_on`. No evaluation, provider access, module downloads or state reads. |
| Application code | Literal server registrations and `CALLS_HTTP` for common idioms such as Python route decorators, Express, `requests`, `httpx`, `fetch` and Axios. Paths are local to the registration; router mounts and deployment prefixes are not guessed. Absolute URLs keep their origin to avoid collapsing different hosts. Userinfo is rejected; queries and fragments are removed. |
| Configuration | `env:` and `config:` references from common accessors, `${NAME}` placeholders, `.env`-style declarations, `.properties` and `.ini` keys. No environment lookup. |

## Trust and limits

Only the installed parsers and fixed grammar names are used. YAML is composed without constructors, aliases, merge keys or explicit tags. JSON and YAML duplicate keys are rejected. XML forbids DTDs, entities and external references. The layer records identifiers, not raw SQL, configuration payloads, response bodies or parser excerpts. Names and URL paths can themselves be sensitive: always apply the caller's exclusion and redaction rules first.

The input ceiling is 262,144 characters and output is capped at 1,024 facts per file. SQL is limited to 131,072 characters, 10,000 tokens, 128 semicolons and a parser node budget. Embedded analysis allows up to 64 SQL candidates and 65,536 characters in aggregate, with a 32,768-byte literal limit. Document parsers limit depth and nodes. Tree-sitter has a progress budget, a 50,000-node ceiling and bounded traversal. Unsupported syntax can be omitted or produce a short issue code rather than speculative edges. Treat missing evidence as unknown.

Run the synthetic suite with `python -m unittest -q tests.test_universal_domain`.
