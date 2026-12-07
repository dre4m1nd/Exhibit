"""Tests for the filesystem and git tools.

Every tool takes a :class:`Sandbox` bound to the workspace root, so these tests
build sandboxes explicitly instead of relying on process-wide environment
variables.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

import pytest

from agent.errors import ToolFailure
from agent.sandbox import Sandbox
from agent.tools.fs import (
    MAX_MATCHES,
    MAX_READ_LINES,
    MAX_TREE_ENTRIES,
    grep_files,
    list_dir,
    read_file,
)
from agent.tools.git import (
    _diff_target_args,
    git_branch_diff,
    git_diff,
    git_log,
    git_status,
    inspect_git_review_scope,
    untracked_patch,
)

FIXTURE = Path(__file__).parent.parent / "examples" / "fixture-repo"


@pytest.fixture()
def sandbox() -> Sandbox:
    """A sandbox rooted at the example fixture project."""
    return Sandbox.create(FIXTURE)


def _write(path: Path, text: str) -> None:
    """Write UTF-8 text with explicit LF endings, independent of the platform."""
    path.write_text(text, encoding="utf-8", newline="\n")


# --------------------------------------------------------------------------- #
# Directory listing
# --------------------------------------------------------------------------- #


def test_list_dir_shows_src_tree(sandbox: Sandbox) -> None:
    output = list_dir(sandbox)
    assert "src/" in output
    assert "README.md" in output
    assert "src/core/report.py" in output


def test_list_dir_ignores_noise_directories(tmp_path: Path) -> None:
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "junk.js").write_text("x", encoding="utf-8")
    (tmp_path / ".venv").mkdir()
    (tmp_path / "keep.py").write_text("x", encoding="utf-8")

    output = list_dir(Sandbox.create(tmp_path))

    assert "keep.py" in output
    assert "node_modules" not in output
    assert ".venv" not in output


def test_list_dir_reports_missing_path(sandbox: Sandbox) -> None:
    with pytest.raises(ToolFailure) as info:
        list_dir(sandbox, "no-such-dir-anywhere")

    assert info.value.code == "not_found"
    assert "不存在" in info.value.message
    assert info.value.retryable is True


def test_list_dir_rejects_a_file(sandbox: Sandbox) -> None:
    with pytest.raises(ToolFailure) as info:
        list_dir(sandbox, "README.md")

    assert info.value.code == "not_a_directory"
    assert "是文件而非目录" in info.value.message


def test_list_dir_honours_max_depth(sandbox: Sandbox) -> None:
    shallow = list_dir(sandbox, ".", max_depth=1)
    assert "src/" in shallow
    assert "src/app.py" not in shallow

    deeper = list_dir(sandbox, ".", max_depth=2)
    assert "src/app.py" in deeper
    assert "src/core/report.py" not in deeper

    capped = list_dir(sandbox, ".", max_depth=99)
    assert "src/core/report.py" in capped


def test_list_dir_truncates_large_directories(tmp_path: Path) -> None:
    for index in range(MAX_TREE_ENTRIES + 10):
        (tmp_path / f"file_{index:03d}.py").write_text("x", encoding="utf-8")

    output = list_dir(Sandbox.create(tmp_path))

    assert f"超过 {MAX_TREE_ENTRIES} 项" in output


# --------------------------------------------------------------------------- #
# File reading
# --------------------------------------------------------------------------- #


def test_read_file_numbers_lines(sandbox: Sandbox) -> None:
    output = read_file(sandbox, "README.md")
    assert "1\t# Fixture Repo" in output
    assert "Fixture Repo" in output


def test_read_file_rejects_directories(sandbox: Sandbox) -> None:
    with pytest.raises(ToolFailure) as info:
        read_file(sandbox)

    assert info.value.code == "not_a_file"
    assert "是目录" in info.value.message


def test_read_file_reports_missing_path(sandbox: Sandbox) -> None:
    with pytest.raises(ToolFailure) as info:
        read_file(sandbox, "missing.py")

    assert info.value.code == "not_found"


def test_read_file_limit_caps_lines(tmp_path: Path) -> None:
    _write(tmp_path / "many.py", "\n".join(f"line {i}" for i in range(500)))
    sandbox = Sandbox.create(tmp_path)

    output = read_file(sandbox, "many.py", limit=10)
    assert "10\tline 9" in output
    assert "line 10" not in output

    clamped = read_file(sandbox, "many.py", limit=10_000)
    assert f"{MAX_READ_LINES}\tline {MAX_READ_LINES - 1}" in clamped
    assert f"{MAX_READ_LINES + 1}\t" not in clamped


def test_read_file_honours_offset(tmp_path: Path) -> None:
    _write(tmp_path / "many.py", "\n".join(f"line {i}" for i in range(500)))
    sandbox = Sandbox.create(tmp_path)

    output = read_file(sandbox, "many.py", offset=5, limit=2)

    assert "5\tline 4" in output
    assert "6\tline 5" in output
    assert "line 6" not in output


def test_read_file_reports_an_offset_past_the_end(sandbox: Sandbox) -> None:
    output = read_file(sandbox, "README.md", offset=10_000)

    assert "没有内容" in output


def test_read_file_skips_binary_files(tmp_path: Path) -> None:
    (tmp_path / "blob.bin").write_bytes(b"ab\x00cd")
    sandbox = Sandbox.create(tmp_path)

    assert "跳过" in read_file(sandbox, "blob.bin")


# --------------------------------------------------------------------------- #
# Grep
# --------------------------------------------------------------------------- #


def test_grep_files_finds_matches(sandbox: Sandbox) -> None:
    output = grep_files(sandbox, "Finding")
    assert "src/core/report.py" in output
    assert "class Finding" in output


def test_grep_files_reports_no_match(sandbox: Sandbox) -> None:
    assert "未找到匹配" in grep_files(sandbox, "zzz_nomatch_zzz")


def test_grep_files_rejects_bad_regex(sandbox: Sandbox) -> None:
    with pytest.raises(ToolFailure) as info:
        grep_files(sandbox, "[unclosed")

    assert info.value.code == "invalid_regex"
    assert "正则表达式无效" in info.value.message
    assert info.value.retryable is True


def test_grep_files_reports_a_missing_path(sandbox: Sandbox) -> None:
    with pytest.raises(ToolFailure) as info:
        grep_files(sandbox, "anything", "no-such-dir")

    assert info.value.code == "not_found"


def test_grep_files_honours_head_limit(tmp_path: Path) -> None:
    _write(tmp_path / "hits.py", "\n".join("needle" for _ in range(20)))
    sandbox = Sandbox.create(tmp_path)

    output = grep_files(sandbox, "needle", head_limit=3)

    assert output.count("hits.py:") == 3


def test_grep_files_searches_a_single_file(sandbox: Sandbox) -> None:
    output = grep_files(sandbox, "class Finding", "src/core/report.py")

    assert "src/core/report.py:" in output
    assert "class Finding" in output
    assert "app.py" not in output


def test_grep_files_skips_ignored_directories(tmp_path: Path) -> None:
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "dep.js").write_text("needle\n", encoding="utf-8")
    (tmp_path / "app.py").write_text("needle\n", encoding="utf-8")
    sandbox = Sandbox.create(tmp_path)

    output = grep_files(sandbox, "needle")

    assert "app.py:1: needle" in output
    assert "dep.js" not in output


def test_grep_files_respects_the_match_ceiling(tmp_path: Path) -> None:
    _write(tmp_path / "hits.py", "\n".join("needle" for _ in range(MAX_MATCHES + 50)))
    sandbox = Sandbox.create(tmp_path)

    output = grep_files(sandbox, "needle", head_limit=MAX_MATCHES + 50)

    assert output.count("hits.py:") == MAX_MATCHES


# --------------------------------------------------------------------------- #
# Path confinement and relative paths
# --------------------------------------------------------------------------- #


def test_sandbox_resolve_refuses_to_escape_the_root() -> None:
    sandbox = Sandbox.create(FIXTURE)

    assert sandbox.resolve(".") == FIXTURE.resolve()
    assert sandbox.resolve("README.md") == FIXTURE.resolve() / "README.md"

    with pytest.raises(ToolFailure) as info:
        sandbox.resolve(str(FIXTURE.parent.parent))

    assert info.value.code == "out_of_sandbox"
    assert info.value.retryable is False
    assert "越界" in info.value.message


def test_tools_refuse_paths_outside_the_repo(sandbox: Sandbox) -> None:
    with pytest.raises(ToolFailure) as read_info:
        read_file(sandbox, str(FIXTURE.parent / "outside.txt"))
    assert read_info.value.code == "out_of_sandbox"

    with pytest.raises(ToolFailure) as list_info:
        list_dir(sandbox, "..")
    assert list_info.value.code == "out_of_sandbox"


def test_tools_accept_paths_relative_to_repo(sandbox: Sandbox) -> None:
    output = read_file(sandbox, "README.md")
    assert "Fixture Repo" in output


def test_tools_accept_caller_relative_path_under_repo_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(FIXTURE.parent.parent)
    sandbox = Sandbox.create(FIXTURE.resolve())

    listing = list_dir(sandbox, "examples/fixture-repo")
    body = read_file(sandbox, "examples/fixture-repo/README.md")

    assert "README.md" in listing
    assert str(FIXTURE.resolve()) in listing
    assert "Fixture Repo" in body


def test_git_tools_accept_caller_relative_path_under_repo_root(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo_with_commit(repo)
    _write(repo / "changed.txt", "y\n")
    monkeypatch.chdir(tmp_path)
    sandbox = Sandbox.create(Path("repo"))

    status = git_status(sandbox)
    log = git_log(sandbox)

    assert sandbox.root == repo.resolve()
    assert "changed.txt" in status
    assert isinstance(log, str)


def test_repo_below_an_ignored_ancestor_is_still_listed(tmp_path: Path) -> None:
    """A checkout inside `.../build/` must not look like an empty directory."""
    repo = tmp_path / "build" / "repo"
    (repo / "src").mkdir(parents=True)
    _write(repo / "src" / "app.py", "hello\n")
    sandbox = Sandbox.create(repo)

    listing = list_dir(sandbox)
    matches = grep_files(sandbox, "hello")

    assert "src/" in listing
    assert "src/app.py" in listing
    assert "app.py:1: hello" in matches


# --------------------------------------------------------------------------- #
# Git tooling
# --------------------------------------------------------------------------- #


def _git(repo: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=t@example.com", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    return completed.stdout


def _init_repo_with_commit(path: Path) -> None:
    _git(path, "init", "-q")
    _write(path / "tracked.txt", "one\n")
    _git(path, "add", "tracked.txt")
    _git(path, "commit", "-qm", "initial")


def _porcelain_bytes(repo: Path) -> bytes:
    return subprocess.run(
        ["git", "status", "--porcelain=v1"],
        cwd=repo,
        capture_output=True,
        check=True,
    ).stdout


def test_git_tools_read_a_repository(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    _write(tmp_path / "report.py", "# TODO\n")
    _git(tmp_path, "add", "report.py")
    _git(tmp_path, "commit", "-qm", "feat: initial fixture project")
    _write(tmp_path / "report.py", "# TODO\nmore\n")
    sandbox = Sandbox.create(tmp_path)

    status = git_status(sandbox)
    assert "report.py" in status

    log = git_log(sandbox)
    assert "feat: initial fixture project" in log

    diff = git_diff(sandbox)
    assert "TODO" in diff

    branch = git_branch_diff(sandbox, base="HEAD")
    assert isinstance(branch, str)


def test_git_tools_report_a_non_repository() -> None:
    with tempfile.TemporaryDirectory() as outside:
        sandbox = Sandbox.create(outside)

        with pytest.raises(ToolFailure) as info:
            git_status(sandbox)

    assert info.value.code == "not_a_repo"
    assert info.value.retryable is False
    assert "not a git repository" in info.value.message.lower()


def test_sandbox_run_git_rejects_unlisted_subcommands(tmp_path: Path) -> None:
    _init_repo_with_commit(tmp_path)
    sandbox = Sandbox.create(tmp_path)

    with pytest.raises(ToolFailure) as info:
        sandbox.run_git(["checkout", "."])

    assert info.value.code == "invalid_argument"
    assert "不允许的 git 子命令" in info.value.message
    assert "status" in info.value.hint


def test_git_env_strips_the_agents_own_git_state(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "elsewhere.git"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "other-index"))
    monkeypatch.setenv("GIT_WORK_TREE", str(tmp_path))
    monkeypatch.setenv("GIT_AUTHOR_NAME", "leaked")
    sandbox = Sandbox.create(tmp_path)

    env = sandbox.git_env()

    for key in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_AUTHOR_NAME"):
        assert key not in env
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert env["GIT_OPTIONAL_LOCKS"] == "0"
    assert "PATH" in env


def test_review_scope_reports_a_clean_worktree(tmp_path: Path) -> None:
    _init_repo_with_commit(tmp_path)

    scope = inspect_git_review_scope(Sandbox.create(tmp_path))

    assert scope.empty is True
    assert scope.untracked_only is False
    assert scope.files == ()
    assert "未检测到工作区未提交改动" in scope.message


def test_review_scope_distinguishes_untracked_only(tmp_path: Path) -> None:
    _init_repo_with_commit(tmp_path)
    _write(tmp_path / "new.py", "print('new')\n")

    scope = inspect_git_review_scope(Sandbox.create(tmp_path))

    # Untracked-only changes are reviewable, so the scope is not empty.
    assert scope.empty is False
    assert scope.untracked_only is True
    assert scope.files == ("new.py",)
    assert scope.untracked_files == ("new.py",)
    assert scope.reason == "untracked_only"
    assert "纳入审查" in scope.message


def test_review_scope_accepts_tracked_changes(tmp_path: Path) -> None:
    _init_repo_with_commit(tmp_path)
    _write(tmp_path / "tracked.txt", "two\n")

    scope = inspect_git_review_scope(Sandbox.create(tmp_path))

    assert scope.empty is False
    assert scope.untracked_only is False


def test_review_scope_reports_an_empty_commit_range(tmp_path: Path) -> None:
    _init_repo_with_commit(tmp_path)

    scope = inspect_git_review_scope(
        Sandbox.create(tmp_path),
        commit_range="HEAD..HEAD",
    )

    assert scope.empty is True
    assert "HEAD..HEAD" in scope.message


def test_review_scope_reports_an_empty_branch_comparison(tmp_path: Path) -> None:
    _init_repo_with_commit(tmp_path)

    scope = inspect_git_review_scope(Sandbox.create(tmp_path), branch="HEAD")

    assert scope.empty is True
    assert "HEAD" in scope.message


def test_git_diff_reveals_untracked_files(tmp_path: Path) -> None:
    _init_repo_with_commit(tmp_path)
    _write(tmp_path / "new.py", "print('new')\n")
    sandbox = Sandbox.create(tmp_path)

    diff = git_diff(sandbox)

    assert "## 未跟踪文件（新增，未纳入 git 暂存区）" in diff
    assert "new.py" in diff
    assert "new file mode 100644" in diff
    assert "+print('new')" in diff

    scoped = inspect_git_review_scope(sandbox)
    assert scoped.untracked_files == ("new.py",)


def test_untracked_patch_renders_contents_without_staging(tmp_path: Path) -> None:
    _init_repo_with_commit(tmp_path)
    _write(tmp_path / "new.py", "print('new')\n")
    sandbox = Sandbox.create(tmp_path)
    before = _porcelain_bytes(tmp_path)

    patch = untracked_patch(sandbox, ["new.py"])

    assert patch.startswith("## 未跟踪文件")
    assert "+print('new')" in patch
    assert _porcelain_bytes(tmp_path) == before


def test_git_diff_leaves_the_index_untouched(tmp_path: Path) -> None:
    """Rendering untracked files must never mutate the user's index."""
    _init_repo_with_commit(tmp_path)
    _write(tmp_path / "tracked.txt", "two\n")
    _write(tmp_path / "new.py", "print('new')\n")
    sandbox = Sandbox.create(tmp_path)
    before = _porcelain_bytes(tmp_path)

    diff = git_diff(sandbox)

    assert "+print('new')" in diff
    assert _porcelain_bytes(tmp_path) == before
    assert b"?? new.py" in before
    assert b" M tracked.txt" in before


