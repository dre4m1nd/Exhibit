# Repository Guidelines

## Project Structure & Module Organization

Exhibit is a **read-only repository review agent**. One command, one review:
Python runs a ReAct loop over read-only tools, prints a Markdown report to
stdout, and extracts a machine-checkable findings list used as a CI gate.

- `agent/app.py` — `python -m agent.app` entrypoint (forwards to `cli.main`)
- `agent/cli.py` — arguments, output channels, exit codes
- `agent/review.py` — the flow: pre-flight, model work, findings, snapshots
- `agent/agent.py` — builds the ReAct agent (model, tools, budget middleware)
- `agent/streaming.py` — turns agent events into text and tool progress
- `agent/serve.py` — the JSON-line protocol the TUI drives (`--protocol`)
- `agent/sandbox.py` — the only place that touches paths or subprocesses
- `agent/errors.py` — structured tool failures (`ToolFailure`, `guarded`)
- `agent/tools/` — `fs.py` (list/read/grep), `git.py` (status/diff/log/branch)
- `agent/config.py` — environment variables, `.env`, cache directory
- `agent/providers.py` — provider table and endpoint validation
- `agent/prompt_loader.py` — prompt loading, rendering, `TASKS`
- `agent/prompts/` — editable Markdown prompts; set `EXHIBIT_PROMPT_DIR` to
  use another complete set
- `evals/` — report-quality harness: labelled defects and a recall/precision
  scorer. Start with `evals/README.md`.
- `examples/fixture-repo/` — sample source tree for tests and smoke runs
- `examples/fixture-service/` — second sample with security/transaction defects;
  labels live in `evals/cases/fixture-service.json`. Both fixtures are excluded
  from ruff on purpose: their defects are the test data.
- `examples/fixture-repo-git-backup/` — the fixture's `.git` snapshot; copy a
  fixture and this directory (as `.git`) into a scratch path to get a repo with
  an uncommitted change for `/diff` testing. Never copy it into the tracked
  fixture, and nothing at runtime reads it.
- `tui/` — the React-Ink review console: `src/bridge.ts` (subprocess + protocol),
  `src/commands.ts` (task grammar), `src/components/App.tsx` (the only state machine)
- `tests/` — pytest suites

## Build, Test, and Development Commands

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

.\.venv\Scripts\python.exe -m agent.cli --task review_repo --repo-path .   # one review
.\.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider          # Python tests
.\.venv\Scripts\python.exe -m ruff check .                                # lint
.\.venv\Scripts\python.exe -m evals.run                                   # score saved reports
```

## Architecture Invariants

1. **Deterministic first.** Resolve scope, empty diffs, and configuration in
   code before any model call. A git review with nothing to review never calls
   the model (`review.empty_git_review_report`).
2. **One sandbox.** Every path and every git subprocess goes through
   `Sandbox`. Do not add process-global roots or read `os.environ` from a tool.
3. **Read-only.** There is no write tool. Reviews must leave `git status`
   byte-identical; `tests/test_tools.py` asserts this for `git_diff`.
4. **Structured failures.** Tools raise `ToolFailure`; the model receives a
   JSON envelope with `code`, `retryable`, and `hint`. Never return a bare
   string to signal failure.
5. **Findings are verified.** Every `file:line` in the findings block is
   checked against the workspace; invalid citations are dropped before they can
   reach a report or a CI gate (`review.verify_findings`).
6. **stdout is the artifact.** The report goes to stdout, progress to stderr,
   so `exhibit ... > report.md` produces a clean file. Exit codes: 0 report,
   1 error, 2 gate failed.
7. **Budgets are hard.** Iterations come from `ReActConfig`; tokens from the
   framework's `ReplyBudgetControlMiddleware`. Do not hand-roll a second
   accounting path.
8. **Prompts are data.** Task wording lives in `agent/prompts/*.md`; prompts
   are rendered with `{{placeholders}}` and unresolved ones raise.

## Coding Style & Naming Conventions

- Python: 4-space indent, type hints on public functions, `ruff` (line length 88).
- Prompts: keep each task's wording in `agent/prompts/*.md`; avoid inline prompts.
- Keep functions under ~40 lines; prefer early returns over nesting.
- Comments explain *why* the code cannot show, in one line.

## Testing Guidelines

- `pytest tests/` covers tools, sandboxing, prompt rendering, the review flow,
  streaming, the CLI, configuration, and the eval matcher.
- New tools need a fixture-repo test; prompt changes need a
  `tests/test_prompts.py` case.
- Report quality is scored against `evals/cases/*.json`. When you change a tool
  or a prompt, refresh the affected case: `tests/test_evals.py` fails on stale
  paths or line numbers.
- Use the repo-local `tmp_path` fixture in `tests/conftest.py`; the OS temp dir
  is restricted.
- TUI specs live in `tui/src/**/*.test.ts`; `protocol.test.ts` mirrors
  `agent/serve.py`, and `commands.test.ts` mirrors the task grammar.
- CI (`.github/workflows/ci.yml`) runs ruff, pytest, tsc, and vitest on push and PR.

## Commit & Pull Request Guidelines

Use Conventional Commits (`feat:`, `fix:`, `docs:`, `refactor:`, `test:`). PRs
must state intent, link issues, and list manual verification (one review run
against `examples/fixture-repo`).

## Security & Configuration Tips

- Never commit `.venv/`, `__pycache__/`, or `evals/reports/`.
- Keys belong in environment variables, never in source; `.env` is git-ignored
  and `agent/config.py` reads it from the repository root (real environment
  variables win).
- Built-in providers require HTTPS and reject loopback/private endpoints;
  only `EXHIBIT_PROVIDER=custom` may point at `127.0.0.1`.
- Review snapshots live in `EXHIBIT_CONFIG_DIR`, never inside the reviewed repo.
