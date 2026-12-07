import { describe, expect, it } from "vitest";
import { parseLine, TASKS } from "./protocol.js";

describe("parseLine", () => {
  it("parses a status message", () => {
    expect(
      parseLine('{"type":"status","phase":"ready","detail":"就绪"}'),
    ).toEqual({ type: "status", phase: "ready", detail: "就绪" });
  });

  it("parses a tool_call message with args", () => {
    expect(
      parseLine('{"type":"tool_call","name":"read_file","args":{"path":"a.py"}}'),
    ).toEqual({ type: "tool_call", name: "read_file", args: { path: "a.py" } });
  });

  it("parses token, reset, report and error messages", () => {
    expect(parseLine('{"type":"token","text":"hi"}')).toEqual({
      type: "token",
      text: "hi",
    });
    expect(parseLine('{"type":"reset"}')).toEqual({ type: "reset" });
    expect(parseLine('{"type":"report","markdown":"# T"}')).toEqual({
      type: "report",
      markdown: "# T",
    });
    expect(parseLine('{"type":"error","message":"boom"}')).toEqual({
      type: "error",
      message: "boom",
    });
    expect(parseLine('{"type":"done"}')).toEqual({ type: "done" });
  });

  it("parses the findings summary and defaults missing counters", () => {
    expect(
      parseLine(
        '{"type":"findings","counts":{"high":2},"dropped":1,"empty":false}',
      ),
    ).toEqual({
      type: "findings",
      counts: { high: 2, medium: 0, low: 0 },
      dropped: 1,
      empty: false,
    });
  });

  it("drops messages from the removed chat protocol", () => {
    expect(parseLine('{"type":"chat_done","text":"x"}')).toBeNull();
    expect(parseLine('{"type":"permission_request","request_id":"p"}')).toBeNull();
    expect(parseLine('{"type":"session","data":{}}')).toBeNull();
  });

  it("rejects malformed lines", () => {
    expect(parseLine("not json")).toBeNull();
    expect(parseLine("42")).toBeNull();
    expect(parseLine('{"phase":"tool"}')).toBeNull();
  });

  it("keeps the task list in sync with the agent", () => {
    expect(TASKS).toEqual([
      "arch_overview",
      "arch_audit",
      "review_repo",
      "review_git",
    ]);
  });
});
