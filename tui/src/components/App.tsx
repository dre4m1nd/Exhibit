import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useApp, useInput } from "ink";
import { startAgent, type AgentBridge } from "../bridge.js";
import type { ChatMessage } from "./ChatView.js";
import { ChatViewport } from "./ChatViewport.js";
import { moveSelection, parseInput, suggestionsFor } from "../commands.js";
import { appendTraceStep, summarizeTrace, type TraceStep } from "../trace.js";
import type { AgentMessage } from "../protocol.js";
import { formatArgs } from "../formatters.js";

/** Shown once per run when input arrives while a review is still running. */
const BUSY_HINT = "审查进行中：完成后再发送";

export function App({ repoPath }: { repoPath: string }) {
  const { exit } = useApp();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [status, setStatus] = useState(`就绪 · ${repoPath}`);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const [selected, setSelected] = useState(-1);
  const [elapsed, setElapsed] = useState(0);
  const [draft, setDraft] = useState<ChatMessage | null>(null);
  const [traceExpanded, setTraceExpanded] = useState(false);
  const [liveTrace, setLiveTrace] = useState<TraceStep[]>([]);
  const bridge = useRef<AgentBridge | null>(null);
  const busyStart = useRef<number | null>(null);
  const busyHint = useRef(false);
  const nextId = useRef(0);
  const stream = useRef("");
  const assistantId = useRef<number | null>(null);
  const traceRef = useRef<{ steps: TraceStep[] }>({ steps: [] });

  const suggestions = useMemo(() => suggestionsFor(input), [input]);

  const commit = useCallback(
    (
      role: ChatMessage["role"],
      text: string,
      options: Pick<
        ChatMessage,
        "kind" | "ok" | "duration" | "steps" | "collapsedSummary"
      > = {},
    ) => {
      const id = nextId.current++;
      setMessages((previous) => [...previous, { id, role, text, ...options }]);
      return id;
    },
    [],
  );

  const append = useCallback(
    (role: ChatMessage["role"], text: string) => commit(role, text),
    [commit],
  );

  const finishBusy = useCallback((nextStatus = "就绪") => {
    const duration =
      busyStart.current === null ? 0 : (Date.now() - busyStart.current) / 1000;
    setElapsed(duration);
    setBusy(false);
    setStatus(nextStatus);
    busyStart.current = null;
    busyHint.current = false;
    return duration;
  }, []);

  const resetStream = useCallback(() => {
    setDraft(null);
    stream.current = "";
    assistantId.current = null;
  }, []);

  const addTraceStep = useCallback((step: TraceStep) => {
    traceRef.current.steps = appendTraceStep(traceRef.current.steps, step);
    setLiveTrace(traceRef.current.steps);
  }, []);

  const commitTrace = useCallback(() => {
    const steps = traceRef.current.steps;
    traceRef.current = { steps: [] };
    setLiveTrace([]);
    if (steps.length === 0) return;
    commit("system", summarizeTrace(steps), {
      kind: "trace",
      steps,
      collapsedSummary: summarizeTrace(steps),
    });
  }, [commit]);

  const handleMessage = useCallback(
    (message: AgentMessage) => {
      switch (message.type) {
        case "status":
          setStatus(message.detail || message.phase);
          break;
        case "tool_call": {
          const text = `${message.name}(${formatArgs(message.args)})`;
          setStatus(text);
          addTraceStep({ type: "tool", text });
          break;
        }
        case "token":
          stream.current += message.text;
          if (assistantId.current === null) {
            assistantId.current = nextId.current++;
          }
          setDraft({
            id: assistantId.current,
            role: "assistant",
            text: stream.current,
          });
          break;
        case "reset":
          resetStream();
          break;
        case "report":
          setFailed(false);
          commitTrace();
          if (message.markdown) commit("assistant", message.markdown);
          resetStream();
          break;
        case "findings": {
          const { high, medium, low } = message.counts;
          const summary = message.empty
            ? "未检测到可审查的变更，未调用模型"
            : `问题：${high} 高 · ${medium} 中 · ${low} 低`;
          const dropped = message.dropped
            ? ` · 丢弃 ${message.dropped} 条无效引用`
            : "";
          commit("system", `${summary}${dropped}`);
          finishBusy("就绪 · 可用 arch / audit / repo / git");
          break;
        }
        case "error":
          setFailed(true);
          finishBusy("出错");
          commitTrace();
          commit("system", message.message);
          resetStream();
          break;
        case "done":
          setStatus("智能体进程已结束");
          break;
        default:
          break;
      }
    },
    [addTraceStep, commit, commitTrace, finishBusy, resetStream],
  );

  useEffect(() => {
    bridge.current = startAgent({
      repoPath,
      onMessage: handleMessage,
      onError: (error) => {
        append("system", error.message);
        resetStream();
        finishBusy("出错");
      },
      onExit: (code) => {
        append(
          "system",
          code === null
            ? "智能体进程已断开，无法继续审查"
            : `智能体进程退出，代码 ${code}`,
        );
      },
    });
    return () => bridge.current?.stop();
  }, [append, finishBusy, handleMessage, repoPath, resetStream]);

  useEffect(() => {
    if (!busy) return undefined;
    if (busyStart.current === null) busyStart.current = Date.now();
    const timer = setInterval(() => {
      if (busyStart.current !== null) {
        setElapsed((Date.now() - busyStart.current) / 1000);
      }
    }, 1000);
    return () => clearInterval(timer);
  }, [busy]);

  const runReview = useCallback(
    (task: string) => {
      if (busy) {
        if (!busyHint.current) {
          busyHint.current = true;
          append("system", BUSY_HINT);
        }
        return;
      }
      setFailed(false);
      resetStream();
      setBusy(true);
      setStatus("审查中…");
      bridge.current?.runReview(task as never);
    },
    [append, busy, resetStream],
  );

  const submit = useCallback(
    (value: string) => {
      const action = parseInput(value);
      if (action.kind === "quit") {
        bridge.current?.stop();
        exit();
        return;
      }
      if (action.kind === "unknown") {
        append(
          "system",
          `未知任务：${action.text || "(空)"}。可用 arch / audit / repo / git，或 /quit。`,
        );
        return;
      }
      setInput("");
      setSelected(-1);
      append("user", `审查 ${action.task}`);
      runReview(action.task);
    },
    [append, exit, runReview],
  );

  useInput((value, key) => {
    if (suggestions.length > 0) {
      if (key.upArrow) {
        setSelected((current) =>
          moveSelection(current, -1, suggestions.length),
        );
        return;
      }
      if (key.downArrow) {
        setSelected((current) =>
          moveSelection(current, 1, suggestions.length),
        );
        return;
      }
      if (key.tab) {
        const choice = suggestions[selected >= 0 ? selected : 0];
        if (choice) setInput(choice.insert);
        return;
      }
    }
    if (key.return) {
      const trimmed = input.trim();
      if (!trimmed && selected >= 0) {
        const choice = suggestions[selected];
        if (choice) {
          submit(choice.insert);
          return;
        }
      }
      submit(input);
      return;
    }
    if (key.backspace || key.delete) {
      setInput(input.slice(0, -1));
      setSelected(-1);
      return;
    }
    if (key.ctrl && value === "c") {
      bridge.current?.stop();
      exit();
      return;
    }
    if (key.ctrl && value === "t") {
      setTraceExpanded((current) => !current);
      return;
    }
    if (value && !key.ctrl && !key.meta) {
      setInput(input + value);
      setSelected(0);
    }
  });

  return (
    <ChatViewport
      messages={messages}
      draft={draft}
      input={input}
      status={status}
      planMode={false}
      busy={busy}
      suggestions={suggestions}
      selected={selected}
      elapsed={elapsed}
      traceExpanded={traceExpanded}
      liveTrace={liveTrace}
      failed={failed}
    />
  );
}
