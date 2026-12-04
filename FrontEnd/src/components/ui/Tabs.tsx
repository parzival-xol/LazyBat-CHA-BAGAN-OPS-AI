import type { ReactNode } from "react";
import { cn } from "./cn";

export function Tabs({
  items,
  value,
  onChange,
  right,
}: {
  items: { id: string; label: string }[];
  value: string;
  onChange: (id: string) => void;
  right?: ReactNode;
}) {
  return (
    <div className="flex items-end justify-between gap-4 border-b border-line">
      <nav className="-mb-px flex overflow-x-auto" aria-label="Sections">
        {items.map((item) => {
          const active = item.id === value;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => onChange(item.id)}
              aria-current={active ? "page" : undefined}
              className={cn(
                "min-h-11 shrink-0 rounded-t-control border-b-2 px-3 py-2 text-sm transition-colors",
                active
                  ? "border-primary bg-surface font-medium text-ink"
                  : "border-transparent text-muted hover:text-ink"
              )}
            >
              {item.label}
            </button>
          );
        })}
      </nav>
      {right && <div className="shrink-0 pb-2">{right}</div>}
    </div>
  );
}
