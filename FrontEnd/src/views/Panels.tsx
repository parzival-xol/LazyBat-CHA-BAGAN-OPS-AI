import { useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Check,
  CheckCircle2,
  Info,
  Minus,
  Pencil,
  ScrollText,
  ShieldCheck,
  Waypoints,
  X,
  XCircle,
} from "lucide-react";
import type {
  AttributionState,
  BurnTier,
  EvidenceLink,
  Exclusion,
  PlanStep,
  Scenario,
} from "../mocks";
import type { Tone } from "../theme";
import { computeSlo } from "../lib/slo";
import {
  Badge,
  Button,
  CodeBlock,
  DataTable,
  LineChart,
  Panel,
  StatCard,
  cn,
  type Column,
} from "../components/ui";

const attributionState: Record<AttributionState, { tone: Tone; label: string }> = {
  attributed: { tone: "ok", label: "Attributed" },
  correlated: { tone: "warn", label: "Correlated only" },
  unattributed: { tone: "unknown", label: "UNATTRIBUTED" },
};

const evidenceKind: Record<
  EvidenceLink["kind"],
  { label: string; icon: typeof Activity }
> = {
  metric: { label: "Metric", icon: Activity },
  log: { label: "Log line", icon: ScrollText },
  trace: { label: "Trace span", icon: Waypoints },
};

const safetyClass: Record<
  PlanStep["classification"],
  { tone: Tone; label: string }
> = {
  safe: { tone: "ok", label: "Safe" },
  needs_approval: { tone: "warn", label: "Approval" },
  blocked: { tone: "critical", label: "Blocked" },
};

function BoolCell({ value }: { value: boolean }) {
  return value ? (
    <span className="inline-flex items-center gap-1 text-ok">
      <Check size={13} aria-hidden="true" /> Yes
    </span>
  ) : (
    <span className="inline-flex items-center gap-1 text-critical">
      <X size={13} aria-hidden="true" /> No
    </span>
  );
}

