<p align="center"><a href="../../README.md">English</a> · <a href="README.ru.md">Русский</a> · <a href="README.zh-CN.md">简体中文</a> · <a href="README.es.md">Español</a> · <a href="README.ja.md">日本語</a> · <a href="README.de.md">Deutsch</a> · <a href="README.pt-BR.md">Português (BR)</a> · <strong>Français</strong></p>

<p align="center"><img src="../assets/cortex.svg" width="896" alt="Cortex · Mémoire locale de projet pour les agents de programmation"></p>

<p align="center"><strong>Mémoire locale de projet pour les agents de programmation</strong></p>

<p align="center">
  <a href="#quick-start"><img height="40" alt="Démarrage" src="../assets/fr/start.svg"></a>
  <a href="#mcp"><img height="40" alt="Connexion MCP" src="../assets/fr/connect.svg"></a>
  <a href="../architecture.md"><img height="40" alt="Carte du code" src="../assets/fr/map.svg"></a>
</p>

<p align="center">
  <a href="https://github.com/Miron2280/cortex/actions/workflows/check.yml"><img src="https://github.com/Miron2280/cortex/actions/workflows/check.yml/badge.svg?branch=main" alt="Tests: Windows + Linux"></a>
  · <a href="../guide.md">Guide</a> · <a href="../README.md">Docs</a> · <a href="../../examples/beacon.py">Beacon 2280</a> · <a href="https://github.com/Miron2280/cortex/issues">Issues</a>
</p>

Cortex suit les commits Git, les références et les vérifications en attente. Un autre agent peut reprendre le travail sans relire toute la conversation. L’index est créé en local, sans clé de modèle.

<a name="quick-start"></a>

## Démarrage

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

<a name="mcp"></a>

## Connecter un client · MCP

Choisissez une commande. Elle affiche la configuration et **n’installe rien**. Vérifiez puis lancez la ligne `install`, puis `check`. Les autres clients MCP sur stdio peuvent utiliser `configuration`. Seule l’intégration facultative de Hermes fournit les hooks automatiques.

```sh
uv run --locked python dev.py connect claude
uv run --locked python dev.py connect codex
uv run --locked python dev.py connect hermes
```

## Carte du code

```mermaid
flowchart LR
    G["Commit Git"] --> I["Index local"] --> C["Contexte du code"]
    T["Journal de tâche"] --> H["Relais"]
    C --> A["CLI / MCP"]
    H --> A
```

[Explorer le graphe interactif](../architecture.md#atlas) · [Carte du code](../../cortex/README.md) · [API](../../dev.py)

<details>
<summary><strong>Où est la définition ?</strong></summary>

Demandez un contexte de taille limitée, puis consultez uniquement les lignes utiles.

`context → inspect_file` · [brief.py](../../cortex/index/brief.py)

</details>

<details>
<summary><strong>Qu’est-ce qui risque de casser ?</strong></summary>

Repérez les appels et les références en Python, TypeScript et TSX. Ce sont des pistes, pas des preuves du comportement à l’exécution.

`impact → workbench map` · [graph.py](../../cortex/index/graph.py)

</details>

<details>
<summary><strong>Où en était l’agent précédent ?</strong></summary>

Consultez les décisions, les exigences en attente et les vérifications. Vérifiez le commit avant de reprendre.

`task_status → workbench handover` · [handoff.py](../../cortex/workflow/handoff.py)

</details>

<details>
<summary><strong>Cortex Beacon 2280 · Suivre les appels</strong></summary>

Suivez les deux appels à partir de `beacon_2280`. À qui appartient le profil au bout du chemin ? Il suffit de lire l’exemple, sans l’exécuter.

```sh
uv run --locked python dev.py --project cortex-demo impact beacon_2280 --direction outgoing
uv run --locked python dev.py --project cortex-demo impact follow_signal --direction outgoing
uv run --locked python dev.py --project cortex-demo inspect examples/beacon.py --start 4 --count 2
```

[Exemple: examples/beacon.py](../../examples/beacon.py)

</details>

## Données et limites

SQLite enregistre le code sans chiffrement. N’indexez que les dépôts de confiance. Un client peut transmettre des extraits à son modèle. Utilisez des bases séparées pour des niveaux de confiance différents. Moins de lectures ne garantit pas une facture plus basse.

[Sécurité](../../.github/SECURITY.md) · [Tests](../../.github/CONTRIBUTING.md) · [Licence et utilisation](../publication.md) · [Changelog](../../CHANGELOG.md)

---

Auteur: [Miron2280](https://github.com/Miron2280) · [CITATION.cff](../../CITATION.cff) · [llms.txt](../../llms.txt)
