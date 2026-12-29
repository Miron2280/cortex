[English](README.md) · [Русский](README.ru.md) · [简体中文](README.zh-CN.md) · [Español](README.es.md) · [日本語](README.ja.md) · [Deutsch](README.de.md) · **Português (BR)** · [Français](README.fr.md)

# Cortex

**Memória local de projetos para agentes de programação**

Outro agente pode retomar uma tarefa sem reler a conversa inteira. O Cortex indexa um commit do Git, rastreia referências no código e registra decisões, tentativas que falharam e verificações pendentes. Use a linha de comando ou um cliente MCP. A indexação dispensa chave de modelo.

[Guia](GUIDE.md) · [Segurança](SECURITY.md) · [Testes](CONTRIBUTING.md) · [MCP](GUIDE.md#connect) · [CLI](GUIDE.md#cli) · [CITATION.cff](CITATION.cff)

## O que posso perguntar?

| | CLI / MCP |
| :--- | :--- |
| **Onde está a definição?** | `context` → `inspect_file` · Peça um contexto com limite de tamanho e abra apenas as linhas necessárias. |
| **O que pode parar de funcionar?** | `impact` → `workbench map` · Encontre chamadas e referências em Python, TypeScript e TSX. São indícios, não provas do comportamento em execução. |
| **Onde o agente anterior parou?** | `task_status` → `workbench handover` · Consulte decisões, requisitos pendentes e verificações. Confira o commit antes de continuar. |

## Experimente com o próprio código do Cortex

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

### Cortex Beacon 2280

Siga as duas chamadas a partir de `beacon_2280`. De quem é o perfil no fim do caminho? Basta ler o exemplo, sem executá-lo.

```sh
uv run --locked python dev.py --project cortex-demo impact beacon_2280 --direction outgoing
uv run --locked python dev.py --project cortex-demo impact follow_signal --direction outgoing
uv run --locked python dev.py --project cortex-demo inspect examples/beacon.py --start 4 --count 2
```

[Exemplo: examples/beacon.py](examples/beacon.py)

## Conecte um cliente

Escolha um comando. Ele exibe a configuração e **não instala nada**. Revise e execute a linha `install` e depois `check`. Outros clientes MCP com stdio podem usar `configuration`. Apenas a integração opcional com o Hermes oferece hooks automáticos.

```sh
uv run --locked python dev.py connect claude
uv run --locked python dev.py connect codex
uv run --locked python dev.py connect hermes
```

## Dados e limites

O SQLite armazena o código sem criptografia. Indexe apenas repositórios confiáveis. O cliente pode enviar trechos ao modelo. Use bancos separados para diferentes níveis de confiança. Menos leituras não garantem uma conta menor.

<details>
<summary>Referências em russo</summary>

[GUIDE-RU](GUIDE-RU.md) · [CLIENTS](CLIENTS.md) · [CONTEXT](CONTEXT.md) · [CONTINUITY](CONTINUITY.md) · [TASKS](TASKS.md) · [INSIGHTS](INSIGHTS.md) · [CONTROL](CONTROL.md) · [DESKTOP](DESKTOP.md) · [SERVER](SERVER.md) · [WORKBENCH](WORKBENCH.md) · [PROCESS](PROCESS.md) · [GREENFIELD](GREENFIELD.md)

</details>

---

Autor: [Miron2280](https://github.com/Miron2280) · [Licença e uso](PUBLIC.md) · [llms.txt](llms.txt) · [Changelog](CHANGELOG.md)
