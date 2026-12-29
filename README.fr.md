[English](README.md) · [Русский](README.ru.md) · [简体中文](README.zh-CN.md) · [Español](README.es.md) · [日本語](README.ja.md) · [Deutsch](README.de.md) · [Português (BR)](README.pt-BR.md) · **Français**

# Cortex

**Mémoire locale de projet pour les agents de programmation**

Un autre agent peut reprendre une tâche sans relire toute la conversation. Cortex indexe un commit Git, suit les références du code et conserve les décisions, les essais infructueux et les vérifications en attente. Utilisez la ligne de commande ou un client MCP. Aucun accès à un modèle n’est nécessaire pour créer l’index.

[Guide](GUIDE.md) · [Sécurité](SECURITY.md) · [Tests](CONTRIBUTING.md) · [MCP](GUIDE.md#connect) · [CLI](GUIDE.md#cli) · [CITATION.cff](CITATION.cff)

## Que puis-je demander ?

| | CLI / MCP |
| :--- | :--- |
| **Où est la définition ?** | `context` → `inspect_file` · Demandez un contexte de taille limitée, puis consultez uniquement les lignes utiles. |
| **Qu’est-ce qui risque de casser ?** | `impact` → `workbench map` · Repérez les appels et les références en Python, TypeScript et TSX. Ce sont des pistes, pas des preuves du comportement à l’exécution. |
| **Où en était l’agent précédent ?** | `task_status` → `workbench handover` · Consultez les décisions, les exigences en attente et les vérifications. Vérifiez le commit avant de reprendre. |

## Essayer Cortex sur son propre code

Il vous faut Git, Python 3.12+ et [uv](https://docs.astral.sh/uv/). Exécutez ces commandes dans un nouveau dossier. Utilisez un clone Git, pas une archive ZIP.

```sh
git clone https://github.com/Miron2280/cortex.git
cd cortex
uv sync --locked
uv run --locked python dev.py --project cortex-demo index . HEAD
uv run --locked python dev.py --project cortex-demo doctor
uv run --locked python dev.py --project cortex-demo context next_action --budget 4000
```

Dans la sortie de `doctor`, cherchez `workspace.state = matches`. La valeur `model_called = false` est normale. Pour les références sémantiques TypeScript, installez Node.js et lancez `npm ci --ignore-scripts`.

### Cortex Beacon 2280

Suivez les deux appels à partir de `beacon_2280`. À qui appartient le profil au bout du chemin ? Il suffit de lire l’exemple, sans l’exécuter.

```sh
uv run --locked python dev.py --project cortex-demo impact beacon_2280 --direction outgoing
uv run --locked python dev.py --project cortex-demo impact follow_signal --direction outgoing
uv run --locked python dev.py --project cortex-demo inspect examples/beacon.py --start 4 --count 2
```

[Exemple: examples/beacon.py](examples/beacon.py)

## Connecter un client

Choisissez une commande. Elle affiche la configuration et **n’installe rien**. Vérifiez puis lancez la ligne `install`, puis `check`. Les autres clients MCP sur stdio peuvent utiliser `configuration`. Seule l’intégration facultative de Hermes fournit les hooks automatiques.

```sh
uv run --locked python dev.py connect claude
uv run --locked python dev.py connect codex
uv run --locked python dev.py connect hermes
```

## Données et limites

SQLite enregistre le code sans chiffrement. N’indexez que les dépôts de confiance. Un client peut transmettre des extraits à son modèle. Utilisez des bases séparées pour des niveaux de confiance différents. Moins de lectures ne garantit pas une facture plus basse.

<details>
<summary>Documentation complémentaire en russe</summary>

[GUIDE-RU](GUIDE-RU.md) · [CLIENTS](CLIENTS.md) · [CONTEXT](CONTEXT.md) · [CONTINUITY](CONTINUITY.md) · [TASKS](TASKS.md) · [INSIGHTS](INSIGHTS.md) · [CONTROL](CONTROL.md) · [DESKTOP](DESKTOP.md) · [SERVER](SERVER.md) · [WORKBENCH](WORKBENCH.md) · [PROCESS](PROCESS.md) · [GREENFIELD](GREENFIELD.md)

</details>

---

Auteur: [Miron2280](https://github.com/Miron2280) · [Licence et utilisation](PUBLIC.md) · [llms.txt](llms.txt) · [Changelog](CHANGELOG.md)
