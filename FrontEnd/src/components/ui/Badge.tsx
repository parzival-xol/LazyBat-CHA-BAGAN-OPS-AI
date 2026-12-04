import type { ReactNode } from "react";
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  CircleDashed,
  Info,
} from "lucide-react";
import type { Severity } from "../../mocks/types";
import type { Tone } from "../../theme";
import { cn } from "./cn";

const variantClasses: Record<Tone, string> = {
  critical: "border-critical/40 bg-surface text-critical",
  warn: "border-warn/40 bg-warn/10 text-warn",
  ok: "border-ok/40 bg-ok/10 text-ok",
  info: "border-info/40 bg-info/10 text-info",
  unknown: "border-line bg-raised text-muted",
};

const variantIcons: Record<Tone, typeof Info> = {
  critical: AlertTriangle,
  warn: AlertCircle,
  ok: CheckCircle2,
  info: Info,
  unknown: CircleDashed,
};

/**
 * Status badge. Always shows an icon plus a label; colour is never the only
 * signal. Variants: critical, warn, ok, info, unknown.
 */
export function Badge({
  variant,
  children,
  icon = true,
  className,
}: {
  variant: Tone;
  children: ReactNode;
  icon?: boolean;
  className?: string;
}) {
  const Icon = variantIcons[variant];
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 whitespace-nowrap rounded-control border px-2 py-1 text-[11px] font-medium leading-4",
        variantClasses[variant],
        className
      )}
    >
      {icon && <Icon size={12} aria-hidden="true" />}
      {children}
    </span>
  );
}

export const severityTone: Record<Severity, Tone> = {
  "SEV-1": "critical",
  "SEV-2": "warn",
  "SEV-3": "info",
};
