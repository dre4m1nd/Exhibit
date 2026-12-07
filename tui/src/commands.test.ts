import { describe, expect, it } from "vitest";
import {
  moveSelection,
  parseInput,
  REVIEW_TASKS,
  suggestionsFor,
  windowAround,
} from "./commands.js";

describe("review console grammar", () => {
  it("offers every task plus quit when the input is empty", () => {
    const labels = suggestionsFor("").map((row) => row.label);

    expect(labels).toEqual(["arch", "audit", "repo", "git", "/quit"]);
  });

  it("filters by the typed prefix", () => {
    expect(suggestionsFor("au").map((row) => row.label)).toEqual(["audit"]);
    expect(suggestionsFor("/q").map((row) => row.label)).toEqual(["/quit"]);
  });

  it("parses a task key, a task name, and an explicit /review", () => {
    expect(parseInput("arch")).toEqual({ kind: "review", task: "arch_overview" });
    expect(parseInput("review_git")).toEqual({ kind: "review", task: "review_git" });
    expect(parseInput("/review audit")).toEqual({
      kind: "review",
      task: "arch_audit",
    });
    expect(parseInput("  REPO ")).toEqual({ kind: "review", task: "review_repo" });
  });

  it("parses the quit words", () => {
    for (const word of ["/quit", "quit", "exit"]) {
      expect(parseInput(word)).toEqual({ kind: "quit" });
    }
  });

  it("reports unknown input instead of guessing a task", () => {
    expect(parseInput("帮我看看这个项目")).toEqual({
      kind: "unknown",
      text: "帮我看看这个项目",
    });
    expect(parseInput("")).toEqual({ kind: "unknown", text: "" });
  });

  it("keeps the task table aligned with the agent's names", () => {
    expect(REVIEW_TASKS.map((item) => item.task)).toEqual([
      "arch_overview",
      "arch_audit",
      "review_repo",
      "review_git",
    ]);
  });
});

describe("palette navigation", () => {
  it("moves the highlight with wraparound", () => {
    expect(moveSelection(-1, 1, 5)).toBe(0);
    expect(moveSelection(4, 1, 5)).toBe(0);
    expect(moveSelection(0, -1, 5)).toBe(4);
    expect(moveSelection(0, 1, 0)).toBe(-1);
  });

  it("centres the window and clamps it to the list", () => {
    expect(windowAround(0, 5, 3)).toEqual({ start: 0, end: 3 });
    expect(windowAround(2, 5, 3)).toEqual({ start: 1, end: 4 });
    expect(windowAround(4, 5, 3)).toEqual({ start: 2, end: 5 });
    expect(windowAround(0, 0, 3)).toEqual({ start: 0, end: 0 });
  });
});
