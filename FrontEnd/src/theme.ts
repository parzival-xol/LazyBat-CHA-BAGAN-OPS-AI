/**
 * Theme tokens. Keep in sync with the CSS variables in src/index.css and the
 * Tailwind theme in tailwind.config.js.
 */
export const tokens = {
  canvas: "#0F1D17",
  surface: "#1F6F5F",
  raised: "#1F6F5F",
  line: "#B7D5C4",
  ink: "#E6F0E8",
  muted: "#D5E8DE",
  primary: "#5DB887",
  primaryHover: "#7BCB9F",
  onPrimary: "#0B1510",
  gold: "#E3C26B",
  critical: "#FFE1DC",
  warn: "#FFE5AD",
  ok: "#D5F8E5",
  info: "#D3F0FF",
  unknown: "#D5E8DE",
} as const;

export type Tone = "critical" | "warn" | "ok" | "info" | "unknown";

export const toneColor: Record<Tone, string> = {
  critical: tokens.critical,
  warn: tokens.warn,
  ok: tokens.ok,
  info: tokens.info,
  unknown: tokens.unknown,
};