export function ObservePanel({
  scenario,
  readOnly = false,
}: {
  scenario: Scenario;
  readOnly?: boolean;
}) {
  const [targetInput, setTargetInput] = useState(String(scenario.sli.target));
  const target = Number(targetInput);
  const validTarget = Number.isFinite(target) && target > 0 && target < 100;
  const metrics = computeSlo(
    scenario.sli,
    validTarget ? target : scenario.sli.target
  );
  const changed = targetInput !== String(scenario.sli.target);

  const sliTone: Tone =
    metrics.observedSli >= metrics.target
      ? "ok"
      : metrics.observedSli >= metrics.target - 0.5
        ? "warn"
        : "critical";
  const budgetTone: Tone =
    metrics.errorBudgetRemaining === 0
      ? "critical"
      : metrics.errorBudgetRemaining < 30
        ? "warn"
        : "ok";
  const burnTone: Tone =
    metrics.burnRate >= 2 ? "critical" : metrics.burnRate >= 1 ? "warn" : "ok";

  const exclusionColumns: Column<Exclusion>[] = [
    { key: "rule", label: "Rule", render: (row) => <span className="font-mono">{row.rule}</span> },
    { key: "removed", label: "Requests removed", align: "right", render: (row) => row.requestsRemoved.toLocaleString() },
    { key: "sliWithout", label: "SLI without the rule", align: "right", render: (row) => `${row.sliWithoutRule}%` },
  ];

  const ladderColumns: Column<BurnTier>[] = [
    { key: "window", label: "Window", render: (row) => row.window },
    { key: "burn", label: "Burn rate", align: "right", render: (row) => <span className="font-mono">{row.burn}</span> },
    {
      key: "state",
      label: "State",
      align: "right",
      render: (row) => (
        <Badge variant={row.fired ? "critical" : "ok"}>
          {row.fired ? "Fired" : "Not fired"}
        </Badge>
      ),
    },
  ];

  return (
    <div className="space-y-4">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <StatCard
          label="User-visible SLI"
          value={metrics.observedSli.toFixed(2)}
          unit="%"
          delta={`Target ${metrics.target}% · ${scenario.sli.shortWindow.window}`}
          tone={sliTone}
        />
        <StatCard
          label="Error budget remaining"
          value={metrics.errorBudgetRemaining.toFixed(1)}
          unit="%"
          delta={`${metrics.budgetConsumed.toFixed(0)}% of the 30-day budget consumed`}
          tone={budgetTone}
        />
        <StatCard
          label="Burn rate"
          value={metrics.burnRate.toFixed(1)}
          unit="x"
          delta={
            metrics.burnRate >= 1
              ? "Above the 1x burn threshold"
              : "Below the 1x burn threshold"
          }
          tone={burnTone}
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel
          title="Exclusions"
          subtitle="Noise removed before the SLI is computed"
          bodyClassName="p-0"
        >
          <DataTable
            columns={exclusionColumns}
            rows={scenario.sli.exclusions}
            rowKey={(row) => row.rule}
          />
        </Panel>

        <Panel
          title="Burn rate ladder"
          subtitle="Four windows, one SLO"
          bodyClassName="p-0"
        >
          <DataTable
            columns={ladderColumns}
            rows={scenario.sli.burnLadder}
            rowKey={(row) => row.window}
          />
        </Panel>
      </div>

      <Panel
        title="SLO"
        subtitle="Editable by the owner. The numbers above recompute as you type."
        actions={
          changed ? (
            <Button
              variant="ghost"
              onClick={() => setTargetInput(String(scenario.sli.target))}
              disabled={readOnly}
            >
              Reset
            </Button>
          ) : (
            <Badge variant="ok">Live</Badge>
          )
        }
      >
        <div className="flex flex-col gap-4 sm:flex-row sm:items-end">
          <label className="w-full sm:w-48">
            <span className="mb-1 block text-xs text-muted">Target</span>
            <span className="relative block">
              <input
                type="number"
                min={0}
                max={100}
                step={0.1}
                value={targetInput}
                onChange={(event) => setTargetInput(event.target.value)}
                disabled={readOnly}
                aria-invalid={!validTarget}
                className={cn(
                  "h-9 w-full rounded-control border bg-raised px-3 pr-8 text-sm tabular-nums text-ink focus:border-primary",
                  validTarget ? "border-line" : "border-critical"
                )}
              />
              <span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-xs text-muted">
                %
              </span>
            </span>
          </label>
          <p className="text-sm text-muted">
            {validTarget ? `${target.toFixed(1)}%` : "—"}{" "}
            {scenario.sli.description}
          </p>
        </div>
        {!validTarget && (
          <p className="mt-2 text-xs text-critical">
            Enter a target between 0 and 100. Showing the stored target of{" "}
            {scenario.sli.target}%.
          </p>
        )}
        <p className="mt-2 text-xs text-muted">
          SLI uses the {scenario.sli.shortWindow.window}; budget and burn use the{" "}
          {scenario.sli.longWindow.window}. Raising the target tightens the budget
          and increases burn immediately.
        </p>
      </Panel>
    </div>
  );
}

type AttributionCorrection = {
  object: string;
  field: string;
  oldValue: string;
  newValue: string;
};

