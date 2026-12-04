import { ArrowLeft } from "lucide-react";
import type { Scenario } from "../mocks";
import { Badge, Tabs, severityTone } from "../components/ui";
import { Sardar } from "../components/Sardar";
import {
  AttributePanel,
  DecidePanel,
  ObservePanel,
  VerifyPanel,
} from "./Panels";
import type { Role } from "../components/TopBar";

const tabs = [
  { id: "observe", label: "Observe" },
  { id: "attribute", label: "Attribute" },
  { id: "decide", label: "Decide" },
  { id: "verify", label: "Verify" },
];

export function IncidentDetail({
  scenario,
  tab,
  onTab,
  closed,
  kill,
  role,
  readOnly,
  requested,
  rejected,
  onBack,
  onClose,
  onRequestApproval,
  onReject,
}: {
  scenario: Scenario;
  tab: string;
  onTab: (tab: string) => void;
  closed: boolean;
  kill: boolean;
  role: Role;
  readOnly: boolean;
  requested: boolean;
  rejected: boolean;
  onBack: () => void;
  onClose: () => void;
  onRequestApproval: () => void;
  onReject: () => void;
}) {
  const { incident } = scenario;
  const status = closed
    ? { label: "Closed", tone: "ok" as const }
    : scenario.id === "Q"
      ? { label: "Simulated", tone: "info" as const }
      : scenario.id === "F"
        ? { label: "Needs review", tone: "warn" as const }
        : { label: "Open", tone: "warn" as const };

  const stageLabel = tabs.find((item) => item.id === tab)?.label ?? "Stage";
  const mascotState = kill ? "droop" : scenario.agent.state;
  const showStageMascot = !closed && (kill || mascotState !== "idle");

  return (
    <div className="space-y-4">
      <div>
        <button
          type="button"
          onClick={onBack}
          className="inline-flex items-center gap-2 text-xs text-muted hover:text-ink"
        >
          <ArrowLeft size={13} aria-hidden="true" />
          Incidents
        </button>

        <div className="mt-3 flex flex-wrap items-center gap-2">
          <span className="font-mono text-xs text-muted">{incident.id}</span>
          <Badge variant={severityTone[incident.severity]}>{incident.severity}</Badge>
          <Badge variant={status.tone}>{status.label}</Badge>
        </div>

        <h1 className="mt-1 text-xl font-medium leading-7">{incident.title}</h1>
        <p className="mt-1 max-w-3xl text-sm text-muted">{incident.description}</p>
        <p className="mt-2 text-xs text-muted">
          Opened {incident.opened} · {incident.duration} ·{" "}
          <span className="font-mono">{incident.service}</span> · Autonomy L2
        </p>
      </div>

      <Tabs
        items={tabs}
        value={tab}
        onChange={onTab}
        right={
          showStageMascot ? (
            <div className="flex items-center gap-2">
              <Sardar state={mascotState} size={30} decorative />
              <span className="hidden max-w-[300px] truncate text-[11px] text-muted lg:inline">
                <span className="font-medium text-ink">{stageLabel}</span>
                {" · "}
                {kill ? "Halted by the kill switch" : scenario.agent.caption}
              </span>
            </div>
          ) : undefined
        }
      />

      <div>
        {tab === "observe" && (
          <ObservePanel
            key={scenario.id}
            scenario={scenario}
            readOnly={readOnly}
          />
        )}
        {tab === "attribute" && (
          <AttributePanel scenario={scenario} readOnly={readOnly} />
        )}
        {tab === "decide" && (
          <DecidePanel
            scenario={scenario}
            kill={kill}
            role={role}
            readOnly={readOnly}
            requested={requested}
            rejected={rejected}
            onRequestApproval={onRequestApproval}
            onReject={onReject}
          />
        )}
        {tab === "verify" && (
          <VerifyPanel
            scenario={scenario}
            closed={closed}
            kill={kill}
            readOnly={readOnly}
            onClose={onClose}
          />
        )}
      </div>
    </div>
  );
}
