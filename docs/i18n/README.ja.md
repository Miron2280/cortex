<p align="center"><a href="../../README.md">English</a> · <a href="README.ru.md">Русский</a> · <a href="README.zh-CN.md">简体中文</a> · <a href="README.es.md">Español</a> · <strong>日本語</strong> · <a href="README.de.md">Deutsch</a> · <a href="README.pt-BR.md">Português (BR)</a> · <a href="README.fr.md">Français</a></p>

<p align="center"><img src="../assets/cortex.svg" width="896" alt="Cortex · コーディングエージェントのためのローカルなプロジェクト記憶"></p>

<p align="center"><strong>コーディングエージェントのためのローカルなプロジェクト記憶</strong></p>

<p align="center">
  <a href="#quick-start"><img height="40" alt="クイックスタート" src="../assets/ja/start.svg"></a>
  <a href="#mcp"><img height="40" alt="MCP に接続" src="../assets/ja/connect.svg"></a>
  <a href="../architecture.md"><img height="40" alt="コードマップ" src="../assets/ja/map.svg"></a>
</p>

<p align="center">
  <a href="https://github.com/Miron2280/cortex/actions/workflows/check.yml"><img src="https://github.com/Miron2280/cortex/actions/workflows/check.yml/badge.svg?branch=main" alt="チェック: Windows + Linux"></a>
  · <a href="../guide.md">ガイド</a> · <a href="../README.md">Docs</a> · <a href="../../examples/beacon.py">Beacon 2280</a> · <a href="https://github.com/Miron2280/cortex/issues">Issues</a>
</p>

Cortex は Git のコミット、コードの参照、未確認の項目を記録します。会話をすべて読み直さずに作業を引き継げます。索引はローカルで作成でき、モデルの API キーは不要です。

<a name="quick-start"></a>

## クイックスタート

Git、Python 3.12 以上、[uv](https://docs.astral.sh/uv/) が必要です。新しいディレクトリで次のコマンドを実行します。ZIP ではなく Git でクローンしてください。

```sh
git clone https://github.com/Miron2280/cortex.git
cd cortex
uv sync --locked
uv run --locked python dev.py --project cortex-demo index . HEAD
uv run --locked python dev.py --project cortex-demo doctor
uv run --locked python dev.py --project cortex-demo context next_action --budget 4000
```

`doctor` の出力で `workspace.state = matches` を確認します。`model_called = false` は正常です。TypeScript の意味解析には Node.js をインストールし、`npm ci --ignore-scripts` を実行してください。

<a name="mcp"></a>

## クライアントを接続する · MCP

いずれか一つを選びます。コマンドは設定を表示するだけで、**インストールは行いません**。出力の `install` を確認して実行し、続いて `check` を実行します。ほかの stdio 対応 MCP クライアントには `configuration` を使えます。自動フックはオプションの Hermes 連携専用です。

```sh
uv run --locked python dev.py connect claude
uv run --locked python dev.py connect codex
uv run --locked python dev.py connect hermes
```

## コードマップ

```mermaid
flowchart LR
    G["Git コミット"] --> I["ローカル索引"] --> C["コードの文脈"]
    T["タスク記録"] --> H["引き継ぎ"]
    C --> A["CLI / MCP"]
    H --> A
```

[グラフを操作する](../architecture.md#atlas) · [コードマップ](../../cortex/README.md) · [API](../../dev.py)

<details>
<summary><strong>定義はどこにある？</strong></summary>

まず分量を制限したコンテキストを取得し、必要な行だけを読みます。

`context → inspect_file` · [brief.py](../../cortex/index/brief.py)

</details>

<details>
<summary><strong>変更の影響はどこに及ぶ？</strong></summary>

Python、TypeScript、TSX の呼び出し元と参照を調べます。静的解析の結果は候補であり、実行時の動作を保証しません。

`impact → workbench map` · [graph.py](../../cortex/index/graph.py)

</details>

<details>
<summary><strong>前のエージェントはどこまで進めた？</strong></summary>

決定事項、未完了の要件、検証結果を確認します。再開前にコミットを照合してください。

`task_status → workbench handover` · [handoff.py](../../cortex/workflow/handoff.py)

</details>

<details>
<summary><strong>Cortex Beacon 2280 · 呼び出しを追う</strong></summary>

`beacon_2280` から関数呼び出しを二つたどると、誰のプロフィールに着くでしょうか。サンプルは実行せずに読めます。

```sh
uv run --locked python dev.py --project cortex-demo impact beacon_2280 --direction outgoing
uv run --locked python dev.py --project cortex-demo impact follow_signal --direction outgoing
uv run --locked python dev.py --project cortex-demo inspect examples/beacon.py --start 4 --count 2
```

[サンプル: examples/beacon.py](../../examples/beacon.py)

</details>

## データと制約

SQLite はソースコードを暗号化せず保存します。信頼できるリポジトリだけを対象にしてください。クライアントがコードの一部をモデルに送信することがあります。信頼範囲ごとにデータベースを分けてください。読み取り回数が減っても、料金が下がるとは限りません。

[セキュリティ](../../.github/SECURITY.md) · [テスト](../../.github/CONTRIBUTING.md) · [ライセンスと利用](../publication.md) · [Changelog](../../CHANGELOG.md)

---

作者: [Miron2280](https://github.com/Miron2280) · [CITATION.cff](../../CITATION.cff) · [llms.txt](../../llms.txt)