export function AttributePanel({
  scenario,
  readOnly = false,
}: {
  scenario: Scenario;
  readOnly?: boolean;
}) {
  const [editing, setEditing] = useState(false);
  const [saved, setSaved] = useState(false);
  const [correction, setCorrection] = useState<AttributionCorrection | null>(null);
  const [draft, setDraft] = useState<AttributionCorrection>({
    object: scenario.attribution.object,
    field: scenario.attribution.field,
    oldValue: scenario.attribution.oldValue,
    newValue: scenario.attribution.newValue,
  });

  useEffect(() => {
    setEditing(false);
    setSaved(false);
    setCorrection(null);
  }, [scenario.id]);

  const cause = correction
    ? { ...scenario.attribution, ...correction }
    : scenario.attribution;
  const validDraft =
    draft.object.trim() !== "" &&
    draft.field.trim() !== "" &&
    draft.oldValue.trim() !== "" &&
    draft.newValue.trim() !== "";
  const fieldClass =
    "h-8 w-full rounded-control border border-line bg-raised px-2 text-xs text-ink placeholder:text-muted focus:border-primary";

  const openForm = () => {
    setDraft({
      object: cause.object,
      field: cause.field,
      oldValue: cause.oldValue,
      newValue: cause.newValue,
    });
    setSaved(false);
    setEditing(true);
  };

  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-5">
        <Panel
          title="Cause"
          subtitle="What changed, where, and when"
          className="lg:col-span-3"
          actions={
            <div className="flex items-center gap-2">
              <Badge variant={attributionState[cause.state].tone}>
                {attributionState[cause.state].label}
              </Badge>
              <Button
                variant="secondary"
                onClick={openForm}
                disabled={readOnly}
                title={
                  readOnly
                    ? "The API is unreachable; this session is read-only"
                    : undefined
                }
              >
                <Pencil size={13} aria-hidden="true" />
                Correct attribution
              </Button>
            </div>
          }
        >
          <p className="text-sm leading-6 text-ink">{cause.summary}</p>

          <dl className="mt-4 grid gap-x-6 gap-y-2 border-t border-line pt-3 text-xs sm:grid-cols-2">
            <div>
              <dt className="text-muted">Object</dt>
              <dd className="mt-1 font-medium">{cause.object}</dd>
            </div>
            <div>
              <dt className="text-muted">Commit</dt>
              <dd className="mt-1 font-mono text-ink">{cause.commit}</dd>
            </div>
            <div>
              <dt className="text-muted">Changed by</dt>
              <dd className="mt-1 font-medium">{cause.author}</dd>
            </div>
            <div>
              <dt className="text-muted">Field</dt>
              <dd className="mt-1 font-mono text-ink">{cause.field}</dd>
            </div>
            <div>
              <dt className="text-muted">When</dt>
              <dd className="mt-1">{cause.changedAt}</dd>
            </div>
            <div className="sm:col-span-2">
              <dt className="text-muted">Old value → new value</dt>
              <dd className="mt-1 font-mono text-ink">
                <span className="text-muted line-through">{cause.oldValue}</span>
                {" → "}
                <span className="text-critical">{cause.newValue}</span>
              </dd>
            </div>
          </dl>

          {cause.state !== "attributed" && cause.missing.length > 0 && (
            <div className="mt-4 rounded-control border border-line bg-raised/50 p-3">
              <p className="flex items-center gap-2 text-xs font-medium text-ink">
                <AlertTriangle size={13} className="text-warn" aria-hidden="true" />
                What is missing
              </p>
              <ul className="mt-2 space-y-2 text-xs leading-5 text-muted">
                {cause.missing.map((item) => (
                  <li key={item} className="flex gap-2">
                    <Minus size={12} className="mt-1 shrink-0" aria-hidden="true" />
                    <span>{item}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <CodeBlock
            label={
              cause.commit === "—" ? "untrusted input" : `commit ${cause.commit}`
            }
            className="mt-4"
          >
            {`${cause.field}:\n- ${cause.oldValue}\n+ ${cause.newValue}`}
          </CodeBlock>

          {editing && (
            <form
              className="mt-4 rounded-control border border-line bg-canvas p-3"
              onSubmit={(event) => {
                event.preventDefault();
                if (!validDraft) return;
                setCorrection(draft);
                setEditing(false);
                setSaved(true);
              }}
            >
              <p className="text-xs font-medium text-ink">Correct attribution</p>
              <p className="mt-1 text-[11px] text-muted">
                Fix the object, field or value pair. The state and evidence stay as
                recorded in this replay.
              </p>
              <div className="mt-3 grid gap-3 sm:grid-cols-2">
                <label>
                  <span className="mb-1 block text-[11px] text-muted">Object</span>
                  <input
                    value={draft.object}
                    onChange={(event) =>
                      setDraft({ ...draft, object: event.target.value })
                    }
                    className={fieldClass}
                  />
                </label>
                <label>
                  <span className="mb-1 block text-[11px] text-muted">Field</span>
                  <input
                    value={draft.field}
                    onChange={(event) =>
                      setDraft({ ...draft, field: event.target.value })
                    }
                    className={fieldClass}
                  />
                </label>
                <label>
                  <span className="mb-1 block text-[11px] text-muted">Old value</span>
                  <input
                    value={draft.oldValue}
                    onChange={(event) =>
                      setDraft({ ...draft, oldValue: event.target.value })
                    }
                    className={fieldClass}
                  />
                </label>
                <label>
                  <span className="mb-1 block text-[11px] text-muted">New value</span>
                  <input
                    value={draft.newValue}
                    onChange={(event) =>
                      setDraft({ ...draft, newValue: event.target.value })
                    }
                    className={fieldClass}
                  />
                </label>
              </div>
              <div className="mt-3 flex justify-end gap-2">
                <Button variant="ghost" onClick={() => setEditing(false)}>
                  Cancel
                </Button>
                <Button
                  variant="primary"
                  type="submit"
                  disabled={!validDraft || readOnly}
                >
                  Save correction
                </Button>
              </div>
            </form>
          )}

          {saved && !editing && (
            <p className="mt-3 flex items-center gap-2 text-xs text-ok">
              <CheckCircle2 size={13} aria-hidden="true" />
              Correction saved locally for this replay.
            </p>
          )}
        </Panel>

        <Panel
          title="Evidence"
          subtitle="Linked claims, not prose"
          className="lg:col-span-2"
          bodyClassName="p-0"
        >
          <ul className="divide-y divide-line/60">
            {cause.evidence.map((item) => {
              const meta = evidenceKind[item.kind];
              const Icon = meta.icon;
              return (
                <li key={item.label} className="px-4 py-3">
                  <div className="flex items-center justify-between gap-2">
                    <a
                      href={item.url}
                      target="_blank"
                      rel="noreferrer"
                      className="flex items-center gap-2 text-xs font-medium text-primary hover:underline"
                    >
                      <Icon size={13} aria-hidden="true" />
                      {item.label}
                    </a>
                    <Badge variant="unknown" icon={false}>
                      {meta.label}
                    </Badge>
                  </div>
                  <p className="mt-1 font-mono text-[11px] leading-5 text-muted">
                    {item.detail}
                  </p>
                </li>
              );
            })}
          </ul>
        </Panel>
      </div>

      <Panel
        title="Ruled out"
        subtitle="Alternatives the agent checked, and why they were dropped"
      >
        <ul className="space-y-3">
          {cause.ruledOut.map((item) => (
            <li key={item.hypothesis} className="flex gap-3">
              <Minus size={14} className="mt-1 shrink-0 text-muted" aria-hidden="true" />
              <div>
                <p className="text-sm text-ink">{item.hypothesis}</p>
                <p className="text-xs text-muted">{item.why}</p>
              </div>
            </li>
          ))}
        </ul>
      </Panel>
    </div>
  );
}

export function DecidePanel({
  scenario,
  kill,
  role,
  readOnly = false,
  requested,
  rejected,
  onRequestApproval,
  onReject,
}: {
  scenario: Scenario;
  kill: boolean;
  role: "SRE" | "Team lead" | "Owner";
  readOnly?: boolean;
  requested: boolean;
  rejected: boolean;
  onRequestApproval: () => void;
  onReject: () => void;
}) {
  const decide = scenario.decision;
  const blocked = decide.status === "blocked";
  const executed = decide.status === "executed";
  const simulated = decide.status === "simulated";
  const blockedChecks = decide.safetyChain.filter(
    (item) => item.status === "blocked"
  );
  const passedCount = decide.safetyChain.length - blockedChecks.length;
  const proposedStep =
    decide.plan.find((step) => step.classification !== "blocked") ??
    decide.plan[0];
  const [editing, setEditing] = useState(false);
  const [selectedLevel, setSelectedLevel] = useState(proposedStep.level);
  const [editedLevel, setEditedLevel] = useState<string | null>(null);
  const selectedStep =
    decide.plan.find((step) => step.level === selectedLevel) ?? proposedStep;
  const editedStep = editedLevel
    ? decide.plan.find((step) => step.level === editedLevel)
    : undefined;

  useEffect(() => {
    setEditing(false);
    setEditedLevel(null);
    setSelectedLevel(proposedStep.level);
  }, [scenario.id]);

  const approveBlockedReason = readOnly
    ? "The API is unreachable; this session is read-only."
    : kill
      ? "Kill switch engaged. Resume the agent before approving anything."
      : executed
      ? "This plan was already approved and executed."
      : rejected
        ? "You rejected this plan, so no action can run."
        : simulated
          ? "This is a simulated run; no production action can be approved."
          : blockedChecks.length > 0
            ? `${blockedChecks[0].check}: ${blockedChecks[0].detail}`
            : null;

  const planColumns: Column<PlanStep>[] = [
    {
      key: "level",
      label: "Ladder level",
      render: (row) => <span className="font-mono text-ink">{row.level}</span>,
    },
    { key: "action", label: "Action", render: (row) => row.action },
    {
      key: "classification",
      label: "Safety class",
      render: (row) => (
        <Badge variant={safetyClass[row.classification].tone}>
          {safetyClass[row.classification].label}
        </Badge>
      ),
    },
    {
      key: "idempotent",
      label: "Idempotency class",
      align: "right",
      render: (row) => (
        <span className={row.idempotent ? "text-muted" : "text-critical"}>
          {row.idempotent ? "Idempotent" : "Not idempotent"}
        </span>
      ),
    },
    {
      key: "reversible",
      label: "Reversible",
      align: "right",
      render: (row) => <BoolCell value={row.reversible} />,
    },
    {
      key: "blastRadius",
      label: "Blast radius",
      align: "right",
      render: (row) => <span className="text-muted">{row.blastRadius}</span>,
    },
  ];

  return (
    <div className="space-y-4">
      {blocked && blockedChecks.length > 0 && (
        <div className="rounded-panel border border-critical/40 bg-critical/10 p-4">
          <div className="flex items-start gap-3">
            <AlertTriangle
              size={20}
              className="mt-1 shrink-0 text-critical"
              aria-hidden="true"
            />
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-base font-semibold text-critical">
                  Rollback refused by the safety guard
                </h2>
                <Badge variant="critical">
                  {blockedChecks.length} guards blocked
                </Badge>
              </div>
              <p className="mt-1 text-sm leading-6 text-ink">
                <span className="font-medium">{blockedChecks[0].check}:</span>{" "}
                {blockedChecks[0].detail}
              </p>
              <p className="mt-1 text-xs leading-5 text-muted">
                No tool call was made. Wait for the 30-minute window to clear, then
                request owner approval; the guard re-runs every check before
                execution.
              </p>
            </div>
          </div>
        </div>
      )}

      <Panel
        title="Plan"
        subtitle="Ladder levels the agent considered, with the guard's safety class."
        bodyClassName="p-0"
      >
        <DataTable
          columns={planColumns}
          rows={decide.plan}
          rowKey={(row) => row.level}
        />
      </Panel>

      <div className="grid gap-4 lg:grid-cols-5">
        <Panel
          title="Safety chain"
          subtitle="Hard gates, checked in order before any tool call"
          className="lg:col-span-3"
          actions={
            <Badge variant={blockedChecks.length > 0 ? "critical" : "ok"}>
              {blockedChecks.length > 0
                ? `${blockedChecks.length} blocked`
                : "All passed"}
            </Badge>
          }
        >
          <div className="mb-4">
            <div className="flex gap-1" aria-hidden="true">
              {decide.safetyChain.map((item) => (
                <span
                  key={item.check}
                  className={cn(
                    "h-1 flex-1 rounded-control",
                    item.status === "pass" ? "bg-ok" : "bg-critical"
                  )}
                />
              ))}
            </div>
            <p className="mt-2 text-[11px] text-muted">
              {passedCount} of {decide.safetyChain.length} guards passed
            </p>
          </div>

          <ul className="divide-y divide-line/60">
            {decide.safetyChain.map((item, index) => {
              const pass = item.status === "pass";
              return (
                <li
                  key={item.check}
                  className={cn(
                    "flex items-start gap-3 py-3",
                    index === 0 && "pt-0",
                    index === decide.safetyChain.length - 1 && "pb-0",
                    !pass && "bg-critical/[0.04]"
                  )}
                >
                  <span className="mt-1 w-4 shrink-0 font-mono text-[11px] text-muted">
                    {String(index + 1).padStart(2, "0")}
                  </span>
                  <span
                    className={cn(
                      "mt-1 flex h-5 w-5 shrink-0 items-center justify-center rounded-full border",
                      pass
                        ? "border-ok/40 bg-ok/10 text-ok"
                        : "border-critical/40 bg-critical/10 text-critical"
                    )}
                  >
                    {pass ? (
                      <Check size={12} aria-hidden="true" />
                    ) : (
                      <X size={12} aria-hidden="true" />
                    )}
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <p className="text-sm font-medium text-ink">{item.check}</p>
                      <Badge variant={pass ? "ok" : "critical"}>
                        {pass ? "Pass" : "Blocked"}
                      </Badge>
                    </div>
                    <p className="mt-1 text-xs leading-5 text-muted">
                      {item.detail}
                    </p>
                  </div>
                </li>
              );
            })}
          </ul>
        </Panel>

        <Panel
          title="Decision"
          subtitle="The agent proposes; a human decides"
          className="lg:col-span-2"
        >
          <div
            className={cn(
              "flex items-start gap-3 rounded-control border p-3",
              blocked || simulated
                ? "border-critical/40 bg-canvas"
                : "border-ok/40 bg-ok/10"
            )}
          >
            {blocked || simulated ? (
              <AlertTriangle size={16} className="mt-1 shrink-0 text-critical" aria-hidden="true" />
            ) : (
              <ShieldCheck size={16} className="mt-1 shrink-0 text-ok" aria-hidden="true" />
            )}
            <p
              className={cn(
                "text-xs leading-5",
                blocked || simulated ? "text-critical" : "text-ok"
              )}
            >
              {decide.note}
            </p>
          </div>

          <div className="mt-4 flex flex-wrap gap-2">
            <span
              className="inline-flex"
              title={approveBlockedReason ?? "Approve and execute this plan"}
            >
              <Button
                variant="primary"
                disabled={approveBlockedReason !== null}
                title={approveBlockedReason ?? "Approve and execute this plan"}
              >
                <Check size={14} aria-hidden="true" />
                Approve
              </Button>
            </span>

            <Button
              variant="secondary"
              disabled={readOnly || executed || simulated || rejected || kill}
              onClick={() => {
                setSelectedLevel(editedLevel ?? proposedStep.level);
                setEditing(true);
              }}
            >
              <Pencil size={13} aria-hidden="true" />
              Edit
            </Button>

            <Button
              variant={blocked && !rejected ? "danger" : "ghost"}
              disabled={readOnly || !blocked || rejected || kill}
              onClick={onReject}
            >
              Reject
            </Button>

            {blocked && (
              <Button
                variant="secondary"
                onClick={onRequestApproval}
                disabled={readOnly || requested || rejected || kill}
              >
                {requested ? "Approval requested" : "Request owner approval"}
              </Button>
            )}
          </div>

          {approveBlockedReason && (
            <div
              className={cn(
                "mt-3 flex items-start gap-2 rounded-control border p-3 text-xs leading-5",
                blockedChecks.length > 0 || kill
                  ? "border-critical/30 bg-canvas text-critical"
                  : "border-line bg-raised/50 text-muted"
              )}
            >
              <AlertTriangle
                size={13}
                className="mt-1 shrink-0"
                aria-hidden="true"
              />
              <span>
                <span className="font-medium">Approve is disabled.</span>{" "}
                {approveBlockedReason}
              </span>
            </div>
          )}

          {editing && (
            <form
              className="mt-3 rounded-control border border-line bg-canvas p-3"
              onSubmit={(event) => {
                event.preventDefault();
                setEditedLevel(selectedLevel);
                setEditing(false);
              }}
            >
              <p className="text-xs font-medium text-ink">Edit proposal</p>
              <label className="mt-2 block">
                <span className="mb-1 block text-[11px] text-muted">
                  Ladder level
                </span>
                <select
                  value={selectedLevel}
                  onChange={(event) => setSelectedLevel(event.target.value)}
                  className="h-8 w-full rounded-control border border-line bg-raised px-2 text-xs text-ink focus:border-primary"
                >
                  {decide.plan.map((step) => (
                    <option key={step.level} value={step.level}>
                      {step.level} — {step.action}
                    </option>
                  ))}
                </select>
              </label>
              <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px] text-muted">
                <Badge
                  variant={safetyClass[selectedStep.classification].tone}
                >
                  {safetyClass[selectedStep.classification].label}
                </Badge>
                <span>{selectedStep.blastRadius}</span>
                <span aria-hidden="true">·</span>
                <span>
                  {selectedStep.idempotent ? "Idempotent" : "Not idempotent"}
                </span>
              </div>
              <div className="mt-3 flex justify-end gap-2">
                <Button variant="ghost" onClick={() => setEditing(false)}>
                  Cancel
                </Button>
                <Button variant="primary" type="submit" disabled={readOnly}>
                  Save edit
                </Button>
              </div>
            </form>
          )}

          {editedLevel && !editing && (
            <p className="mt-3 flex items-start gap-2 text-xs leading-5 text-info">
              <Info size={13} className="mt-1 shrink-0" aria-hidden="true" />
              <span>
                Proposal edited to{" "}
                <span className="font-mono">{editedLevel}</span>
                {editedStep ? ` — ${editedStep.action}` : ""}. The guard re-runs
                before execution.
              </span>
            </p>
          )}

          {blocked && requested && !rejected && (
            <p className="mt-3 flex items-start gap-2 text-xs text-info">
              <Info size={13} className="mt-1 shrink-0" aria-hidden="true" />
              Approval requested from the owner as {role}. The guard re-checks the
              30-minute window before anything runs.
            </p>
          )}

          {rejected && (
            <p className="mt-3 flex items-start gap-2 text-xs text-warn">
              <Info size={13} className="mt-1 shrink-0" aria-hidden="true" />
              Rejected by the owner. No action will run for this incident.
            </p>
          )}

          {kill && (
            <p className="mt-3 flex items-start gap-2 text-xs text-critical">
              <AlertTriangle size={13} className="mt-1 shrink-0" aria-hidden="true" />
              Kill switch engaged. All agent actions are halted.
            </p>
          )}

          {executed && (
            <p className="mt-3 text-xs text-muted">
              Executed at 14:31 with idempotency key{" "}
              <span className="font-mono text-ink">ledger-rollback-a91f2c4</span>.
              See Verify for the recovery check.
            </p>
          )}

          {simulated && (
            <p className="mt-3 text-xs text-muted">
              Simulated run: no production tool call was made, so approval is not
              available.
            </p>
          )}
        </Panel>
      </div>
    </div>
  );
}

export function VerifyPanel({
  scenario,
  closed,
  kill,
  readOnly = false,
  onClose,
}: {
  scenario: Scenario;
  closed: boolean;
  kill: boolean;
  readOnly?: boolean;
  onClose: () => void;
}) {
  const verify = scenario.verification;
  const canClose = verify.recovered && !closed && !kill && !readOnly;

  return (
    <div className="space-y-4">
      <Panel
        title="Recovery"
        subtitle={`${verify.metric} · target ${verify.target}${verify.unit}`}
        actions={
          <Button
            variant={closed ? "secondary" : "primary"}
            onClick={onClose}
            disabled={!canClose}
            title={
              readOnly
                ? "The API is unreachable; this session is read-only"
                : closed
                  ? "Incident already closed"
                  : kill
                    ? "Resume the agent before closing"
                    : verify.recovered
                      ? "Close and record the audit trail"
                      : "Close is disabled until recovery is verified"
            }
          >
            <Check size={14} aria-hidden="true" />
            {closed ? "Closed" : "Close incident"}
          </Button>
        }
      >
        <div className="mb-3 flex flex-wrap items-center gap-4 text-[11px] text-muted">
          <span className="inline-flex items-center gap-2">
            <span className="h-1 w-4 rounded-control bg-primary" aria-hidden="true" />
            {verify.metric}
          </span>
          <span className="inline-flex items-center gap-2">
            <span className="h-0 w-4 border-t border-dashed border-gold" aria-hidden="true" />
            Target {verify.target}
            {verify.unit}
          </span>
        </div>

        <LineChart
          data={verify.data}
          metric={verify.metric}
          unit={verify.unit}
          target={verify.target}
          domain={verify.domain}
        />

        <div className="mt-4 border-t border-line pt-3">
          <ul className="grid gap-3 sm:grid-cols-2">
            {verify.checks.map((row) => (
              <li key={row.label} className="flex items-start gap-3">
                {row.ok ? (
                  <CheckCircle2 size={15} className="mt-1 shrink-0 text-ok" aria-hidden="true" />
                ) : (
                  <XCircle size={15} className="mt-1 shrink-0 text-critical" aria-hidden="true" />
                )}
                <div>
                  <p className="text-sm text-ink">{row.label}</p>
                  <p className="text-xs text-muted">{row.detail}</p>
                </div>
                <Badge
                  variant={row.ok ? "ok" : "critical"}
                  className="ml-auto shrink-0"
                >
                  {row.ok ? "Verified" : "Not met"}
                </Badge>
              </li>
            ))}
          </ul>
          <p className="mt-4 text-xs text-muted">{verify.note}</p>
          {closed && (
            <p className="mt-2 flex items-center gap-2 text-xs text-ok">
              <CheckCircle2 size={13} aria-hidden="true" />
              Incident closed. The audit trail is final.
            </p>
          )}
          {kill && (
            <p className="mt-2 flex items-center gap-2 text-xs text-critical">
              <AlertTriangle size={13} aria-hidden="true" />
              Kill switch engaged. Closing is disabled.
            </p>
          )}
        </div>
      </Panel>
    </div>
  );
}
