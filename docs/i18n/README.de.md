<p align="center"><a href="../../README.md">English</a> · <a href="README.ru.md">Русский</a> · <a href="README.zh-CN.md">简体中文</a> · <a href="README.es.md">Español</a> · <a href="README.ja.md">日本語</a> · <strong>Deutsch</strong> · <a href="README.pt-BR.md">Português (BR)</a> · <a href="README.fr.md">Français</a></p>

<p align="center"><img src="../assets/cortex.svg" width="896" alt="Cortex · Lokales Projektgedächtnis für Coding-Agenten"></p>

<p align="center"><strong>Lokales Projektgedächtnis für Coding-Agenten</strong></p>

<p align="center">
  <a href="#quick-start"><img height="40" alt="Schnellstart" src="../assets/de/start.svg"></a>
  <a href="#mcp"><img height="40" alt="MCP verbinden" src="../assets/de/connect.svg"></a>
  <a href="../architecture.md"><img height="40" alt="Codekarte" src="../assets/de/map.svg"></a>
</p>

<p align="center">
  <a href="https://github.com/Miron2280/cortex/actions/workflows/check.yml"><img src="https://github.com/Miron2280/cortex/actions/workflows/check.yml/badge.svg?branch=main" alt="Prüfungen: Windows + Linux"></a>
  · <a href="../guide.md">Handbuch</a> · <a href="../README.md">Docs</a> · <a href="../../examples/beacon.py">Beacon 2280</a> · <a href="https://github.com/Miron2280/cortex/issues">Issues</a>
</p>

Cortex verknüpft Git-Commits, Codeverweise und offene Prüfungen. Ein anderer Agent kann ohne den gesamten Chat weiterarbeiten. Der Index entsteht lokal ohne Modellschlüssel.

<a name="quick-start"></a>

## Schnellstart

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

<a name="mcp"></a>

## Client verbinden · MCP

Einen Befehl wählen. Er zeigt die Konfiguration an und **installiert nichts**. Die ausgegebene Zeile `install` prüfen und ausführen, anschließend `check`. Andere MCP-Clients mit stdio können `configuration` verwenden. Automatische Hooks bietet nur die optionale Hermes-Integration.

```sh
uv run --locked python dev.py connect claude
uv run --locked python dev.py connect codex
uv run --locked python dev.py connect hermes
```

## Codekarte

```mermaid
flowchart LR
    G["Git-Commit"] --> I["Lokaler Index"] --> C["Codekontext"]
    T["Aufgabenjournal"] --> H["Übergabe"]
    C --> A["CLI / MCP"]
    H --> A
```

[Interaktiver Graph](../architecture.md#atlas) · [Codekarte](../../cortex/README.md) · [API](../../dev.py)

<details>
<summary><strong>Wo ist das definiert?</strong></summary>

Zuerst den Kontext mit einer Größenbegrenzung abrufen, dann nur die relevanten Zeilen lesen.

`context → inspect_file` · [brief.py](../../cortex/index/brief.py)

</details>

<details>
<summary><strong>Was könnte die Änderung beeinträchtigen?</strong></summary>

Aufrufer und Verweise in Python, TypeScript und TSX suchen. Die Treffer sind Hinweise, keine Belege für das Laufzeitverhalten.

`impact → workbench map` · [graph.py](../../cortex/index/graph.py)

</details>

<details>
<summary><strong>Wo hat der letzte Agent aufgehört?</strong></summary>

Entscheidungen, offene Anforderungen und Prüfergebnisse nachlesen. Vor dem Fortsetzen den Commit prüfen.

`task_status → workbench handover` · [handoff.py](../../cortex/workflow/handoff.py)

</details>

<details>
<summary><strong>Cortex Beacon 2280 · Aufrufe verfolgen</strong></summary>

Folge den beiden Aufrufen ab `beacon_2280`. Wessen Profil steht am Ende? Es genügt, das Beispiel zu lesen.

```sh
uv run --locked python dev.py --project cortex-demo impact beacon_2280 --direction outgoing
uv run --locked python dev.py --project cortex-demo impact follow_signal --direction outgoing
uv run --locked python dev.py --project cortex-demo inspect examples/beacon.py --start 4 --count 2
```

[Beispiel: examples/beacon.py](../../examples/beacon.py)

</details>

## Daten und Grenzen

SQLite speichert Quelltext unverschlüsselt. Nur vertrauenswürdige Repositories indexieren. Clients können Ausschnitte an ihr Modell senden. Für getrennte Vertrauensbereiche getrennte Datenbanken verwenden. Weniger Lesevorgänge garantieren keine niedrigeren Kosten.

[Sicherheit](../../.github/SECURITY.md) · [Tests](../../.github/CONTRIBUTING.md) · [Lizenz und Nutzung](../publication.md) · [Changelog](../../CHANGELOG.md)

---

Autor: [Miron2280](https://github.com/Miron2280) · [CITATION.cff](../../CITATION.cff) · [llms.txt](../../llms.txt)
