<p align="center"><a href="../../README.md">English</a> · <a href="README.ru.md">Русский</a> · <strong>简体中文</strong> · <a href="README.es.md">Español</a> · <a href="README.ja.md">日本語</a> · <a href="README.de.md">Deutsch</a> · <a href="README.pt-BR.md">Português (BR)</a> · <a href="README.fr.md">Français</a></p>

<p align="center"><img src="../assets/cortex.svg" width="896" alt="Cortex · 面向编程智能体的本地项目记忆"></p>

<p align="center"><strong>面向编程智能体的本地项目记忆</strong></p>

<p align="center">
  <a href="#quick-start"><img height="40" alt="快速上手" src="../assets/zh-CN/start.svg"></a>
  <a href="#mcp"><img height="40" alt="连接 MCP" src="../assets/zh-CN/connect.svg"></a>
  <a href="../architecture.md"><img height="40" alt="代码地图" src="../assets/zh-CN/map.svg"></a>
</p>

<p align="center">
  <a href="https://github.com/Miron2280/cortex/actions/workflows/check.yml"><img src="https://github.com/Miron2280/cortex/actions/workflows/check.yml/badge.svg?branch=main" alt="检查: Windows + Linux"></a>
  · <a href="../guide.md">指南</a> · <a href="../README.md">Docs</a> · <a href="../../examples/beacon.py">Beacon 2280</a> · <a href="https://github.com/Miron2280/cortex/issues">Issues</a>
</p>

Cortex 记录 Git 提交、代码引用和待验证的事项。新智能体无需重读整段对话即可接手。索引在本地建立，无需模型密钥。

<a name="quick-start"></a>

## 快速上手

需要 Git、Python 3.12+ 和 [uv](https://docs.astral.sh/uv/)。请在新目录里运行以下命令。使用 Git 克隆，不要下载 ZIP。

```sh
git clone https://github.com/Miron2280/cortex.git
cd cortex
uv sync --locked
uv run --locked python dev.py --project cortex-demo index . HEAD
uv run --locked python dev.py --project cortex-demo doctor
uv run --locked python dev.py --project cortex-demo context next_action --budget 4000
```

在 `doctor` 输出中查找 `workspace.state = matches`。`model_called = false` 是正常结果。若要分析 TypeScript 语义引用，请先安装 Node.js，然后运行 `npm ci --ignore-scripts`。

<a name="mcp"></a>

## 连接客户端 · MCP

任选一条命令。它只输出配置，**不会执行安装**。检查并执行返回的 `install`，然后执行 `check`。其他支持 stdio 的 MCP 客户端可以使用 `configuration`。只有可选的 Hermes 集成提供自动钩子。

```sh
uv run --locked python dev.py connect claude
uv run --locked python dev.py connect codex
uv run --locked python dev.py connect hermes
```

## 代码地图

```mermaid
flowchart LR
    G["Git 提交"] --> I["本地索引"] --> C["代码上下文"]
    T["任务日志"] --> H["任务交接"]
    C --> A["CLI / MCP"]
    H --> A
```

[查看交互式图谱](../architecture.md#atlas) · [代码地图](../../cortex/README.md) · [API](../../dev.py)

<details>
<summary><strong>在哪里定义？</strong></summary>

先获取长度受限的任务上下文，再查看需要的几行代码。

`context → inspect_file` · [brief.py](../../cortex/index/brief.py)

</details>

<details>
<summary><strong>修改可能影响哪里？</strong></summary>

查找 Python、TypeScript 和 TSX 中的调用方和引用。静态分析给出的是线索，不能证明实际运行时发生了调用。

`impact → workbench map` · [graph.py](../../cortex/index/graph.py)

</details>

<details>
<summary><strong>上个智能体做到了哪一步？</strong></summary>

查看决策、未完成的需求和验证记录。继续前先核对提交版本。

`task_status → workbench handover` · [handoff.py](../../cortex/workflow/handoff.py)

</details>

<details>
<summary><strong>Cortex Beacon 2280 · 跟踪调用</strong></summary>

从 `beacon_2280` 出发，沿着两次函数调用走到终点。你找到了谁的主页？读代码即可，不必执行。

```sh
uv run --locked python dev.py --project cortex-demo impact beacon_2280 --direction outgoing
uv run --locked python dev.py --project cortex-demo impact follow_signal --direction outgoing
uv run --locked python dev.py --project cortex-demo inspect examples/beacon.py --start 4 --count 2
```

[示例: examples/beacon.py](../../examples/beacon.py)

</details>

## 数据与限制

SQLite 以明文保存源代码。只索引受信任的仓库。客户端可能将代码片段发送给所用模型。不同信任域应使用独立的数据库。读取次数减少不代表费用一定降低。

[安全](../../.github/SECURITY.md) · [测试](../../.github/CONTRIBUTING.md) · [许可与使用](../publication.md) · [Changelog](../../CHANGELOG.md)

---

作者: [Miron2280](https://github.com/Miron2280) · [CITATION.cff](../../CITATION.cff) · [llms.txt](../../llms.txt)
