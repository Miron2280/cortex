# Business rules that evolve with the code

Cortex records **observations**, not policy. Index a registered Git project (one refresh is needed after upgrading to index v9). The first scan seeds candidates. Later index operations append additions and removals at the observed revisions, including changed formulas. They do not reconstruct commits that were never indexed. Closing a task is neither required nor sufficient for approval.

## Automatic drafts and review queue (index v9)

Reindex once, then use `follow` on repositories you trust. Indexing and the local task context work without a hosted model, credentials or a background service. An index transaction builds **drafts**, not approvals. Open `workbench business_cards {"only_open":true}` to list unresolved items. Pass `concept` and `scope` from a row for its purpose hypothesis, source locations, revision, inputs, formula fragments, optional callers, possible dependencies and external leads. `business` remains the explicit decision ledger, which can still be empty. A blocked worktree context can return `snapshot_only` hints, never evidence for uncommitted changes. A private overlay never updates the durable queue.

Spelling aliases and a finite bilingual vocabulary generate hypotheses, not a match by meaning alone. Domain and marketplace hints come from paths. Fact, norm, plan, monetary and percentage variants remain distinct. Unknown units stay unknown. Tests, dimensions and unrecognized arithmetic are not automatically promoted to cards. Unrecognized or dynamic rules may need a binding. A conditional fragment does not include its branch condition; check its enclosing source before relying on it. A common formula shape is not proof of equal populations, costs, order of rounding or time periods.

- `business_debt_history {"concept":"margin","scope":"general"}` returns revisions, changes and missing sources. `business_probe` takes a card key, revision, two source indexes and a bounded `rows` sample using the displayed **normalized** input names. It compares arithmetic only, fails on incompatible inputs and never approves or saves the sample.
- `dev.py --data DATA --project NAME business-review SHA CONCEPT SCOPE REVISION OWNER REASON` acknowledges one finding locally, not a rule. The next changed observation opens a new revision. Approval still requires the separate proposal and operator workflow. Neither acknowledgment nor feed import is exposed as an MCP write.
- External discovery is opt-in. A trusted host reads metadata only; `cortex.business.evidence_sources.columns` accepts triples and `report_schema` accepts bounded textual data composition exports. Never import raw database rows, connection settings or report text. Use `business-feed SHA` with a JSON object on stdin: `provider` (`1c` or `clickhouse`), `previous` (empty initially, then the catalog digest of `[revision, serialized_body, state, checked]`), `revision` (short reference), `state` (`partial`, `complete` or `unavailable`) and `items` (up to 128 projected leads, empty if unavailable). The host is responsible for scope, refresh and operator permissions. Fields are not formulas. Each batch replaces one project's current leads for one provider. Check `business_external` for coverage, timestamps and pagination. After one day a batch is visibly stale. No host command, model, SQL, endpoint or credential is supplied by the repository or by the MCP caller.


## Как пополняется история

1. `index` фиксирует, где встречалась формула. Выводы `business_suggestions` по одинаковому имени — повод проверить смысл, а не обвинение в ошибке. Поиск по разным именам требует привязки источников.
2. `business_propose` связывает определения в черновик. У одного понятия могут быть разные назначения: например, `plan` и `actual`. Владелец определяет допустимую базу, период, единицы, округление и уровень агрегации. При необходимости привяжите `task`.
3. `business_diff` отвечает на вопрос «изменится ли решение на одних и тех же входных данных?». В обычном режиме результат не сохраняется. `business-sample` по явной команде сохраняет только сводку. Разница — не доказательство убытка.
4. Решение с объяснением принимает человек в локальном терминале. Смена формулы или файла не переписывает прошлое. Прежнее решение и устаревшие сводки не считаются новой проверкой.

Две истории: `business_history {concept}` — наблюдения по имени из исходников, `business_history {concept,scope}` — версии черновика, сравнения и решения. Для разных имён смотрите также историю конкретных источников. Время в SQLite — UTC, момент наблюдения, а не дата начала действия бизнес-правила. Ничего не пишется в исходники, учётную систему или цены.

## Reproduce a disagreement

Use a disposable clean Git project with `plan.py` containing `def yield_rate(q, cap): return q / cap * 100` and `report.py` containing `def yield_rate(q, cap, downtime): return q / (cap - downtime) * 100`. Commit both. From Cortex, keep the same private data directory **outside** the source checkout. Replace `SHA` below with the full commit ID of the example project. The following shell shorthand assumes `uv sync --locked`.

