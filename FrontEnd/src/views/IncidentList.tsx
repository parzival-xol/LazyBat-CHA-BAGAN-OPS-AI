import { useState } from "react";
import { Search } from "lucide-react";
import type { Scenario, ScenarioId } from "../mocks";
import { computeSlo } from "../lib/slo";
import {
  Badge,
  Button,
  DataTable,
  Panel,
  severityTone,
  type Column,
} from "../components/ui";
import { Sardar } from "../components/Sardar";

function statusFor(scenario: Scenario, closed: Record<string, boolean>) {
  if (closed[scenario.id]) return { label: "Closed", tone: "ok" as const };
  if (scenario.id === "Q") return { label: "Simulated", tone: "info" as const };
  if (scenario.id === "F") return { label: "Needs review", tone: "warn" as const };
  return { label: "Open", tone: "warn" as const };
}

export function IncidentList({
  scenarios,
  closed,
  onOpen,
}: {
  scenarios: Scenario[];
  closed: Record<string, boolean>;
  onOpen: (id: ScenarioId) => void;
}) {
  const [query, setQuery] = useState("");
  const all = scenarios;
  const rows = all.filter((scenario) => {
    const haystack = `${scenario.incident.id} ${scenario.incident.title} ${scenario.incident.service} ${scenario.name}`;
    return haystack.toLowerCase().includes(query.trim().toLowerCase());
  });

  const columns: Column<Scenario>[] = [
    {
      key: "status",
      label: "Status",
      render: (row) => {
        const status = statusFor(row, closed);
        return <Badge variant={status.tone}>{status.label}</Badge>;
      },
    },
    {
      key: "title",
      label: "Title",
      render: (row) => (
        <div>
          <p className="text-sm font-medium text-ink">{row.incident.title}</p>
          <p className="mt-1 font-mono text-[11px] text-muted">
            {row.incident.id} · {row.incident.service}
          </p>
        </div>
      ),
    },
    {
      key: "severity",
      label: "Severity",
      render: (row) => (
        <Badge variant={severityTone[row.incident.severity]}>
          {row.incident.severity}
        </Badge>
      ),
    },
    {
      key: "burn",
      label: "Burn rate",
      align: "right",
      render: (row) => (
        <span className="font-mono">
          {computeSlo(row.sli).burnRate.toFixed(1)}x
        </span>
      ),
    },
    {
      key: "age",
      label: "Age",
      align: "right",
      render: (row) => (
        <span className="font-mono text-muted">{row.incident.duration}</span>
      ),
    },
    {
      key: "owner",
      label: "Owner",
      render: (row) => <span className="text-muted">{row.incident.owner}</span>,
    },
  ];

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-medium">Incidents</h1>
        <p className="mt-1 text-sm text-muted">
          {all.length} replay {all.length === 1 ? "scenario" : "scenarios"}, one
          incident each. Choose a scenario in the top bar to jump straight in.
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <div className="relative min-w-[220px] flex-1 sm:max-w-sm">
          <Search
            size={14}
            className="pointer-events-none absolute left-2 top-1/2 -translate-y-1/2 text-muted"
            aria-hidden="true"
          />
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search by id, service or title"
            aria-label="Search incidents"
            className="h-9 w-full rounded-control border border-line bg-raised pl-8 pr-3 text-sm text-ink placeholder:text-muted focus:border-primary"
          />
        </div>
        {query && (
          <Button variant="ghost" onClick={() => setQuery("")}>
            Clear
          </Button>
        )}
        <span className="ml-auto text-xs text-muted">
          {rows.length} of {all.length} incidents
        </span>
      </div>

      {rows.length > 0 ? (
        <Panel bodyClassName="p-0">
          <DataTable
            columns={columns}
            rows={rows}
            rowKey={(row) => row.incident.id}
            onRowClick={(row) => onOpen(row.id)}
          />
        </Panel>
      ) : (
        <Panel>
          <div className="flex flex-col items-center px-4 py-10 text-center">
            <div className="relative flex h-36 w-full max-w-[260px] items-center justify-center overflow-hidden">
              <div
                className="pointer-events-none absolute inset-0"
                aria-hidden="true"
              >
                <span className="leaf" />
                <span className="leaf" />
                <span className="leaf" />
              </div>
              <Sardar state="idle" size={120} decorative />
            </div>
            <p className="mt-4 text-base font-medium">Nothing burning.</p>
            <p className="mt-1 text-sm text-muted">
              Pick a scenario to replay.
            </p>
            <Button variant="secondary" className="mt-4" onClick={() => setQuery("")}>
              Clear search
            </Button>
          </div>
        </Panel>
      )}

      <p className="text-xs text-muted">
        Data from the API. The agent is read-only until a human approves a plan.
      </p>
    </div>
  );
}
