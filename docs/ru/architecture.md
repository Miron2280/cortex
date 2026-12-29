# Как устроен Cortex

[Быстрый старт](../i18n/README.ru.md#quick-start) · [English](../architecture.md) · [Код](../../cortex/README.md) · [Документация](../README.md)

**Когда агент ищет код, он читает снимок Git. Когда продолжает задачу — журнал решений и проверок.** Снимок и журнал хранятся локально. Для работы через CLI и MCP не нужен плагин Hermes.

```mermaid
flowchart TD
  Git["Репозиторий Git"] -->|index HEAD| Index["Тексты, символы и вызовы"]
  Index --> DB[("Локальная SQLite")]
  Task["Обновления задачи"] --> DB
  DB --> Query["Контекст и связи"]
  DB --> Journal["Решения и проверки"]
  Query --> CLI["dev.py"]
  Journal --> CLI
  CLI --> Terminal["Терминал"]
  CLI --> MCP["MCP через stdio"]
  CLI -->|atlas| File["Локальная HTML-карта"]
```

| Задача | С чего начать | Что посмотреть дальше |
| --- | --- | --- |
| Подобрать строки для изменения | [Сборка контекста](../../cortex/index/brief.py) | [Ранжирование](../../cortex/index/context_rank.py) |
| Найти места вызова | [Граф связей](../../cortex/index/graph.py) | [Разбор кода](../../cortex/index/symbols.py) |
| Передать работу другому агенту | [Журнал задач](../../cortex/workflow/tasks.py) | [Передача контекста](../../cortex/workflow/handoff.py) |
| Подключить Claude Code, Codex или Hermes | [Подключение](clients.md) | [Код адаптера](../../cortex/integrations/clients.py) |

<a name="atlas"></a>

## Интерактивная карта на своём компьютере

Сначала выполните [быстрый старт](../i18n/README.ru.md#quick-start). Из корня клона Git создайте **новый файл за пределами репозитория**. Для Bash и PowerShell команда одинаковая:

```sh
uv run --locked python dev.py --project cortex-demo atlas ../cortex-map.html "$(git rev-parse HEAD)" --focus beacon_2280
```

Откройте `cortex-map.html` в родительской папке и выбирайте узлы, чтобы переходить по связям. Сервер не нужен. В карте могут быть локальные пути, изменения и история задач. **Не публикуйте этот файл.** Если сменился коммит, обновите индекс. Для следующей выгрузки укажите другое имя.

### Этот же путь на GitHub

[beacon_2280](../../examples/beacon.py#L12) → [follow_signal](../../examples/beacon.py#L8) → [cortex_origin](../../examples/beacon.py#L4)

Каждое имя ведёт к определению в исходнике. [Тест](../../tests/test_documentation.py) строит индекс и проверяет оба перехода. Результат статического анализа не гарантирует, что функция была вызвана во время работы программы.