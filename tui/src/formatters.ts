/** Pure text formatters used by the review console. */

/** Render tool arguments as one short line. */
export function formatArgs(args: Record<string, unknown>): string {
  return Object.entries(args)
    .map(
      ([key, value]) =>
        `${key}=${typeof value === "string" ? value : JSON.stringify(value)}`,
    )
    .join(", ");
}
