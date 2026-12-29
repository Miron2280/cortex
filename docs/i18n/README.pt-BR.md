<p align="center"><a href="../../README.md">English</a> · <a href="README.ru.md">Русский</a> · <a href="README.zh-CN.md">简体中文</a> · <a href="README.es.md">Español</a> · <a href="README.ja.md">日本語</a> · <a href="README.de.md">Deutsch</a> · <strong>Português (BR)</strong> · <a href="README.fr.md">Français</a></p>

<p align="center"><img src="../assets/cortex.svg" width="896" alt="Cortex · Memória local de projetos para agentes de programação"></p>

<p align="center"><strong>Memória local de projetos para agentes de programação</strong></p>

<p align="center">
  <a href="#quick-start"><img height="40" alt="Início rápido" src="../assets/pt-BR/start.svg"></a>
  <a href="#mcp"><img height="40" alt="Conectar MCP" src="../assets/pt-BR/connect.svg"></a>
  <a href="../architecture.md"><img height="40" alt="Mapa do código" src="../assets/pt-BR/map.svg"></a>
</p>

<p align="center">
  <a href="https://github.com/Miron2280/cortex/actions/workflows/check.yml"><img src="https://github.com/Miron2280/cortex/actions/workflows/check.yml/badge.svg?branch=main" alt="Testes: Windows + Linux"></a>
  · <a href="../guide.md">Guia</a> · <a href="../README.md">Docs</a> · <a href="../../examples/beacon.py">Beacon 2280</a> · <a href="https://github.com/Miron2280/cortex/issues">Issues</a>
</p>

O Cortex registra commits do Git, referências e verificações pendentes. Outro agente pode continuar sem reler a conversa. A indexação é local e não exige chave de modelo.

<a name="quick-start"></a>

## Início rápido

Você precisa do Git, Python 3.12+ e [uv](https://docs.astral.sh/uv/). Execute os comandos em uma pasta nova. Use um clone do Git, não um ZIP.

```sh
git clone https://github.com/Miron2280/cortex.git
cd cortex
uv sync --locked
uv run --locked python dev.py --project cortex-demo index . HEAD
uv run --locked python dev.py --project cortex-demo doctor
uv run --locked python dev.py --project cortex-demo context next_action --budget 4000
```

Procure `workspace.state = matches` na saída de `doctor`. É normal ver `model_called = false`. Para referências semânticas de TypeScript, instale o Node.js e execute `npm ci --ignore-scripts`.

<a name="mcp"></a>

## Conecte um cliente · MCP

Escolha um comando. Ele exibe a configuração e **não instala nada**. Revise e execute a linha `install` e depois `check`. Outros clientes MCP com stdio podem usar `configuration`. Apenas a integração opcional com o Hermes oferece hooks automáticos.

```sh
uv run --locked python dev.py connect claude
uv run --locked python dev.py connect codex
uv run --locked python dev.py connect hermes
```

## Mapa do código

```mermaid
flowchart LR
    G["Commit do Git"] --> I["Índice local"] --> C["Contexto do código"]
    T["Diário da tarefa"] --> H["Transição"]
    C --> A["CLI / MCP"]
    H --> A
```

[Explorar o grafo interativo](../architecture.md#atlas) · [Mapa do código](../../cortex/README.md) · [API](../../dev.py)

<details>
<summary><strong>Onde está a definição?</strong></summary>

Peça um contexto com limite de tamanho e abra apenas as linhas necessárias.

`context → inspect_file` · [brief.py](../../cortex/index/brief.py)

</details>

<details>
<summary><strong>O que pode parar de funcionar?</strong></summary>

Encontre chamadas e referências em Python, TypeScript e TSX. São indícios, não provas do comportamento em execução.

`impact → workbench map` · [graph.py](../../cortex/index/graph.py)

</details>

<details>
<summary><strong>Onde o agente anterior parou?</strong></summary>

Consulte decisões, requisitos pendentes e verificações. Confira o commit antes de continuar.

`task_status → workbench handover` · [handoff.py](../../cortex/workflow/handoff.py)

</details>

<details>
<summary><strong>Cortex Beacon 2280 · Seguir chamadas</strong></summary>

Siga as duas chamadas a partir de `beacon_2280`. De quem é o perfil no fim do caminho? Basta ler o exemplo, sem executá-lo.

```sh
uv run --locked python dev.py --project cortex-demo impact beacon_2280 --direction outgoing
uv run --locked python dev.py --project cortex-demo impact follow_signal --direction outgoing
uv run --locked python dev.py --project cortex-demo inspect examples/beacon.py --start 4 --count 2
```

[Exemplo: examples/beacon.py](../../examples/beacon.py)

</details>

## Dados e limites

O SQLite armazena o código sem criptografia. Indexe apenas repositórios confiáveis. O cliente pode enviar trechos ao modelo. Use bancos separados para diferentes níveis de confiança. Menos leituras não garantem uma conta menor.

[Segurança](../../.github/SECURITY.md) · [Testes](../../.github/CONTRIBUTING.md) · [Licença e uso](../publication.md) · [Changelog](../../CHANGELOG.md)

---

Autor: [Miron2280](https://github.com/Miron2280) · [CITATION.cff](../../CITATION.cff) · [llms.txt](../../llms.txt)
