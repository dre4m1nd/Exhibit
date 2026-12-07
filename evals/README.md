# 报告质量评测（evals）

`pytest` 测的是「代码按预期调用」，这里测的是「报告有没有用」。最小闭环 = **固定仓库 + 人工标注缺陷 + 召回率/精确率**。

## 快速开始

```powershell
# 只评分（读 evals/reports/<case>.md，不打模型，CI 可用）
.\.venv\Scripts\python.exe -m evals.run

# 指定 case
.\.venv\Scripts\python.exe -m evals.run --case fixture-repo

# 生成报告再评分（调用真实模型，需要凭据）
.\.venv\Scripts\python.exe -m evals.run --run --case fixture-repo

# 给任意已有报告打分
.\.venv\Scripts\python.exe -m evals.run --case fixture-repo --report path\to\report.md
```

输出：

```
case                  recall  precision  defects  cites
-------------------------------------------------------
fixture-repo           0.750      1.000        8      6
    missed src/app.py:6  core/report 作为顶层模块导入…
```

## 指标

| 指标 | 定义 |
|---|---|
| `recall` | 被报告命中（`路径` 相同且行号差 ≤ 3）的标注缺陷 / 标注缺陷总数 |
| `precision` | 命中标注缺陷的引用条数 / 报告里所有 `路径:行号` 引用条数 |
| `cites` | 报告里不重复的 `路径:行号` 引用数 |

容差默认 ±3 行（`--tolerance` 可调）：审查者指向的常常是缺陷附近的行，硬卡同一行会把「找对了」判成「漏了」。

**只看 recall 不够**：一份把仓库每个文件都列一遍的报告 recall 很高、precision 很低。两个都看。

## 数据集格式

`evals/cases/<name>.json`：

```json
{
  "name": "fixture-repo",
  "repo": "examples/fixture-repo",
  "task": "review_repo",
  "notes": "为什么选这个仓库",
  "defects": [
    {
      "path": "src/app.py",
      "line": 13,
      "severity": "中",
      "why": "__import__ 动态导入替代顶层 import"
    }
  ]
}
```

- `repo` 相对仓库根解析；`path` 相对 `repo`。
- `task` 是 `arch_overview` / `arch_audit` / `review_repo` / `review_git` 之一。
- `why` 是给人看的：报告没提到它时，评测输出会打出来。

## 当前数据集

| case | 仓库 | 标注数 | 覆盖什么 |
|---|---|---|---|
| `fixture-repo` | `examples/fixture-repo` | 10 | 动态导入、跨层依赖、异常吞掉、路径判断、静默截断、缺校验、行宽 |
| `fixture-service` | `examples/fixture-service` | 12 | 硬编码凭据、`==` 比密钥、MD5 去重、可变默认参数、无事务写入、错误载荷同构 |
| `agent-self` | `agent/` | 8 | mtime 快照漏检、变更比例分母、findings 校验读全文件、符号链接环、offset 低效、`asyncio.run`、非原子写、报错不带变量名 |

合计 **30 条**。三个 case 的缺陷类型刻意不重叠，避免某个仓库的风格把召回率抬高。

## 加一个 case

1. 选一个**稳定的**仓库（最好是本仓库的子目录，避免外部依赖）。
2. 自己读一遍代码，把**真实**缺陷记下来：文件、行号、为什么是缺陷。不要标注「风格偏好」。
3. 写 `evals/cases/<name>.json`。
4. 跑 `pytest tests/test_evals.py`——它会校验每个标注的文件存在、行号在文件范围内。改代码导致标注漂移时，这条测试会失败。

## CI 里跑什么

CI 只跑 `pytest`（含上面的标签有效性校验），**不跑 `--run`**：真实模型调用需要凭据，而且结果不确定。质量数据靠本地手动跑 `--run` 后把 `evals/reports/*.md` 留在本地（该目录已 gitignore）。

## 这个闭环不解决的问题

- 标注集是单个人写的，有主观性；`recall` 只反映「和我的判断一致」。
- 只测「找没找到」，不测「说没说清」「修法对不对」。
- 模型有随机性，同一份代码两次跑结果可能不同；多次取平均才有意义（当前未实现）。
