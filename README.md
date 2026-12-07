# Exhibit

一个**只读的仓库审查 agent**：给一个仓库或一段 diff，产出一份 Markdown 报告，外加一份**可被程序校验**的 findings 清单，用于 CI 门禁。

不聊天、不改文件、不需要宿主 agent——它是一个能直接挂在流水线里的独立命令。

## 它和现有 agent 的区别

现有交互式编码 agent 也能审查代码。它们的循环在宿主手里，所以你没法对一次审查施加硬约束。这里能：

| 能力 | 做法 |
|---|---|
| **零 token 短路** | git 审查先探测 diff；没有可审的变更就直接产出报告，**不调用模型** |
| **引用校验** | 报告里的每条 finding 都会核对 `文件:行号` 是否真实存在，**不存在的直接丢弃** |
| **CI 门禁** | `--fail-on high` 在存在高严重度问题时返回退出码 2 |
| **成本上限** | 迭代轮数 + token 预算（由框架的预算中间件强制执行） |
| **增量复审** | 记住上次的文件快照，只提示变更文件；`review_git` 明确不复用 |
| **质量可量化** | `evals/` 用人工标注的缺陷集算召回/精确率，标注过期会让测试失败 |

## 安装

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## 用法

```powershell
# 整仓审查，报告写文件，问题打到 stderr
.\.venv\Scripts\python.exe -m agent.cli --task review_repo --repo-path . > report.md

# 审查未提交改动，并在有高严重度问题时让 CI 变红
.\.venv\Scripts\python.exe -m agent.cli --task review_git --repo-path . --fail-on high

# 审查某个 commit range，同时导出 findings JSON
.\.venv\Scripts\python.exe -m agent.cli --task review_git --commit-range HEAD~3..HEAD `
  --json findings.json --fail-on medium
```

参数：

| 参数 | 说明 |
|---|---|
| `--task` | `arch_overview`、`arch_audit`、`review_repo`（默认）、`review_git` |
| `--repo-path` | 目标仓库，默认当前目录 |
| `--commit-range` / `--branch` | `review_git` 的审查范围 |
| `--model` | 覆盖 `EXHIBIT_MODEL` |
| `--json PATH` | 把 findings 写成 JSON |
| `--fail-on {low,medium,high}` | 存在该级别或更高的问题时返回 2 |

**输出约定**：stdout 只有报告（可重定向），进度和诊断走 stderr。

**退出码**：`0` 正常；`1` 出错（没拿到报告）；`2` 门禁未通过。

## TUI 审查控制台

```powershell
.\Exhibit.ps1            # 审查当前目录
.\Exhibit.ps1 <目录>     # 审查指定仓库
```

控制台只做审查，不聊天、不改文件：

| 输入 | 作用 |
|---|---|
| `arch` / `audit` / `repo` / `git` | 运行对应审查 |
| `/quit` | 退出 |
| `↑↓` / `Tab` | 选择与补全 |
| `Ctrl+T` | 展开运行轨迹 |
| `Ctrl+C` | 退出并终止后端进程 |

报告和 findings 摘要进入对话流，形如「问题：2 高 · 1 中 · 0 低 · 丢弃 1 条无效引用」。
后端由 TUI 以 `--protocol` 模式启动，一次进程服务多次审查。

## findings 格式

报告的末尾有一个 `json` 代码块：

```json
{"findings": [
  {"severity": "high", "file": "src/app.py", "line": 12, "message": "一句话说明"}
]}
```

`severity` 是 `high` / `medium` / `low`。每条都会被校验：文件必须在仓库内且存在，行号不能越界；否则该条被丢弃并在 stderr 提示。

## 配置

全部通过环境变量（或仓库根目录的 `.env`，真实环境变量优先）：

| 变量 | 作用 |
|---|---|
| `EXHIBIT_API_KEY` / `OPENROUTER_API_KEY` | 凭据，二选一 |
| `EXHIBIT_BASE_URL` / `EXHIBIT_PROVIDER` / `EXHIBIT_MODEL` | 端点、供应商、模型 |
| `EXHIBIT_MAX_ITERS` | 推理轮数上限（默认 40） |
| `EXHIBIT_MAX_TOTAL_TOKENS` | 单次运行的 token 预算（默认 200000） |
| `EXHIBIT_MAX_OUTPUT_TOKENS` | 单次输出上限（默认 16000） |
| `EXHIBIT_TIMEOUT` | 单次请求超时（默认 600s） |
| `EXHIBIT_EXPLORE_MODEL` | 开启两阶段：便宜模型先取证 |
| `EXHIBIT_PROMPT_DIR` | 换一整套提示词 |
| `EXHIBIT_CONFIG_DIR` | 复审快照目录（默认 `%APPDATA%\Exhibit`） |

内置供应商（`openai` / `deepseek` / `qwen` / `openrouter`）必须使用 HTTPS 且不能指向本机或私网；只有显式 `EXHIBIT_PROVIDER=custom` 时允许 loopback。

## 开发

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m evals.run          # 只评分已有报告，不打模型
```

## 限制（有意为之）

- **只读**：没有任何写文件的工具，审查前后 `git status` 逐字节一致。
- **不聊天**：没有多轮会话，一次调用一次审查。
- **不自动修复**：只给位置、影响和建议，不改代码。
- 报告质量取决于所选模型；`evals/` 是衡量它、而不是保证它的手段。
