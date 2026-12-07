/** The JSON-line protocol mirrored from `agent/serve.py`. */

export const TASKS = [
  "arch_overview",
  "arch_audit",
  "review_repo",
  "review_git",
] as const;

export type TaskName = (typeof TASKS)[number];

export type AgentMessage =
  | { type: "status"; phase: string; detail: string }
  | { type: "tool_call"; name: string; args: Record<string, unknown> }
  | { type: "token"; text: string }
  | { type: "reset" }
  | { type: "report"; markdown: string }
  | {
      type: "findings";
      counts: { high: number; medium: number; low: number };
      dropped: number;
      empty: boolean;
    }
  | { type: "error"; message: string }
  | { type: "done" };

/** Parse one stdout line; unknown or malformed lines are dropped. */
export function parseLine(line: string): AgentMessage | null {
  try {
    const value: unknown = JSON.parse(line);
    if (typeof value !== "object" || value === null) return null;
    const record = value as Record<string, unknown>;
    const type = record.type;
    if (typeof type !== "string") return null;
    switch (type) {
      case "status":
        return {
          type,
          phase: String(record.phase ?? ""),
          detail: String(record.detail ?? ""),
        };
      case "tool_call":
        return {
          type,
          name: String(record.name ?? ""),
          args: (record.args as Record<string, unknown>) ?? {},
        };
      case "token":
        return { type, text: String(record.text ?? "") };
      case "reset":
        return { type };
      case "report":
        return { type, markdown: String(record.markdown ?? "") };
      case "findings": {
        const counts = (record.counts as Record<string, unknown>) ?? {};
        return {
          type,
          counts: {
            high: Number(counts.high ?? 0),
            medium: Number(counts.medium ?? 0),
            low: Number(counts.low ?? 0),
          },
          dropped: Number(record.dropped ?? 0),
          empty: Boolean(record.empty),
        };
      }
      case "error":
        return { type, message: String(record.message ?? "") };
      case "done":
        return { type };
      default:
        return null;
    }
  } catch {
    return null;
  }
}
