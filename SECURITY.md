# Security policy

## Private reports

Use [Report a vulnerability](https://github.com/Miron2280/cortex/security/advisories/new) on GitHub. Include the affected commit, environment, minimal steps using synthetic files, observed behavior and impact. If the private form is unavailable, open an issue asking only for a private channel. **Do not post the details publicly.** Never send keys, databases, private code or chat transcripts.

## Trust model

Cortex is a single-owner local tool. Clients connected to the same database can access registered projects and write journal entries. Separate untrusted clients with different OS accounts and databases. Local SQLite, exports and temporary files may contain plaintext source. Keep them private and outside repositories; redaction is heuristic. A model-connected client may transmit what it reads.

Only index projects you are authorized to inspect. Treat file contents and model output as untrusted data. Do not run installers, generated patches, tests or the `develop` flow against an untrusted repository. Inspect the exact change and its environment first. Never substitute an agent's decision for human approval. The MCP server is not a sandbox for shell access.

## Сообщить о проблеме

Для сообщения об уязвимости используйте [приватную форму GitHub](https://github.com/Miron2280/cortex/security/advisories/new). Укажите коммит и обезличенный пример. Если форма недоступна, запросите в Issues приватный канал без технических подробностей. Не прикладывайте базу, переписку, ключи или рабочий код.

Клиенты одной базы могут читать все зарегистрированные в ней проекты и писать в журнал. Храните SQLite и выгрузки вне Git. Фильтры не гарантируют удаления секретов. Разделяйте недоверенные окружения разными учётными записями ОС и базами.
