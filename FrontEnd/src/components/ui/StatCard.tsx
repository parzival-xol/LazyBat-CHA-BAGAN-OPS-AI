import type { Tone } from "../../theme";
import { cn } from "./cn";

const valueTone: Record<Tone, string> = {
  critical: "text-critical",
  warn: "text-warn",
  ok: "text-ink",
  info: "text-ink",
  unknown: "text-ink",
};

export function StatCard({
  label,
  value,
  unit,
  delta,
  tone,
  highlight = false,
}: {
  label: string;
  value: string;
  unit?: string;
  delta: string;
  tone: Tone;
  highlight?: boolean;
}) {
  return (
    <div className="rounded-panel border border-line bg-surface p-4">
      <p className="text-xs text-muted">{label}</p>
      <p className="mt-2 flex items-baseline gap-1">
        <span
          className={cn(
            "text-[24px] font-semibold leading-none tabular-nums",
            highlight ? "text-gold" : valueTone[tone]
          )}
        >
          {value}
        </span>
        {unit && <span className="text-xs text-muted">{unit}</span>}
      </p>
      <p
        className={cn(
          "mt-2 text-xs",
          tone === "critical"
            ? "text-critical"
            : tone === "warn"
              ? "text-warn"
              : "text-muted"
        )}
      >
        {delta}
      </p>
    </div>
  );
}