def test_git_diff_rejects_flags_that_can_write_files(tmp_path: Path) -> None:
    _init_repo_with_commit(tmp_path)
    _write(tmp_path / "tracked.txt", "two\n")
    sandbox = Sandbox.create(tmp_path)

    with pytest.raises(ToolFailure) as info:
        git_diff(sandbox, "--output=pwned.txt")

    assert info.value.code == "invalid_argument"
    assert "不支持的 diff 参数" in info.value.message
    assert not (tmp_path / "pwned.txt").exists()


def test_git_diff_refuses_to_reach_another_checkout(tmp_path: Path) -> None:
    """A review must never touch a repository outside its sandbox."""
    reviewed = tmp_path / "reviewed"
    other = tmp_path / "other"
    for repo in (reviewed, other):
        repo.mkdir()
        _init_repo_with_commit(repo)
    _write(other / "untracked.txt", "new\n")
    before = _porcelain_bytes(other)
    sandbox = Sandbox.create(reviewed)

    # The tools are bound to the sandbox, so the only way to name the other
    # checkout is a path, and that path must be refused.
    with pytest.raises(ToolFailure) as info:
        sandbox.resolve(str(other))

    assert info.value.code == "out_of_sandbox"
    diff = git_diff(sandbox)
    assert "untracked.txt" not in diff
    assert _porcelain_bytes(other) == before


