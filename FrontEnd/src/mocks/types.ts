import type { Tone } from "../theme";

/**
 * Domain types shared by the API and the UI: one scenario payload per replay,
 * plus one platform-health payload.
 */

export type ScenarioId = "A" | "F" | "Q";
export type Severity = "SEV-1" | "SEV-2" | "SEV-3";
export type MascotState = "idle" | "working" | "droop";

export type AttributionState = "attributed" | "correlated" | "unattributed";
export type EvidenceKind = "metric" | "log" | "trace";
export type DecisionStatus = "executed" | "blocked" | "simulated";
export type SafetyClass = "safe" | "needs_approval" | "blocked";
export type SafetyStatus = "pass" | "blocked";
export type AlertState = "Firing" | "Cleared";

export interface Incident {
  id: string;
  title: string;
  severity: Severity;
  service: string;
  owner: string;
  opened: string;
  duration: string;
  description: string;
}

export interface AgentStatus {
  state: MascotState;
  caption: string;
}

export interface Stat {
  label: string;
  value: string;
  unit?: string;
  delta: string;
  tone: Tone;
}

export interface Exclusion {
  rule: string;
  requestsRemoved: number;
  sliWithoutRule: number;
}

export interface BurnTier {
  window: string;
  burn: string;
  fired: boolean;
}

/** A raw sample window: the numbers behind the SLI are computed from these. */
export interface SampleWindow {
  window: string;
  requests: number;
  failures: number;
}

/** SLI snapshot: editable target, raw windows, noise removed and the burn ladder. */
export interface SliReport {
  target: number;
  description: string;
  shortWindow: SampleWindow;
  longWindow: SampleWindow;
  exclusions: Exclusion[];
  burnLadder: [BurnTier, BurnTier, BurnTier, BurnTier];
}

export interface EvidenceLink {
  label: string;
  kind: EvidenceKind;
  detail: string;
  url: string;
}

export interface RuledOut {
  hypothesis: string;
  why: string;
}

/** What changed, with a commit-facing old/new pair and the evidence behind it. */
export interface Attribution {
  object: string;
  field: string;
  oldValue: string;
  newValue: string;
  commit: string;
  author: string;
  changedAt: string;
  summary: string;
  evidence: EvidenceLink[];
  ruledOut: RuledOut[];
  state: AttributionState;
  missing: string[];
}

/** One rung of the remediation ladder, with its safety classification. */
export interface PlanStep {
  level: string;
  action: string;
  classification: SafetyClass;
  idempotent: boolean;
  reversible: boolean;
  blastRadius: string;
}

export interface SafetyCheck {
  check: string;
  detail: string;
  status: SafetyStatus;
}

export interface DecisionReport {
  status: DecisionStatus;
  summary: string;
  note: string;
  plan: PlanStep[];
  safetyChain: SafetyCheck[];
}

export interface VerificationCheck {
  label: string;
  detail: string;
  ok: boolean;
}

export interface Verification {
  metric: string;
  unit: string;
  target: number;
  domain: [number, number];
  data: { t: string; value: number }[];
  checks: VerificationCheck[];
  recovered: boolean;
  note: string;
}

export interface AuditEvent {
  time: string;
  actor: string;
  actorKind: "Agent" | "Guard" | "Owner" | "System";
  verb: string;
  detail: string;
  tone: Tone;
}

export interface Scenario {
  id: ScenarioId;
  name: string;
  tagline: string;
  incident: Incident;
  agent: AgentStatus;
  sli: SliReport;
  attribution: Attribution;
  decision: DecisionReport;
  verification: Verification;
  auditHistory: AuditEvent[];
}

export interface WorkerHealth {
  name: string;
  status: Tone;
  lastHeartbeat: string;
  version: string;
  uptime: string;
}

export interface QueueHealth {
  name: string;
  depth: number;
  consumers: number;
  oldestItemAge: string;
  status: Tone;
}

export interface ApiInstance {
  name: string;
  status: Tone;
  p95: string;
  rps: string;
  note: string;
}

export interface PlatformAlert {
  title: string;
  tone: Tone;
  state: AlertState;
  detail: string;
}

export interface PlatformHealth {
  worker: WorkerHealth;
  queue: QueueHealth;
  instances: ApiInstance[];
  alerts: PlatformAlert[];
}
