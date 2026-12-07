# 代码阅读指南

Exhibit 是一个**只读的仓库审查 agent**。Python 负责审查，React-Ink 负责一个只做审查的终端控制台，两者通过 stdio JSON 行通信。

代码总量约 2,300 行（Python）+ 1,100 行（TypeScript），一小时内可以读完。

## 目录

```
agent/
  app.py            入口：转发到 cli.main
  cli.py            参数、输出通道、退出码；--protocol 交给 serve
  serve.py          TUI 使用的 JSON 行协议（review in，事件 out）
  review.py         审查流程：预检 → 模型 → findings → 快照
  agent.py          构建 ReAct agent（模型、工具、预算中间件）
  streaming.py      把 agent 事件变成文本与工具进度
  sandbox.py        唯一接触路径与子进程的地方
  errors.py         结构化工具失败
  tools/fs.py       list_dir / read_file / grep_files
  tools/git.py      git_status / git_diff / git_log / git_branch_diff
  config.py         环境变量、.env、缓存目录
  providers.py      供应商表与端点校验
  prompt_loader.py  提示词加载与渲染，TASKS
  prompts/          四类任务 + 报告规则 + 取证 + 用户提示
tui/
  src/bridge.ts     启动后端、写请求、读事件
  src/commands.ts   任务语法与补全
  src/components/App.tsx  控制台唯一的状态机
evals/              报告质量评测（标注缺陷 + 召回/精确率）
tests/              pytest
```

## 一次审查

```mermaid
flowchart TB
    A[cli.main] --> B[review.run_task]
    B --> C{review_git 且有 diff?}
    C -->|空| D[确定性报告，不调模型]
    C -->|有| E[review.run_review]
    E --> F[agent.build_agent]
    F --> G[streaming.run_agent]
    G --> H[reexamine: 解析 findings]
    H --> I[验证 file:line]
    I --> J[输出报告 + findings]
```

要点：**能在代码里判定的，都在模型之前判定**。空 diff、路径边界、引用是否真实存在，都不花 token。

## 两条入口

| 入口 | 代码 | 输出 |
|---|---|---|
| CLI | `python -m agent.cli --task review_repo` | stdout = 报告，stderr = 进度，退出码 0/1/2 |
| TUI | `python -m agent.app --protocol` | 8 种事件：`status` `tool_call` `token` `reset` `report` `findings` `error` `done` |

TUI 发送的请求只有两种：`{"type":"review","task":...}` 和 `{"type":"quit"}`。
`tui/src/protocol.ts` 必须和 `agent/serve.py` 同步。

## 六个核心文件

1. **`agent/review.py`** — 先看 `run_task()`：校验路径 → git 预检 → 增量前言 → `run_review()` → 解析并校验 findings → 记快照。
2. **`agent/agent.py`** — 一个 `build_agent()`：模型、工具、`ReActConfig(max_iters)`，以及框架的 `ReplyBudgetControlMiddleware` 作为 token 上限。
3. **`agent/streaming.py`** — `run_agent()` 把事件翻成 `(text, truncated)`，并通过回调报告工具调用。
4. **`agent/sandbox.py`** — `resolve()` 防越界，`run_git()` 只允许只读子命令、剥离 `GIT_*`、`stdin=DEVNULL`。
5. **`agent/errors.py`** — `ToolFailure` 带 `code` / `retryable` / `hint`，模型能据此决定是否重试。
6. **`tui/src/components/App.tsx`** — 控制台状态机：任务输入、流式草稿、轨迹、findings 摘要。

## 不变式

1. 审查只读：没有任何写文件的工具；`git status` 前后必须一致。
2. 所有路径与 git 子进程都走 `Sandbox`，工具不读 `os.environ`。
3. findings 里的 `file:line` 必须被校验，无效条目丢弃而不是上报。
4. stdout 只放报告；进度和诊断走 stderr。
5. 预算不在项目里重写：迭代用 `ReActConfig`，token 用框架中间件。
6. 复审快照写在 `EXHIBIT_CONFIG_DIR`；若该目录落在被审仓库内，直接跳过。

## 常见改动

| 想改什么 | 改哪里 |
|---|---|
| 报告结构 / 审查重点 | `agent/prompts/*.md` |
| 新增一个审查任务 | `prompt_loader.TASKS` + `_TASK_FILES` + 提示词；TUI 的 `commands.ts` |
| 新增一个工具 | `agent/tools/`，在 `build_*_tools` 里返回闭包；补 fixture 测试 |
| 调整 findings 契约 | `agent/prompts/report_rules.md` + `review.parse_findings` |
| 改 TUI 的按键 | `tui/src/components/App.tsx` + `commands.ts` |
| 改协议 | `agent/serve.py` + `tui/src/protocol.ts` + `protocol.test.ts` |
