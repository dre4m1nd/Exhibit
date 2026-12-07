import React from "react";
import { displayWidth, padTo } from "../text.js";
import { REVIEW_TASKS } from "../commands.js";

interface HeaderProps {
  taskTitle: string;
  repoPath: string;
  version?: string;
}

const LOGO = [
  "  ███████╗██╗  ██╗",
  "  ██╔════╝╚██╗██╔╝",
  "  █████╗   ╚███╔╝ ",
  "  ██╔══╝   ██╔██╗ ",
  "  ███████╗██╔╝ ██╗",
  "  ╚══════╝╚═╝  ╚═╝",
];

const CAPABILITIES = [
  "只读审查：不写文件、不改配置",
  "四类任务：arch · audit · repo · git",
  "报告 + 可校验 findings",
  "CI 门禁：--fail-on",
];

/**
 * Build the Pi-inspired banner as plain text lines so it can be unit-tested
 * without an Ink renderer. Returns one entry per rendered line.
 */
export function buildBanner(args: {
  taskTitle: string;
  repoPath: string;
  version: string;
  /** Terminal width in cells; the banner never renders wider than this. */
  columns?: number;
}): string[] {
  const { taskTitle, repoPath, version, columns = 0 } = args;
  const logo = LOGO;
  // The model is deliberately absent: chat mode resolves it from the saved
  // credential, so the always-visible status bar is the only truthful place.
  const welcome = [
    "  只读仓库审查控制台",
    `  ${taskTitle}`,
    "",
    `  ${repoPath}`,
  ];
  const commandRows = REVIEW_TASKS.map((choice) => ({
    name: choice.key,
    description: choice.description,
  }));

  // Widths are measured in terminal cells, not code points: a CJK glyph takes
  // two columns, so padding by string length leaves the frame ragged.
  const leftWidth = Math.max(
    ...logo.map(displayWidth),
    ...welcome.map(displayWidth),
  );
  const rightWidth = Math.max(
    ...commandRows.map(
      (command) => displayWidth(command.name) + 2 + displayWidth(command.description),
    ),
    ...CAPABILITIES.map(displayWidth),
  );
  // The frame costs six cells (`│ ` + `  ` + ` │`). When the terminal is
  // narrower than the natural banner, shrink the right column and let it clip
  // with an ellipsis instead of wrapping and breaking the frame.
  const frame = 6;
  const budget = columns > 0 ? Math.max(frame + 12, columns - 1) : leftWidth + rightWidth + frame;
  const rightMin = 12;
  let left = leftWidth;
  let right = rightWidth;
  // Shrink the right column first, then the left; anything that still does not
  // fit is clipped with an ellipsis rather than wrapped.
  const overflow = Math.max(0, left + right + frame - budget);
  const rightCut = Math.min(overflow, right - rightMin);
  right -= rightCut;
  left = Math.max(rightMin, left - (overflow - rightCut));

  const title = ` Exhibit v${version} `;
  const innerWidth = left + 3 + right;

  const renderRow = (leftText: string, rightText: string): string =>
    `│ ${padTo(leftText, left)}  ${padTo(rightText, right)} │`;

  const rows = Math.max(logo.length, welcome.length);
  const body: string[] = [];
  for (let index = 0; index < rows; index += 1) {
    const logoLine = logo[index] ?? "";
    const welcomeLine = welcome[index] ?? "";
    body.push(renderRow(logoLine, welcomeLine));
  }
  body.push(renderRow("", "  审查任务"));
  commandRows.forEach((command) => {
    body.push(renderRow("", `${command.name}  ${command.description}`));
  });
  body.push(`│ ${" ".repeat(left)}  ${"─".repeat(right)} │`);
  body.push(renderRow("", "  Capabilities"));
  CAPABILITIES.forEach((line) => {
    body.push(renderRow("", `  ${line}`));
  });

  // Every row must be the same number of cells wide: the frame is one cell of
  // padding on each side plus the two content columns.
  const titleRow = `╭${title}${"─".repeat(innerWidth + 1 - displayWidth(title))}╮`;
  const bottom = `╰${"─".repeat(innerWidth + 1)}╯`;
  return [titleRow, ...body, bottom];
}
