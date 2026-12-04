import { useState, type ReactNode } from "react";
import {
  Badge,
  Button,
  CodeBlock,
  DataTable,
  LineChart,
  Panel,
  StatCard,
  Tabs,
  Timeline,
  type Column,
} from "../components/ui";
import type { Scenario } from "../mocks";
import { tokens } from "../theme";

function Section({
  title,
  hint,
  children,
}: {
  title: string;
  hint: string;
  children: ReactNode;
}) {
  return (
    <section className="space-y-3">
      <div>
        <h2 className="text-base font-medium">{title}</h2>
        <p className="mt-1 text-xs text-muted">{hint}</p>
      </div>
      {children}
    </section>
  );
}

interface SloRow {
  service: string;
  sli: number;
  budget: number;
  burn: number;
  state: "ok" | "warn" | "critical";
}

const sloRows: SloRow[] = [
  { service: "ledger-service", sli: 99.6, budget: 0, burn: 0.4, state: "ok" },
  { service: "invoice-api", sli: 97.2, budget: 42, burn: 3.1, state: "warn" },
  { service: "search-api", sli: 99.98, budget: 88, burn: 0.1, state: "ok" },
  { service: "checkout-api", sli: 91.4, budget: 3, burn: 11.8, state: "critical" },
];

const sloColumns: Column<SloRow>[] = [
  {
    key: "service",
    label: "Service",
    render: (row) => <span className="font-mono">{row.service}</span>,
  },
  {
    key: "sli",
    label: "SLI",
    align: "right",
    render: (row) => `${row.sli}%`,
  },
  {
    key: "budget",
    label: "Budget left",
    align: "right",
    render: (row) => `${row.budget}%`,
  },
  {
    key: "burn",
    label: "Burn rate",
    align: "right",
    render: (row) => `${row.burn.toFixed(1)}x`,
  },
  {
    key: "state",
    label: "State",
    align: "right",
    render: (row) => (
      <Badge
        variant={
          row.state === "ok" ? "ok" : row.state === "warn" ? "warn" : "critical"
        }
      >
        {row.state === "ok" ? "Within SLO" : row.state === "warn" ? "Warning" : "Critical"}
      </Badge>
    ),
  },
];

const tabs = [
  { id: "observe", label: "Observe" },
  { id: "attribute", label: "Attribute" },
  { id: "decide", label: "Decide" },
  { id: "verify", label: "Verify" },
];

const tabCopy: Record<string, string> = {
  observe: "Stat cards, exclusions and the burn ladder.",
  attribute: "Cause card, evidence and ruled-out alternatives.",
  decide: "Plan table and the safety chain. The most important screen.",
  verify: "Indicator chart, target line and the Close button.",
};