def test_git_diff_keeps_allowed_read_only_flags(tmp_path: Path) -> None:
    _init_repo_with_commit(tmp_path)
    _write(tmp_path / "tracked.txt", "two\n")
    _git(tmp_path, "add", "tracked.txt")
    _write(tmp_path / "new.py", "print('new')\n")
    sandbox = Sandbox.create(tmp_path)

    staged = git_diff(sandbox, "--cached")

    assert "+two" in staged
    # A flag target never pulls untracked content into the staged diff.
    assert "+print('new')" not in staged


def test_git_diff_reports_a_summary_and_the_patch(tmp_path: Path) -> None:
    """One `git diff --stat --patch` run must carry both blocks."""
    _init_repo_with_commit(tmp_path)
    _write(tmp_path / "tracked.txt", "two\n")
    sandbox = Sandbox.create(tmp_path)

    output = git_diff(sandbox)

    assert "1 file changed" in output
    assert "diff --git" in output


def test_git_diff_accepts_a_commit_reference(tmp_path: Path) -> None:
    _init_repo_with_commit(tmp_path)
    _write(tmp_path / "tracked.txt", "two\n")
    _git(tmp_path, "commit", "-qam", "second")
    sandbox = Sandbox.create(tmp_path)

    output = git_diff(sandbox, "HEAD~1..HEAD")

    assert "tracked.txt" in output
    assert "+two" in output


