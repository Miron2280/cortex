# Publication and reuse

This is the public repository of [Miron2280](https://github.com/Miron2280). No open-source license has been granted for Cortex in this revision. Public visibility is not an additional grant to distribute or incorporate the code. See [GitHub licensing guidance](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository). For reuse requests, contact the owner through [Issues](https://github.com/Miron2280/cortex/issues).

Публичный доступ к репозиторию не означает выдачу открытой лицензии на код Cortex. Чтобы согласовать использование, свяжитесь с владельцем через Issues.

## Dependencies

The repository contains source and lockfiles, not vendored packages. Dependencies retain their own terms. The MCP SDK, pydantic-monty, Tree-sitter, the direct Python, TypeScript and BSL grammars, SQLGlot and PyYAML use MIT. See the language pack (MIT OR Apache-2.0) and its individual grammars for their notices. Other direct dependencies include defusedxml (PSFL), protobuf (BSD-3-Clause) and the optional TypeScript compiler (Apache-2.0). Check the installed distributions for complete notices, including transitive dependencies.

## Exporting a reviewed revision

Run the [checks](../.github/CONTRIBUTING.md) and verify Git status. `uv run --locked python -m scripts.public_snapshot ../cortex-review.zip` exports allowed files from the **committed HEAD** to a new file outside the checkout. It does not publish or include Git history. Check the manifest, examples, links, license, author metadata and file modes. Scan the result for secrets independently. Pattern filters are not a guarantee.

Do not include local databases, agent profiles, session IDs, private projects, reports, graph exports, task journals or old private history. For a first public import use a clean repository and a reviewed public author identity. Do not push an existing internal branch.
