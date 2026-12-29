[English](README.md) · [Русский](README.ru.md) · [简体中文](README.zh-CN.md) · [Español](README.es.md) · **日本語** · [Deutsch](README.de.md) · [Português (BR)](README.pt-BR.md) · [Français](README.fr.md)

# Cortex

**コーディングエージェントのためのローカルなプロジェクト記憶**

別のエージェントに作業を引き継ぐとき、会話をすべて読み直す必要はありません。Cortex は Git のコミットに索引を付け、コードの参照関係をたどり、判断の理由や失敗した試み、未確認の項目を記録します。CLI と MCP の両方に対応し、索引の作成にモデルの API キーは不要です。

[ガイド](GUIDE.md) · [セキュリティ](SECURITY.md) · [テスト](CONTRIBUTING.md) · [MCP](GUIDE.md#connect) · [CLI](GUIDE.md#cli) · [CITATION.cff](CITATION.cff)

## どんな質問ができる？

| | CLI / MCP |
| :--- | :--- |
| **定義はどこにある？** | `context` → `inspect_file` · まず分量を制限したコンテキストを取得し、必要な行だけを読みます。 |
| **変更の影響はどこに及ぶ？** | `impact` → `workbench map` · Python、TypeScript、TSX の呼び出し元と参照を調べます。静的解析の結果は候補であり、実行時の動作を保証しません。 |
| **前のエージェントはどこまで進めた？** | `task_status` → `workbench handover` · 決定事項、未完了の要件、検証結果を確認します。再開前にコミットを照合してください。 |

## Cortex 自身のコードで試す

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

### Cortex Beacon 2280

`beacon_2280` から関数呼び出しを二つたどると、誰のプロフィールに着くでしょうか。サンプルは実行せずに読めます。

```sh
uv run --locked python dev.py --project cortex-demo impact beacon_2280 --direction outgoing
uv run --locked python dev.py --project cortex-demo impact follow_signal --direction outgoing
uv run --locked python dev.py --project cortex-demo inspect examples/beacon.py --start 4 --count 2
```

[サンプル: examples/beacon.py](examples/beacon.py)

## クライアントを接続する

いずれか一つを選びます。コマンドは設定を表示するだけで、**インストールは行いません**。出力の `install` を確認して実行し、続いて `check` を実行します。ほかの stdio 対応 MCP クライアントには `configuration` を使えます。自動フックはオプションの Hermes 連携専用です。

```sh
uv run --locked python dev.py connect claude
uv run --locked python dev.py connect codex
uv run --locked python dev.py connect hermes
```

## データと制約

SQLite はソースコードを暗号化せず保存します。信頼できるリポジトリだけを対象にしてください。クライアントがコードの一部をモデルに送信することがあります。信頼範囲ごとにデータベースを分けてください。読み取り回数が減っても、料金が下がるとは限りません。

<details>
<summary>ロシア語の詳細資料</summary>

[GUIDE-RU](GUIDE-RU.md) · [CLIENTS](CLIENTS.md) · [CONTEXT](CONTEXT.md) · [CONTINUITY](CONTINUITY.md) · [TASKS](TASKS.md) · [INSIGHTS](INSIGHTS.md) · [CONTROL](CONTROL.md) · [DESKTOP](DESKTOP.md) · [SERVER](SERVER.md) · [WORKBENCH](WORKBENCH.md) · [PROCESS](PROCESS.md) · [GREENFIELD](GREENFIELD.md)

</details>

---

作者: [Miron2280](https://github.com/Miron2280) · [ライセンスと利用](PUBLIC.md) · [llms.txt](llms.txt) · [Changelog](CHANGELOG.md)