```sh
cx() { uv run --locked python dev.py --data /path/to/state --project demo "$@"; }
cx index /path/to/example SHA
cx workbench business_suggestions '{}'
cx workbench business_candidates '{"concept":"yield_rate"}'
cx workbench business_propose '{"concept":"yield_rate","scope":"shift","version":0,"expected_sha":"SHA","task":"capacity","definition":{"title":"Output rate","purpose":"Review capacity","unit":"percent","grain":"station per shift"},"sources":[{"path":"plan.py","name":"yield_rate"},{"path":"report.py","name":"yield_rate"}]}'
cx workbench business_diff '{"concept":"yield_rate","scope":"shift","rows":[{"q":72,"cap":100,"downtime":20}],"threshold":"80"}'
cx workbench business '{"concept":"yield_rate","scope":"shift"}'
```

The sample gives **72% and 90%**, crossing the 80% target. The two formulas can be legitimate for different purposes. Ask which one governs this decision; do not silently make them equal. `left` and `right` are zero-based source indices (defaults 0 and 1). Delta is right minus left. `different` counts absolute differences above `tolerance` (default zero); `flips` counts changes to `value >= threshold` independently of tolerance. `sign_changes` includes transitions through zero. `missing` includes missing or null operands and division by zero. No missing value is silently set to zero. Use decimal strings for exact input; the interpreter uses decimal arithmetic and half-up rounding, not a particular runtime’s float or rounding semantics. It never executes project code.

`business {}` lists scopes, `business {"only_open":true}` shows outstanding decisions. `business_candidates`, `business_suggestions`, `business` and `business_history` accept `offset`; follow `next_offset` until null. Filter candidates by `path` or original `concept`. Keep a short title, purpose, unit and grain; optional fields are `period`, `owner`, `basis` and `rounding`. Definitions describe intended comparability; Cortex does not convert currencies, reconcile accounting periods or validate those assertions. Use separate scopes for non-comparable inputs. `context` surfaces a bounded selection by task, names and nearby files. `review` shows snapshot hints, not a live verdict on the diff. For edits use `context` in `overlay` mode; for acceptance index a clean commit. An exported Atlas map shows bound source locations, concept, scope, status and comparison counts, not sample rows or decisions. Check the output before sharing.

## Изменение решений и объём под риском

При заданном `threshold` смотрите `movement.counts`: `entered` — достигли порога только справа, `exited` — только слева, `above` и `below` — решение одинаковое, `unknown` — нет сравнимых значений. Равенство входит в верхнюю группу. `net` — разница числа прошедших, `flips` — сумма встречных переходов. Нулевой баланс не означает, что решения не менялись.

Для взвешивания задайте `exposure_unit` и по одной записи на объект или группу за один период. Пример для рассмотренного выше правила:

```sh
cx workbench business_diff '{"concept":"yield_rate","scope":"shift","threshold":"80","exposure_unit":"orders","rows":[{"key":"a","weight":"40","inputs":{"q":72,"cap":100,"downtime":20}},{"key":"b","weight":"5","inputs":{"q":30,"cap":100,"downtime":100}}]}'
```

Из 45 заказов 40 относятся к смене с изменением решения; 5 в `unknown`, не в нуле. Передавайте непрозрачный уникальный ключ и неотрицательный вес в одной единице. Для агрегатов `inputs` содержит `group` и при необходимости `values`; вес относится ко всей группе один раз. Не складывайте объёмы пересекающихся выборок. Это объём под риском, не прибыль, не убыток и не прогноз. `business-sample` принимает такой же формат через stdin и сохраняет агрегаты без ключей и входных строк. Общий список `business` отделяет `none` и `stale` от `partial` и `complete`; полнота относится только к переданным объектам. Суммы и единицы не уходят в Atlas и переносимый эталон. Данные в примерах синтетические.

## Evidence and limits

