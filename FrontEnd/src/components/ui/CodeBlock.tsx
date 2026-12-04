import type { ReactNode } from "react";
import { cn } from "./cn";

/** Monospace block, 12px, for hashes, diffs, YAML and log lines. */
export function CodeBlock({
  label,
  children,
  className,
}: {
  label?: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "overflow-hidden rounded-control border border-line bg-canvas",
        className
      )}
    >
      {label && (
        <div className="border-b border-line px-3 py-1 font-mono text-[11px] text-muted">
          {label}
        </div>
      )}
      <pre className="overflow-x-auto px-3 py-2 font-mono text-xs leading-5 text-ink">
        {children}
      </pre>
    </div>
  );
}
