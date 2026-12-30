<p align="center"><a href="../../README.md">English</a> · <strong>Русский</strong> · <a href="README.zh-CN.md">简体中文</a> · <a href="README.es.md">Español</a> · <a href="README.ja.md">日本語</a> · <a href="README.de.md">Deutsch</a> · <a href="README.pt-BR.md">Português (BR)</a> · <a href="README.fr.md">Français</a></p>

<p align="center"><img src="../assets/cortex.svg" width="896" alt="Cortex · Локальная память проекта для AI-агентов"></p>

<p align="center"><strong>Локальная память проекта для AI-агентов</strong></p>

<p align="center">
  <a href="#quick-start"><img height="40" alt="Быстрый старт" src="../assets/ru/start.svg"></a>
  <a href="#mcp"><img height="40" alt="Подключить MCP" src="../assets/ru/connect.svg"></a>
  <a href="../ru/architecture.md"><img height="40" alt="Карта кода" src="../assets/ru/map.svg"></a>
</p>

<p align="center">
  <a href="https://github.com/Miron2280/cortex/actions/workflows/check.yml"><img src="https://github.com/Miron2280/cortex/actions/workflows/check.yml/badge.svg?branch=main" alt="Проверки: Windows + Linux"></a>
  · <a href="../ru/guide.md">Справочник</a> · <a href="../README.md">Docs</a> · <a href="../../examples/beacon.py">Beacon 2280</a> · <a href="https://github.com/Miron2280/cortex/issues">Issues</a>
</p>

Cortex связывает коммиты Git, вызовы в коде и результаты проверок. Следующий агент видит, где остановилась работа, без перечитывания всей переписки. Индекс строится локально, без ключа модели.

<a name="quick-start"></a>

## Быстрый старт

Нужны Git, Python 3.12+ и [uv](https://docs.astral.sh/uv/). Выполните команды в новой папке. Нужен клон Git, а не ZIP.

```sh
git clone https://github.com/Miron2280/cortex.git
cd cortex
uv sync --locked
uv run --locked python dev.py --project cortex-demo index . HEAD
uv run --locked python dev.py --project cortex-demo doctor
uv run --locked python dev.py --project cortex-demo context next_action --budget 4000
```

В ответе `doctor` проверьте `workspace.state = matches`. Значение `model_called = false` ожидаемо. Для семантических ссылок TypeScript установите Node.js и выполните `npm ci --ignore-scripts`.

<a name="mcp"></a>

## Подключение клиента · MCP

Выберите одну команду. Она **не меняет настройки**. Проверьте и выполните строку `install` из ответа, затем `check`. Для других MCP-клиентов с транспортом stdio подойдёт блок `configuration`. Автоматические хуки есть только в дополнительной интеграции с Hermes.

```sh
uv run --locked python dev.py connect claude
uv run --locked python dev.py connect codex
uv run --locked python dev.py connect hermes
```

## Карта кода

```mermaid
flowchart LR
    G["Коммит Git"] --> I["Локальный индекс"] --> C["Контекст кода"]
    T["Журнал задачи"] --> H["Передача задачи"]
    C --> A["CLI / MCP"]
    H --> A
```

[Открыть интерактивный граф](../ru/architecture.md#atlas) · [Карта кода](../../cortex/README.md) · [API](../../dev.py)

<details>
<summary><strong>Где это определено?</strong></summary>

Получите короткую подборку по задаче и откройте нужные строки, а не файлы целиком.

`context → inspect_file` · [brief.py](../../cortex/index/brief.py)

</details>

<details>
<summary><strong>Что может сломаться?</strong></summary>

Для Python, TypeScript, Go, Rust, C#, Java и других языков можно проверить, что менялось в зависимостях между сессиями. `pin_scope` фиксирует область задачи, `recheck` показывает цепочку до правки и подходящие тесты. Это не результат их запуска. [Примеры](../universal.md) · [Анализ 1С](../ru/onec.md).

`impact → workbench map` · [graph.py](../../cortex/index/graph.py)

</details>

<details>
<summary><strong>На чём остановился предыдущий агент?</strong></summary>

Посмотрите решения, открытые требования и проверки по задаче. Перед продолжением сверьте коммит.

`task_status → workbench handover` · [handoff.py](../../cortex/workflow/handoff.py)

</details>

<details>
<summary><strong>Cortex Beacon 2280 · Пройти по графу</strong></summary>

Пройдите по двум исходящим вызовам от `beacon_2280`. Чей профиль в конце цепочки? Для ответа достаточно прочитать пример, запускать его не нужно.

```sh
uv run --locked python dev.py --project cortex-demo impact beacon_2280 --direction outgoing
uv run --locked python dev.py --project cortex-demo impact follow_signal --direction outgoing
uv run --locked python dev.py --project cortex-demo inspect examples/beacon.py --start 4 --count 2
```

[Пример: examples/beacon.py](../../examples/beacon.py)

</details>

### Одна метрика, разные формулы

При индексации Cortex находит кандидатов, а не утверждает правила. [Сравните расчёты на одних входных данных](../business.md), зафиксируйте назначение и согласуйте эталон либо исключение. История пополняется при индексации и принятии решений, а не только при закрытии задачи.

## Данные и ограничения

SQLite хранит исходный текст без шифрования. Индексируйте только доверенные репозитории. Клиент может передавать фрагменты своей модели. Для разных уровней доступа используйте отдельные базы. Сокращение чтений не гарантирует уменьшения счёта.

[Безопасность](../../.github/SECURITY.md) · [Тесты](../../.github/CONTRIBUTING.md) · [Лицензия и использование](../publication.md) · [Changelog](../../CHANGELOG.md)

---

Автор: [Miron2280](https://github.com/Miron2280) · [CITATION.cff](../../CITATION.cff) · [llms.txt](../../llms.txt)
