/**
 * Theme tokens. Keep in sync with the CSS variables in src/index.css and the
 * Tailwind theme in tailwind.config.js.
 */
export const tokens = {
  canvas: "#0F1D17",
  surface: "#162A21",
  raised: "#1D3629",
  line: "#2C4A39",
  ink: "#E6F0E8",
  muted: "#9DB5A5",
  primary: "#5DB887",
  primaryHover: "#7BCB9F",
  onPrimary: "#0B1510",
  gold: "#E3C26B",
  critical: "#F0645F",
  warn: "#F2B544",
  ok: "#8FE3B5",
  info: "#6BB8D6",
  unknown: "#9DB5A5",
} as const;

export type Tone = "critical" | "warn" | "ok" | "info" | "unknown";

export const toneColor: Record<Tone, string> = {
  critical: tokens.critical,
  warn: tokens.warn,
  ok: tokens.ok,
  info: tokens.info,
  unknown: tokens.unknown,
};
