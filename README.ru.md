[English](README.md) · **Русский** · [简体中文](README.zh-CN.md) · [Español](README.es.md) · [日本語](README.ja.md) · [Deutsch](README.de.md) · [Português (BR)](README.pt-BR.md) · [Français](README.fr.md)

# Cortex

**Локальная память проекта для AI-агентов**

Второй агент может продолжить работу, не перечитывая весь чат. Cortex индексирует коммит Git, находит связи в коде и хранит решения, неудачные попытки и оставшиеся проверки. С ним можно работать из командной строки или через MCP. Для индексации не нужен ключ модели.

[Справочник](GUIDE-RU.md) · [Безопасность](SECURITY.md) · [Тесты](CONTRIBUTING.md) · [MCP](GUIDE.md#connect) · [CLI](GUIDE.md#cli) · [CITATION.cff](CITATION.cff)

## Что можно спросить?

| | CLI / MCP |
| :--- | :--- |
| **Где это определено?** | `context` → `inspect_file` · Получите короткую подборку по задаче и откройте нужные строки, а не файлы целиком. |
| **Что может сломаться?** | `impact` → `workbench map` · Найдите места вызова и ссылки в Python, TypeScript и TSX. Это подсказки для проверки, а не подтверждение вызова во время работы программы. |
| **На чём остановился предыдущий агент?** | `task_status` → `workbench handover` · Посмотрите решения, открытые требования и проверки по задаче. Перед продолжением сверьте коммит. |

## Попробуйте на самом Cortex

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

### Cortex Beacon 2280

Пройдите по двум исходящим вызовам от `beacon_2280`. Чей профиль в конце цепочки? Для ответа достаточно прочитать пример, запускать его не нужно.

```sh
uv run --locked python dev.py --project cortex-demo impact beacon_2280 --direction outgoing
uv run --locked python dev.py --project cortex-demo impact follow_signal --direction outgoing
uv run --locked python dev.py --project cortex-demo inspect examples/beacon.py --start 4 --count 2
```

[Пример: examples/beacon.py](examples/beacon.py)

## Подключение клиента

Выберите одну команду. Она **не меняет настройки**. Проверьте и выполните строку `install` из ответа, затем `check`. Для других MCP-клиентов с транспортом stdio подойдёт блок `configuration`. Автоматические хуки есть только в дополнительной интеграции с Hermes.

```sh
uv run --locked python dev.py connect claude
uv run --locked python dev.py connect codex
uv run --locked python dev.py connect hermes
```

## Данные и ограничения

SQLite хранит исходный текст без шифрования. Индексируйте только доверенные репозитории. Клиент может передавать фрагменты своей модели. Для разных уровней доступа используйте отдельные базы. Сокращение чтений не гарантирует уменьшения счёта.

<details>
<summary>Подробная документация на русском</summary>

[GUIDE-RU](GUIDE-RU.md) · [CLIENTS](CLIENTS.md) · [CONTEXT](CONTEXT.md) · [CONTINUITY](CONTINUITY.md) · [TASKS](TASKS.md) · [INSIGHTS](INSIGHTS.md) · [CONTROL](CONTROL.md) · [DESKTOP](DESKTOP.md) · [SERVER](SERVER.md) · [WORKBENCH](WORKBENCH.md) · [PROCESS](PROCESS.md) · [GREENFIELD](GREENFIELD.md)

</details>

---

Автор: [Miron2280](https://github.com/Miron2280) · [Лицензия и использование](PUBLIC.md) · [llms.txt](llms.txt) · [Changelog](CHANGELOG.md)