- Names are leads. Explicitly map aliases using a Git binding such as `{"path":"report.py","name":"utilization","rename":{"units":"q","hours":"cap"}}`. A binding is unique by exact file and name. An ambiguous definition, removed file, missing parse or invalid mapping cannot silently replace a bound source. A source may be listed once per scope; use up to eight bindings and 256 scopes per project. Proposal `version` is the current ledger version, starting at zero. Read the version again after any write. Approvals lock edits until reopened.
- Git discovery covers selected arithmetic assignments/returns, SQL aliases, BSL, 1C data composition XML fields, simple Markdown definitions and explicit `@metric rate = units / capacity` comments where supported. It is not a compiler or general natural-language parser. Not every file or expression is covered. Discovery skips files above 512,000 bytes, caps candidates at 64 per file and can miss dynamic SQL, control flow, helpers, joins, runtime configuration, upstream changes outside the pinned files and unusual encodings. Unavailable expressions appear blank or as a coverage gap. `files_with_gaps` is not a completeness guarantee. Inspect `depth` and the actual source. Folder/ZIP scans alone do not maintain the business ledger.
- To document a separately checked report without importing an environment, use a binding like `{"external":"Summary section 2","revision":"edition-3","expression":"q / cap * 100"}`. This is a manual assertion, not a live connection. External revisions do not refresh themselves and cannot pass the Git-only CI gate. Prefer tracked sanitized exports. Do not send sensitive inputs, personal data or proprietary source through a model. The project database includes expression history; protect it like the source code. Automatic masking is not a guarantee. A host or model client may log requests.
- Expressions are limited to 350 characters and a bounded arithmetic grammar: identifiers, decimal literals, `+ - * /`, parentheses, `abs`, `min`, `max`, `round`. Shape comparison preserves operation order; it is not algebraic proof. Supply 1–500 rows. For `sum` and `avg`, supply explicit groups: `{"rows":[{"group":[{"q":5,"cap":10},{"q":90,"cap":90}]}]}`. `SUM(q)/SUM(cap)*100` gives 95, `AVG(q/cap)*100` gives 75. A mixed comparison with a scalar side needs its own `values` object alongside `group`. No automatic grouping, nested aggregates or mixing raw columns and aggregate expressions inside one formula. Up to 500 detail rows in total. A missing operand invalidates the whole group. Supply the intended SQL or report population yourself, including filters, null policy and joins.

## Keep a decision and check it in CI

The existing MCP `workbench` exposes the reads above in full and compact profiles. Only the full profile offers drafts. Saving comparison counts and approving are local CLI actions, never MCP actions. Keep inputs out of shell history; use UTF-8 JSON on stdin for a saved comparison. The input file contains the same parameters as `business_diff` plus `version` (1 after initial proposal). Up to 1 MB. Only the latest comparison summary is current; earlier entries and decisions remain in history. A measurement event records the inputs’ formula snapshot under `observed`; a reviewed reference stays pinned even if that file has subsequently changed.

```sh
cx business-sample SHA < private-sample.json
cx workbench business_history '{"concept":"yield_rate","scope":"shift"}'
cx business-decide SHA yield_rate shift 2 exception reviewer 'Both bases explicitly allowed here' --reference 0
cx business-check SHA
cx business-export SHA > /protected/rules.json
```

`business-decide` shows the exact snapshot and requires interactive confirmation. The owner is a declared label, not authentication. Choose `approve` to require all bound formulas to match the reference, `exception` to permit those specific differences, or `reopen` to change the scope. A nonconforming formula does **not** become valid when a reference is selected. Review the current inputs, paths, policy and any gaps first. This is a local review workflow, not tamper-proof storage or authorization for business operations.

In CI install a trusted copy of Cortex, index the candidate checkout with the same project name in a new private data directory, then run `cx business-check SHA --baseline < /protected/rules.json`. Supply the baseline independently of the change being checked. Protect it using CI permissions like a reviewed policy file: it names paths, bindings and content fingerprints; it is not signed. The project must opt into this step. The export is compact UTF-8 (1 MB including its final newline). Preserve these bytes when redirecting it. If an older indexer changes the shared database, refresh the project with this release before approval. An interrupted discovery retries on the next index without recording a false deletion. No existing CI job is silently modified.

`OBSERVED` is a draft with one observed shape; `REVIEW` means different structures, `CONFLICT` a measured discrepancy, `INCOMPLETE` insufficient data, `REGRESSION` source drift or deviation from the approved shape. Only `APPROVED` and the exact `EXCEPTION` pass. Missing, dirty, empty or nonmatching states fail closed. File fingerprints are conservative: even moving a definition or editing a comment in its file can require review. The check covers only bound files and names, not every new use or transitive dependency. Use [scope pins](universal.md) for neighboring code.
