import type { AuditEvent } from "../../mocks/types";
import { toneColor } from "../../theme";

export function Timeline({ events }: { events: AuditEvent[] }) {
  return (
    <ol className="border-l border-line">
      {events.map((event, index) => (
        <li key={`${event.time}-${index}`} className="relative pb-5 pl-5 last:pb-0">
          <span
            className="absolute -left-1 top-1 h-2 w-2 rounded-full ring-2 ring-surface"
            style={{ backgroundColor: toneColor[event.tone] }}
            aria-hidden="true"
          />
          <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
            <span className="font-mono text-[11px] text-muted">{event.time}</span>
            <span className="text-xs font-medium text-ink">{event.verb}</span>
            <span className="text-[11px] text-muted">
              {event.actor} · {event.actorKind}
            </span>
          </div>
          <p className="mt-1 font-mono text-xs leading-5 text-muted">{event.detail}</p>
        </li>
      ))}
    </ol>
  );
}
