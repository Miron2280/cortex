[English](README.md) · [Русский](README.ru.md) · [简体中文](README.zh-CN.md) · [Español](README.es.md) · [日本語](README.ja.md) · **Deutsch** · [Português (BR)](README.pt-BR.md) · [Français](README.fr.md)

# Cortex

**Lokales Projektgedächtnis für Coding-Agenten**

Ein zweiter Agent kann die Arbeit übernehmen, ohne den gesamten Chat erneut zu lesen. Cortex indexiert einen Git-Commit, verfolgt Codeverweise und hält Entscheidungen, Fehlversuche und offene Prüfungen fest. CLI und MCP greifen auf dieselben Daten zu. Der Index braucht keinen Modellschlüssel.

[Handbuch](GUIDE.md) · [Sicherheit](SECURITY.md) · [Tests](CONTRIBUTING.md) · [MCP](GUIDE.md#connect) · [CLI](GUIDE.md#cli) · [CITATION.cff](CITATION.cff)

## Welche Fragen kann ich stellen?

| | CLI / MCP |
| :--- | :--- |
| **Wo ist das definiert?** | `context` → `inspect_file` · Zuerst den Kontext mit einer Größenbegrenzung abrufen, dann nur die relevanten Zeilen lesen. |
| **Was könnte die Änderung beeinträchtigen?** | `impact` → `workbench map` · Aufrufer und Verweise in Python, TypeScript und TSX suchen. Die Treffer sind Hinweise, keine Belege für das Laufzeitverhalten. |
| **Wo hat der letzte Agent aufgehört?** | `task_status` → `workbench handover` · Entscheidungen, offene Anforderungen und Prüfergebnisse nachlesen. Vor dem Fortsetzen den Commit prüfen. |

## Cortex am eigenen Quellcode ausprobieren

Erforderlich sind Git, Python 3.12+ und [uv](https://docs.astral.sh/uv/). Die Befehle in einem neuen Verzeichnis ausführen. Einen Git-Klon verwenden, kein ZIP-Archiv.

```sh
git clone https://github.com/Miron2280/cortex.git
cd cortex
uv sync --locked
uv run --locked python dev.py --project cortex-demo index . HEAD
uv run --locked python dev.py --project cortex-demo doctor
uv run --locked python dev.py --project cortex-demo context next_action --budget 4000
```

In der Ausgabe von `doctor` sollte `workspace.state = matches` stehen. `model_called = false` ist normal. Für semantische TypeScript-Verweise zusätzlich Node.js installieren und `npm ci --ignore-scripts` ausführen.

### Cortex Beacon 2280

Folge den beiden Aufrufen ab `beacon_2280`. Wessen Profil steht am Ende? Es genügt, das Beispiel zu lesen.

```sh
uv run --locked python dev.py --project cortex-demo impact beacon_2280 --direction outgoing
uv run --locked python dev.py --project cortex-demo impact follow_signal --direction outgoing
uv run --locked python dev.py --project cortex-demo inspect examples/beacon.py --start 4 --count 2
```

[Beispiel: examples/beacon.py](examples/beacon.py)

## Client verbinden

Einen Befehl wählen. Er zeigt die Konfiguration an und **installiert nichts**. Die ausgegebene Zeile `install` prüfen und ausführen, anschließend `check`. Andere MCP-Clients mit stdio können `configuration` verwenden. Automatische Hooks bietet nur die optionale Hermes-Integration.

```sh
uv run --locked python dev.py connect claude
uv run --locked python dev.py connect codex
uv run --locked python dev.py connect hermes
```

## Daten und Grenzen

SQLite speichert Quelltext unverschlüsselt. Nur vertrauenswürdige Repositories indexieren. Clients können Ausschnitte an ihr Modell senden. Für getrennte Vertrauensbereiche getrennte Datenbanken verwenden. Weniger Lesevorgänge garantieren keine niedrigeren Kosten.

<details>
<summary>Weitere Dokumentation auf Russisch</summary>

[GUIDE-RU](GUIDE-RU.md) · [CLIENTS](CLIENTS.md) · [CONTEXT](CONTEXT.md) · [CONTINUITY](CONTINUITY.md) · [TASKS](TASKS.md) · [INSIGHTS](INSIGHTS.md) · [CONTROL](CONTROL.md) · [DESKTOP](DESKTOP.md) · [SERVER](SERVER.md) · [WORKBENCH](WORKBENCH.md) · [PROCESS](PROCESS.md) · [GREENFIELD](GREENFIELD.md)

</details>

---

Autor: [Miron2280](https://github.com/Miron2280) · [Lizenz und Nutzung](PUBLIC.md) · [llms.txt](llms.txt) · [Changelog](CHANGELOG.md)
