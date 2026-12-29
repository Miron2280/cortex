[English](README.md) · [Русский](README.ru.md) · [简体中文](README.zh-CN.md) · **Español** · [日本語](README.ja.md) · [Deutsch](README.de.md) · [Português (BR)](README.pt-BR.md) · [Français](README.fr.md)

# Cortex

**Memoria local de proyectos para agentes de programación**

Un segundo agente puede retomar una tarea sin releer toda la conversación. Cortex indexa un commit de Git, rastrea referencias y guarda las decisiones, los intentos fallidos y las comprobaciones pendientes. Funciona por línea de comandos o mediante MCP. El índice no requiere una clave de modelo.

[Guía](GUIDE.md) · [Seguridad](SECURITY.md) · [Pruebas](CONTRIBUTING.md) · [MCP](GUIDE.md#connect) · [CLI](GUIDE.md#cli) · [CITATION.cff](CITATION.cff)

## ¿Qué puedo preguntar?

| | CLI / MCP |
| :--- | :--- |
| **¿Dónde se define?** | `context` → `inspect_file` · Pide un resumen de contexto con un límite de tamaño y abre solo las líneas que necesites. |
| **¿Qué podría romperse?** | `impact` → `workbench map` · Busca llamadas y referencias en Python, TypeScript y TSX. Son pistas, no pruebas de lo que ocurre en tiempo de ejecución. |
| **¿Dónde se quedó el agente anterior?** | `task_status` → `workbench handover` · Consulta decisiones, requisitos pendientes y comprobaciones. Verifica el commit antes de continuar. |

## Prueba Cortex en su propio código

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

### Cortex Beacon 2280

Sigue las dos llamadas que parten de `beacon_2280`. ¿De quién es el perfil al final de la cadena? Basta con leer el ejemplo, sin ejecutarlo.

```sh
uv run --locked python dev.py --project cortex-demo impact beacon_2280 --direction outgoing
uv run --locked python dev.py --project cortex-demo impact follow_signal --direction outgoing
uv run --locked python dev.py --project cortex-demo inspect examples/beacon.py --start 4 --count 2
```

[Ejemplo: examples/beacon.py](examples/beacon.py)

## Conecta un cliente

Elige un comando. **No instala nada**, solo muestra la configuración. Revisa y ejecuta la línea `install` y después `check`. Otros clientes MCP con stdio pueden usar `configuration`. Solo la integración opcional de Hermes ofrece hooks automáticos.

```sh
uv run --locked python dev.py connect claude
uv run --locked python dev.py connect codex
uv run --locked python dev.py connect hermes
```

## Datos y límites

SQLite guarda el código sin cifrar. Indexa solo repositorios de confianza. El cliente puede enviar fragmentos a su modelo. Usa bases separadas para distintos niveles de confianza. Menos lecturas no garantizan una factura menor.

<details>
<summary>Referencias en ruso</summary>

[GUIDE-RU](GUIDE-RU.md) · [CLIENTS](CLIENTS.md) · [CONTEXT](CONTEXT.md) · [CONTINUITY](CONTINUITY.md) · [TASKS](TASKS.md) · [INSIGHTS](INSIGHTS.md) · [CONTROL](CONTROL.md) · [DESKTOP](DESKTOP.md) · [SERVER](SERVER.md) · [WORKBENCH](WORKBENCH.md) · [PROCESS](PROCESS.md) · [GREENFIELD](GREENFIELD.md)

</details>

---

Autor: [Miron2280](https://github.com/Miron2280) · [Licencia y uso](PUBLIC.md) · [llms.txt](llms.txt) · [Changelog](CHANGELOG.md)
