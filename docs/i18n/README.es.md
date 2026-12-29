<p align="center"><a href="../../README.md">English</a> · <a href="README.ru.md">Русский</a> · <a href="README.zh-CN.md">简体中文</a> · <strong>Español</strong> · <a href="README.ja.md">日本語</a> · <a href="README.de.md">Deutsch</a> · <a href="README.pt-BR.md">Português (BR)</a> · <a href="README.fr.md">Français</a></p>

<p align="center"><img src="../assets/cortex.svg" width="896" alt="Cortex · Memoria local de proyectos para agentes de programación"></p>

<p align="center"><strong>Memoria local de proyectos para agentes de programación</strong></p>

<p align="center">
  <a href="#quick-start"><img height="40" alt="Inicio rápido" src="../assets/es/start.svg"></a>
  <a href="#mcp"><img height="40" alt="Conectar MCP" src="../assets/es/connect.svg"></a>
  <a href="../architecture.md"><img height="40" alt="Mapa de código" src="../assets/es/map.svg"></a>
</p>

<p align="center">
  <a href="https://github.com/Miron2280/cortex/actions/workflows/check.yml"><img src="https://github.com/Miron2280/cortex/actions/workflows/check.yml/badge.svg?branch=main" alt="Pruebas: Windows + Linux"></a>
  · <a href="../guide.md">Guía</a> · <a href="../README.md">Docs</a> · <a href="../../examples/beacon.py">Beacon 2280</a> · <a href="https://github.com/Miron2280/cortex/issues">Issues</a>
</p>

Cortex registra commits de Git, referencias y verificaciones pendientes. Otro agente puede continuar sin releer el chat. La indexación es local y no requiere una clave de modelo.

<a name="quick-start"></a>

## Inicio rápido

Necesitas Git, Python 3.12+ y [uv](https://docs.astral.sh/uv/). Ejecuta los comandos en una carpeta nueva. Usa un clon de Git, no un ZIP.

```sh
git clone https://github.com/Miron2280/cortex.git
cd cortex
uv sync --locked
uv run --locked python dev.py --project cortex-demo index . HEAD
uv run --locked python dev.py --project cortex-demo doctor
uv run --locked python dev.py --project cortex-demo context next_action --budget 4000
```

Busca `workspace.state = matches` en la respuesta de `doctor`. Es normal ver `model_called = false`. Para las referencias semánticas de TypeScript, instala Node.js y ejecuta `npm ci --ignore-scripts`.

<a name="mcp"></a>

## Conecta un cliente · MCP

Elige un comando. **No instala nada**, solo muestra la configuración. Revisa y ejecuta la línea `install` y después `check`. Otros clientes MCP con stdio pueden usar `configuration`. Solo la integración opcional de Hermes ofrece hooks automáticos.

```sh
uv run --locked python dev.py connect claude
uv run --locked python dev.py connect codex
uv run --locked python dev.py connect hermes
```

## Mapa de código

```mermaid
flowchart LR
    G["Commit de Git"] --> I["Índice local"] --> C["Contexto de código"]
    T["Diario de tareas"] --> H["Relevo"]
    C --> A["CLI / MCP"]
    H --> A
```

[Explorar el grafo interactivo](../architecture.md#atlas) · [Mapa de código](../../cortex/README.md) · [API](../../dev.py)

<details>
<summary><strong>¿Dónde se define?</strong></summary>

Pide un resumen de contexto con un límite de tamaño y abre solo las líneas que necesites.

`context → inspect_file` · [brief.py](../../cortex/index/brief.py)

</details>

<details>
<summary><strong>¿Qué podría romperse?</strong></summary>

Busca llamadas y referencias en Python, TypeScript y TSX. Son pistas, no pruebas de lo que ocurre en tiempo de ejecución.

`impact → workbench map` · [graph.py](../../cortex/index/graph.py)

</details>

<details>
<summary><strong>¿Dónde se quedó el agente anterior?</strong></summary>

Consulta decisiones, requisitos pendientes y comprobaciones. Verifica el commit antes de continuar.

`task_status → workbench handover` · [handoff.py](../../cortex/workflow/handoff.py)

</details>

<details>
<summary><strong>Cortex Beacon 2280 · Seguir llamadas</strong></summary>

Sigue las dos llamadas que parten de `beacon_2280`. ¿De quién es el perfil al final de la cadena? Basta con leer el ejemplo, sin ejecutarlo.

```sh
uv run --locked python dev.py --project cortex-demo impact beacon_2280 --direction outgoing
uv run --locked python dev.py --project cortex-demo impact follow_signal --direction outgoing
uv run --locked python dev.py --project cortex-demo inspect examples/beacon.py --start 4 --count 2
```

[Ejemplo: examples/beacon.py](../../examples/beacon.py)

</details>

## Datos y límites

SQLite guarda el código sin cifrar. Indexa solo repositorios de confianza. El cliente puede enviar fragmentos a su modelo. Usa bases separadas para distintos niveles de confianza. Menos lecturas no garantizan una factura menor.

[Seguridad](../../.github/SECURITY.md) · [Pruebas](../../.github/CONTRIBUTING.md) · [Licencia y uso](../publication.md) · [Changelog](../../CHANGELOG.md)

---

Autor: [Miron2280](https://github.com/Miron2280) · [CITATION.cff](../../CITATION.cff) · [llms.txt](../../llms.txt)
