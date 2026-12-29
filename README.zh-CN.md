[English](README.md) · [Русский](README.ru.md) · **简体中文** · [Español](README.es.md) · [日本語](README.ja.md) · [Deutsch](README.de.md) · [Português (BR)](README.pt-BR.md) · [Français](README.fr.md)

# Cortex

**面向编程智能体的本地项目记忆**

换一个智能体接手任务，不必重读整段对话。Cortex 按 Git 提交建立索引，追踪代码引用，并记录决策、失败的尝试和待完成的验证。既可以使用命令行，也可以连接 MCP 客户端。建立索引无需模型密钥。

[指南](GUIDE.md) · [安全](SECURITY.md) · [测试](CONTRIBUTING.md) · [MCP](GUIDE.md#connect) · [CLI](GUIDE.md#cli) · [CITATION.cff](CITATION.cff)

## 可以问什么？

| | CLI / MCP |
| :--- | :--- |
| **在哪里定义？** | `context` → `inspect_file` · 先获取长度受限的任务上下文，再查看需要的几行代码。 |
| **修改可能影响哪里？** | `impact` → `workbench map` · 查找 Python、TypeScript 和 TSX 中的调用方和引用。静态分析给出的是线索，不能证明实际运行时发生了调用。 |
| **上个智能体做到了哪一步？** | `task_status` → `workbench handover` · 查看决策、未完成的需求和验证记录。继续前先核对提交版本。 |

## 用 Cortex 自身试一试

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

### Cortex Beacon 2280

从 `beacon_2280` 出发，沿着两次函数调用走到终点。你找到了谁的主页？读代码即可，不必执行。

```sh
uv run --locked python dev.py --project cortex-demo impact beacon_2280 --direction outgoing
uv run --locked python dev.py --project cortex-demo impact follow_signal --direction outgoing
uv run --locked python dev.py --project cortex-demo inspect examples/beacon.py --start 4 --count 2
```

[示例: examples/beacon.py](examples/beacon.py)

## 连接客户端

任选一条命令。它只输出配置，**不会执行安装**。检查并执行返回的 `install`，然后执行 `check`。其他支持 stdio 的 MCP 客户端可以使用 `configuration`。只有可选的 Hermes 集成提供自动钩子。

```sh
uv run --locked python dev.py connect claude
uv run --locked python dev.py connect codex
uv run --locked python dev.py connect hermes
```

## 数据与限制

SQLite 以明文保存源代码。只索引受信任的仓库。客户端可能将代码片段发送给所用模型。不同信任域应使用独立的数据库。读取次数减少不代表费用一定降低。

<details>
<summary>俄语参考文档</summary>

[GUIDE-RU](GUIDE-RU.md) · [CLIENTS](CLIENTS.md) · [CONTEXT](CONTEXT.md) · [CONTINUITY](CONTINUITY.md) · [TASKS](TASKS.md) · [INSIGHTS](INSIGHTS.md) · [CONTROL](CONTROL.md) · [DESKTOP](DESKTOP.md) · [SERVER](SERVER.md) · [WORKBENCH](WORKBENCH.md) · [PROCESS](PROCESS.md) · [GREENFIELD](GREENFIELD.md)

</details>

---

作者: [Miron2280](https://github.com/Miron2280) · [许可与使用](PUBLIC.md) · [llms.txt](llms.txt) · [Changelog](CHANGELOG.md)
