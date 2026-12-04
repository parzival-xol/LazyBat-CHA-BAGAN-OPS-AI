import { Bot, ShieldCheck, UserRound } from "lucide-react";
import type { Scenario } from "../mocks";
import { Panel, Timeline } from "../components/ui";

const actors = [
  {
    icon: Bot,
    name: "Sardar",
    role: "Agent",
    text: "Observes, attributes and writes plans. It never runs a tool without the safety chain.",
  },
  {
    icon: ShieldCheck,
    name: "Guard",
    role: "Policy",
    text: "Checks evidence, idempotency, blast radius and the human-change window.",
  },
  {
    icon: UserRound,
    name: "Owner",
    role: "Human",
    text: "Approves, edits or rejects. Holds the kill switch.",
  },
];

export function HistoryView({ scenario }: { scenario: Scenario }) {
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-medium">History</h1>
        <p className="mt-1 text-sm text-muted">
          Every agent step and human decision, in order. Currently showing{" "}
          <span className="font-mono text-ink">{scenario.incident.id}</span> ·{" "}
          {scenario.name}.
        </p>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Panel
          title="Audit trail"
          subtitle={`${scenario.auditHistory.length} events`}
          className="lg:col-span-2"
        >
          <Timeline events={scenario.auditHistory} />
        </Panel>

        <Panel title="Who does what" subtitle="Three roles, clear boundaries">
          <ul className="space-y-4">
            {actors.map((actor) => {
              const Icon = actor.icon;
              return (
                <li key={actor.name} className="flex gap-3">
                  <span className="mt-1 grid h-7 w-7 shrink-0 place-items-center rounded-control bg-raised text-primary">
                    <Icon size={14} aria-hidden="true" />
                  </span>
                  <div>
                    <p className="text-sm text-ink">
                      {actor.name}{" "}
                      <span className="text-xs text-muted">· {actor.role}</span>
                    </p>
                    <p className="mt-1 text-xs leading-5 text-muted">{actor.text}</p>
                  </div>
                </li>
              );
            })}
          </ul>
        </Panel>
      </div>
    </div>
  );
}
