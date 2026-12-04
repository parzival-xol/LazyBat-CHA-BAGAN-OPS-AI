import { ChevronDown, Power } from "lucide-react";
import { Badge, Button } from "./ui";

export type Role = "SRE" | "Team lead" | "Owner";

export function TopBar({
  scenarios,
  scenarioId,
  onScenario,
  role,
  onRole,
  kill,
  onKill,
  readOnly = false,
  level = 'Unknown',
  controlDisabledReason,
}: {
  scenarios: {id: string; name: string}[];
  scenarioId: string | null;
  onScenario: (id: string) => void;
  role: Role;
  onRole: (role: Role) => void;
  kill: boolean;
  onKill: () => void;
  readOnly?: boolean;
  level?: string;
  controlDisabledReason?: string;
}) {
  const selectClass =
    "h-11 min-h-11 max-w-full appearance-none rounded-control border border-line bg-raised pl-2 pr-7 text-sm text-ink hover:border-primary/50 disabled:cursor-not-allowed disabled:opacity-50";

  return (
    <header className="sticky top-0 z-20 border-b border-line app-header">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3 md:px-6">
        <div className="flex items-center gap-2 lg:hidden">
          <span className="text-sm font-medium">Cha-Bagan</span>
        </div>

        <label className="flex min-w-0 max-w-full items-center gap-2 text-sm text-muted">
          Incident
          <span className="relative min-w-0">
            <select
              aria-label="Incident"
              className={selectClass}
              value={scenarioId ?? ""}
              onChange={(event) => onScenario(event.target.value)}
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

        <label className="flex min-w-0 max-w-full items-center gap-2 text-sm text-muted">
          Role
          <span className="relative min-w-0">
            <select
              aria-label="Role"
              className={selectClass}
              value={role}
              onChange={(event) => onRole(event.target.value as Role)}
            >
              <option value="SRE">SRE / Operator</option>
              <option value="Team lead">Team lead</option>
              <option value="Owner">Service owner</option>
            </select>
            <ChevronDown
              size={12}
              className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 text-muted"
              aria-hidden="true"
            />
          </span>
        </label>

        <Badge variant="unknown" className="h-11 shrink-0 px-3 text-sm">
          Autonomy {level}
        </Badge>

        <div className="ml-auto flex items-center gap-2">
          {kill && (
            <span className="hidden text-[11px] text-critical sm:inline">
              Agent halted
            </span>
          )}
          <Button
            className="h-11 px-4 text-sm"
            variant={kill ? "secondary" : "danger"}
            onClick={onKill}
            aria-pressed={kill}
            disabled={readOnly || scenarios.length === 0}
            title={
              controlDisabledReason ?? (readOnly
                ? "The API is unreachable; this session is read-only"
                : scenarios.length === 0
                  ? "Waiting for scenario data"
                  : undefined)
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