def test_git_tools_ignore_the_process_cwd_outside_the_review_root(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A review must never report the agent's own repository state."""
    reviewed = tmp_path / "reviewed"
    elsewhere = tmp_path / "elsewhere"
    for repo, name in ((reviewed, "reviewed.txt"), (elsewhere, "elsewhere.txt")):
        repo.mkdir()
        _init_repo_with_commit(repo)
        _write(repo / name, "x\n")
        _git(repo, "add", name)
        _git(repo, "commit", "-qm", "add")
    _write(reviewed / "changed.txt", "y\n")
    _write(elsewhere / "noise.txt", "z\n")
    monkeypatch.chdir(elsewhere)

    status = git_status(Sandbox.create(reviewed))

    assert "changed.txt" in status
    assert "noise.txt" not in status


def test_branch_diff_compares_a_branch_against_its_base(tmp_path: Path) -> None:
    _init_repo_with_commit(tmp_path)
    _git(tmp_path, "checkout", "-q", "-b", "feature")
    _write(tmp_path / "feature.py", "print('feature')\n")
    _git(tmp_path, "add", "feature.py")
    _git(tmp_path, "commit", "-qm", "add feature")
    sandbox = Sandbox.create(tmp_path)

    output = git_branch_diff(sandbox, base="HEAD~1", head="HEAD")

    assert "feature.py" in output
    assert "+print('feature')" in output


def test_branch_diff_rejects_a_target_that_looks_like_a_flag(
    tmp_path: Path,
) -> None:
    _init_repo_with_commit(tmp_path)
    sandbox = Sandbox.create(tmp_path)

    with pytest.raises(ToolFailure) as info:
        git_branch_diff(sandbox, base="main --output=pwned")

    assert info.value.code == "invalid_argument"
    assert info.value.message == "不支持的 diff 目标"
    assert not (tmp_path / "pwned").exists()


def test_diff_target_args_whitelist() -> None:
    assert _diff_target_args("--cached") == ["--cached"]
    assert _diff_target_args("--staged --stat") == ["--staged", "--stat"]
    with pytest.raises(ToolFailure, match="不支持的 diff 参数"):
        _diff_target_args("--output=x")


# --------------------------------------------------------------------------- #
# Structured failure envelope
# --------------------------------------------------------------------------- #


def test_tool_failure_renders_a_json_envelope() -> None:
    failure = ToolFailure("not_found", "文件不存在：a.py", "先用 list_dir 定位")

    envelope = json.loads(str(failure))

    assert envelope == {
        "ok": False,
        "code": "not_found",
        "message": "文件不存在：a.py",
        "retryable": True,
        "hint": "先用 list_dir 定位",
    }
    assert failure.code == "not_found"
    assert failure.message == "文件不存在：a.py"
    assert failure.hint == "先用 list_dir 定位"
    assert failure.retryable is True
    assert isinstance(failure, ValueError)


def test_tool_failure_marks_sandbox_escapes_as_fatal(sandbox: Sandbox) -> None:
    with pytest.raises(ToolFailure) as info:
        sandbox.resolve(str(FIXTURE.parent.parent))

    envelope = json.loads(str(info.value))

    assert set(envelope) == {"ok", "code", "message", "retryable", "hint"}
    assert envelope["ok"] is False
    assert envelope["code"] == "out_of_sandbox"
    assert envelope["retryable"] is False


def test_tool_failure_omits_an_empty_hint() -> None:
    envelope = json.loads(str(ToolFailure("tool_error", "boom")))

    assert "hint" not in envelope
    assert envelope["retryable"] is True


def test_guarded_wraps_unexpected_errors_as_tool_failures() -> None:
    from agent.errors import guarded

    @guarded
    def explode() -> None:
        raise OSError("disk gone")

    with pytest.raises(ToolFailure) as info:
        explode()

    assert info.value.code == "tool_error"
    assert "disk gone" in info.value.message
    assert info.value.retryable is True


def test_guarded_passes_tool_failures_through() -> None:
    from agent.errors import guarded

    @guarded
    def refuse() -> None:
        raise ToolFailure("out_of_sandbox", "越界")

    with pytest.raises(ToolFailure) as info:
        refuse()

    assert info.value.code == "out_of_sandbox"


def test_fixture_repo_is_a_source_tree() -> None:
    assert (FIXTURE / "README.md").is_file()
    assert (FIXTURE / "src" / "core" / "report.py").is_file()


def test_sandbox_walk_skips_ignored_directories(tmp_path: Path) -> None:
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "dep.js").write_text("x", encoding="utf-8")
    (tmp_path / "app.py").write_text("x", encoding="utf-8")
    sandbox = Sandbox.create(tmp_path)

    names = {path.name for path in sandbox.walk()}

    assert names == {"app.py"}


