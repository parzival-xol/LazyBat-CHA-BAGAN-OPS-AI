import { ChevronDown, Power } from "lucide-react";
import type { Scenario, ScenarioId } from "../mocks";
import { Badge, Button } from "./ui";

export type Role = "SRE" | "Owner";

export function TopBar({
  scenarios,
  scenarioId,
  onScenario,
  role,
  onRole,
  kill,
  onKill,
  readOnly = false,
}: {
  scenarios: Scenario[];
  scenarioId: ScenarioId | null;
  onScenario: (id: ScenarioId) => void;
  role: Role;
  onRole: (role: Role) => void;
  kill: boolean;
  onKill: () => void;
  readOnly?: boolean;
}) {
  const selectClass =
    "h-8 appearance-none rounded-control border border-line bg-raised pl-2 pr-7 text-xs text-ink hover:border-primary/50 disabled:cursor-not-allowed disabled:opacity-50";

  return (
    <header className="sticky top-0 z-20 border-b border-line bg-canvas/95 backdrop-blur">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-2 md:px-6">
        <div className="flex items-center gap-2 lg:hidden">
          <span className="text-sm font-medium">Cha-Bagan</span>
        </div>

        <label className="flex items-center gap-2 text-xs text-muted">
          Scenario
          <span className="relative">
            <select
              className={selectClass}
              value={scenarioId ?? ""}
              onChange={(event) => onScenario(event.target.value as ScenarioId)}
              disabled={scenarios.length === 0}
            >
              {scenarioId === null && (
                <option value="" disabled>
                  {scenarios.length === 0 ? "Waiting for data" : "Choose"}
                </option>
              )}
              {scenarios.map((scenario) => (
                <option key={scenario.id} value={scenario.id}>
                  {scenario.name}
                </option>
              ))}
            </select>
            <ChevronDown
              size={12}
              className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 text-muted"
              aria-hidden="true"
            />
          </span>
        </label>

        <label className="flex items-center gap-2 text-xs text-muted">
          Role
          <span className="relative">
            <select
              className={selectClass}
              value={role}
              onChange={(event) => onRole(event.target.value as Role)}
            >
              <option value="SRE">SRE</option>
              <option value="Owner">Owner</option>
            </select>
            <ChevronDown
              size={12}
              className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 text-muted"
              aria-hidden="true"
            />
          </span>
        </label>

        <Badge variant="unknown">
          Autonomy L2
        </Badge>

        <div className="ml-auto flex items-center gap-2">
          {kill && (
            <span className="hidden text-[11px] text-critical sm:inline">
              Agent halted
            </span>
          )}
          <Button
            variant={kill ? "secondary" : "danger"}
            onClick={onKill}
            aria-pressed={kill}
            disabled={readOnly || scenarios.length === 0}
            title={
              readOnly
                ? "The API is unreachable; this session is read-only"
                : scenarios.length === 0
                  ? "Waiting for scenario data"
                  : undefined
            }
          >
            <Power size={14} aria-hidden="true" />
            {kill ? "Resume agent" : "Kill switch"}
          </Button>
        </div>
      </div>
    </header>
  );
}