export function Styleguide({ scenario }: { scenario?: Scenario }) {
  const [tab, setTab] = useState("observe");

  return (
    <div className="space-y-10">
      <div>
        <h1 className="text-xl font-medium">Style guide</h1>
        <p className="mt-1 max-w-2xl text-sm text-muted">
          Every component and every state in one place. Colours, type and spacing
          come only from the theme tokens; the last section lists them.
        </p>
      </div>

      <Section
        title="Badges"
        hint="Five variants. Each one always pairs an icon with a text label."
      >
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant="critical">SEV-1 · critical</Badge>
          <Badge variant="warn">SEV-2 · warning</Badge>
          <Badge variant="ok">Verified</Badge>
          <Badge variant="info">Simulated</Badge>
          <Badge variant="unknown">UNATTRIBUTED</Badge>
        </div>
      </Section>

      <Section
        title="Buttons"
        hint="Primary, secondary and danger, plus the disabled state for each."
      >
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="primary">Approve</Button>
          <Button variant="secondary">Edit plan</Button>
          <Button variant="danger">Reject</Button>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="primary" disabled>
            Approve
          </Button>
          <Button variant="secondary" disabled>
            Edit plan
          </Button>
          <Button variant="danger" disabled>
            Reject
          </Button>
          <span className="text-xs text-muted">Disabled: no approval yet.</span>
        </div>
      </Section>

      <Section
        title="Panels"
        hint="10px radius, 1px border, no shadow. The header is optional."
      >
        <div className="grid gap-4 lg:grid-cols-2">
          <Panel
            title="Plan"
            subtitle="Ladder level 2: revert the pool-size commit"
            actions={<Badge variant="warn">Held</Badge>}
          >
            <p className="text-sm leading-6 text-ink">
              One service, reversible, idempotent. Body copy sits at 14px with
              muted secondary text.
            </p>
          </Panel>
          <Panel>
            <p className="text-sm leading-6 text-ink">
              A bare panel: no title, no actions, just a content area.
            </p>
          </Panel>
        </div>
      </Section>

      <Section
        title="Stat cards"
        hint="Large tabular number, unit, one line of context. Gold is reserved for a single highlight."
      >
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
          <StatCard
            label="Write success (5m)"
            value="99.6"
            unit="%"
            delta="+28.2 pts since rollback"
            tone="ok"
          />
          <StatCard
            label="Error budget remaining"
            value="42"
            unit="%"
            delta="58% consumed this month"
            tone="warn"
          />
          <StatCard
            label="Error budget remaining"
            value="0"
            unit="%"
            delta="Exhausted — 100% consumed"
            tone="critical"
          />
          <StatCard
            label="Recovery time"
            value="7"
            unit="min"
            delta="Fastest this month"
            tone="ok"
            highlight
          />
        </div>
      </Section>

      <Section
        title="Data table"
        hint="36px rows, 12px text, numbers right-aligned with tabular figures."
      >
        <Panel bodyClassName="p-0">
          <DataTable
            columns={sloColumns}
            rows={sloRows}
            rowKey={(row) => row.service}
          />
        </Panel>
      </Section>

      <Section
        title="Code block"
        hint="Monospace, 12px, for commit hashes, diffs and log lines."
      >
        <CodeBlock label="commit a91f2c4 · values-prod.yaml">
          {`spec:\n- connections:\n-   max: 40\n+ connections:\n+   max: 8`}
        </CodeBlock>
      </Section>

      <Section
        title="Tabs"
        hint="Active tab uses the primary underline. Click to change state."
      >
        <Tabs items={tabs} value={tab} onChange={setTab} />
        <p className="pt-3 text-sm text-muted">{tabCopy[tab]}</p>
      </Section>

      <Section
        title="Timeline"
        hint="Audit events. The dot colour matches the event tone; the text carries the meaning."
      >
        {scenario ? (
          <Panel>
            <Timeline events={scenario.auditHistory.slice(0, 5)} />
          </Panel>
        ) : (
          <p className="text-sm text-muted">
            Load an incident to see the audit timeline here.
          </p>
        )}
      </Section>

      <Section
        title="Line chart"
        hint="Metric line in primary, target line dashed in gold, fixed 256px chart height."
      >
        {scenario ? (
          <Panel
            title="Recovery"
            subtitle={`${scenario.verification.metric} · target ${scenario.verification.target}${scenario.verification.unit}`}
          >
            <LineChart
              data={scenario.verification.data}
              metric={scenario.verification.metric}
              unit={scenario.verification.unit}
              target={scenario.verification.target}
              domain={scenario.verification.domain}
            />
          </Panel>
        ) : (
          <p className="text-sm text-muted">
            Load an incident to see the recovery chart here.
          </p>
        )}
      </Section>

      <Section
        title="Theme tokens"
        hint="The same values live in tailwind.config.js and as CSS variables in index.css."
      >
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
          {Object.entries(tokens).map(([name, hex]) => (
            <div
              key={name}
              className="overflow-hidden rounded-control border border-line bg-surface"
            >
              <div
                className="h-10 border-b border-line"
                style={{ backgroundColor: hex }}
                aria-hidden="true"
              />
              <div className="px-2 py-2">
                <p className="text-xs text-ink">{name}</p>
                <p className="font-mono text-[11px] text-muted">{hex}</p>
              </div>
            </div>
          ))}
        </div>

        <div className="flex flex-wrap items-end gap-4 pt-2">
          <div>
            <div className="h-10 w-16 rounded-control border border-line bg-raised" />
            <p className="mt-1 text-[11px] text-muted">control · 6px</p>
          </div>
          <div>
            <div className="h-10 w-20 rounded-panel border border-line bg-raised" />
            <p className="mt-1 text-[11px] text-muted">panel · 10px</p>
          </div>
          <div>
            <div className="rounded-control border border-primary bg-primary/10 px-3 py-2 text-xs text-primary">
              Focus ring · 2px primary
            </div>
            <p className="mt-1 text-[11px] text-muted">outline-offset 2px</p>
          </div>
        </div>
      </Section>
    </div>
  );
}
