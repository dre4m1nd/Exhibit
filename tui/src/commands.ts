/** The four review tasks, and the tiny input grammar of the review console. */

export interface TaskChoice {
  /** Short key the user types. */
  key: string;
  /** Canonical task name sent to the agent. */
  task: string;
  description: string;
}

export const REVIEW_TASKS: TaskChoice[] = [
  { key: "arch", task: "arch_overview", description: "架构总览：模块职责与依赖关系" },
  { key: "audit", task: "arch_audit", description: "架构失职：越层、循环依赖、职责失衡" },
  { key: "repo", task: "review_repo", description: "整仓审查：正确性、安全、可维护性" },
  { key: "git", task: "review_git", description: "Git 变更：工作区 / commit / 分支 diff" },
];

/** A row in the palette above the input line. */
export interface Suggestion {
  kind: "command" | "review";
  label: string;
  description: string;
  /** Text placed on the input line when the row is accepted. */
  insert: string;
}

/** How many suggestion rows the palette shows at once. */
export const PALETTE_HEIGHT = 6;

/** What pressing Enter on the current input means. */
export type ConsoleAction =
  | { kind: "review"; task: string }
  | { kind: "quit" }
  | { kind: "unknown"; text: string };

/** Rows matching the typed prefix; everything when the input is empty. */
export function suggestionsFor(input: string): Suggestion[] {
  const prefix = input.trim().toLowerCase();
  const rows: Suggestion[] = REVIEW_TASKS.map((choice) => ({
    kind: "review",
    label: choice.key,
    description: choice.description,
    insert: choice.key,
  }));
  rows.push({
    kind: "command",
    label: "/quit",
    description: "退出审查控制台",
    insert: "/quit",
  });
  if (!prefix) return rows;
  return rows.filter(
    (row) => row.label.startsWith(prefix) || row.insert.startsWith(prefix),
  );
}

/** Move a highlight index by `delta`, wrapping around; -1 when empty. */
export function moveSelection(
  current: number,
  delta: number,
  total: number,
): number {
  if (total <= 0) return -1;
  // No selection yet: the first step lands on the first row, not the second.
  if (current < 0) return delta > 0 ? 0 : total - 1;
  return (((current + delta) % total) + total) % total;
}

/** Start/end of the visible slice, keeping `index` inside it. */
export function windowAround(
  index: number,
  total: number,
  height: number,
): { start: number; end: number } {
  if (total <= 0) return { start: 0, end: 0 };
  const size = Math.max(1, Math.min(height, total));
  const clamped = Math.max(0, Math.min(index, total - 1));
  const centered = clamped - Math.floor(size / 2);
  const start = Math.max(0, Math.min(centered, total - size));
  return { start, end: start + size };
}

/**
 * Interpret one input line.
 *
 * Accepted: a task key (`arch`), a canonical name (`review_git`),
 * `/review <key>`, or a quit word.
 */
export function parseInput(input: string): ConsoleAction {
  const text = input.trim().toLowerCase();
  if (!text) return { kind: "unknown", text };
  if (text === "/quit" || text === "quit" || text === "exit") {
    return { kind: "quit" };
  }
  const explicit = text.match(/^\/review\s+(\S+)$/);
  const token = explicit ? explicit[1] : text;
  const choice = REVIEW_TASKS.find(
    (item) => item.key === token || item.task === token,
  );
  return choice
    ? { kind: "review", task: choice.task }
    : { kind: "unknown", text: input.trim() };
}
