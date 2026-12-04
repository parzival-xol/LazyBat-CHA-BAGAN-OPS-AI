import { AlertTriangle } from "lucide-react";
import type { ApiInstance, PlatformHealth } from "../mocks";
import type { Tone } from "../theme";
import { Badge, DataTable, Panel, type Column } from "../components/ui";

type Instance = ApiInstance;

const statusLabel: Record<Tone, string> = {
  ok: "Healthy",
  warn: "Degraded",
  critical: "Down",
  info: "Info",
  unknown: "Unknown",
};

export function HealthView({
  health,
  kill,
}: {
  health: PlatformHealth;
  kill: boolean;
}) {
  const upCount = health.instances.filter((row) => row.status === "ok").length;
  const downInstances = health.instances.filter(
    (row) => row.status === "critical"
  );
  const firingCount = health.alerts.filter(
    (alert) => alert.state === "Firing"
  ).length;
  const clearedCount = health.alerts.length - firingCount;
  const degraded =
    downInstances.length > 0 ||
    health.queue.status !== "ok" ||
    health.worker.status !== "ok" ||
    firingCount > 0;

  const instanceColumns: Column<Instance>[] = [
    {
      key: "name",
      label: "Instance",
      render: (row) => <span className="font-mono text-ink">{row.name}</span>,
    },
    {
      key: "status",
      label: "Status",
      render: (row) => <Badge variant={row.status}>{statusLabel[row.status]}</Badge>,
    },
    {
      key: "p95",
      label: "p95 latency",
      align: "right",
      render: (row) => <span className="font-mono">{row.p95}</span>,
    },
    {
      key: "rps",
      label: "Requests",
      align: "right",
      render: (row) => <span className="font-mono text-muted">{row.rps}</span>,
    },
    {
      key: "note",
      label: "Note",
      align: "right",
      render: (row) => <span className="text-muted">{row.note}</span>,
    },
  ];

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-medium">Health</h1>
        <p className="mt-1 text-sm text-muted">
          The machinery behind the agent: one worker, one queue, two API
          instances.
        </p>
      </div>

      {degraded && (
        <div className="rounded-panel border border-warn/40 bg-warn/10 p-4">
          <div className="flex items-start gap-3">
            <AlertTriangle
              size={20}
              className="mt-1 shrink-0 text-warn"
              aria-hidden="true"
            />
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-base font-semibold text-warn">
                  Degraded mode
                </h2>
                <Badge variant="warn">{firingCount} firing</Badge>
              </div>
              <p className="mt-1 text-sm leading-6 text-ink">
                {downInstances.length > 0
                  ? `${downInstances.length} of ${health.instances.length} API instances ${
                      downInstances.length === 1 ? "is" : "are"
                    } down.`
                  : "API capacity is reduced."}{" "}
                The approval queue is backed up. Traffic is failing over to the
                healthy instance; new tool calls wait in the queue.
              </p>
            </div>
          </div>
        </div>
      )}

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <Panel title="Worker" subtitle={health.worker.name}>
          <div className="flex items-center justify-between">
            <Badge variant={kill ? "critical" : health.worker.status}>
              {kill ? "Halted" : statusLabel[health.worker.status]}
            </Badge>
            <span className="font-mono text-[11px] text-muted">
              v{health.worker.version}
            </span>
          </div>
          <dl className="mt-3 space-y-2 text-xs">
            <div className="flex justify-between">
              <dt className="text-muted">Last heartbeat</dt>
              <dd className="font-mono">{health.worker.lastHeartbeat}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-muted">Uptime</dt>
              <dd className="font-mono">{health.worker.uptime}</dd>
            </div>
          </dl>
        </Panel>

        <Panel title="Queue" subtitle={health.queue.name}>
          <div className="flex items-center justify-between">
            <p className="text-[24px] font-semibold leading-none tabular-nums">
              {health.queue.depth}
            </p>
            <Badge variant={health.queue.status}>
              {statusLabel[health.queue.status]}
            </Badge>
          </div>
          <dl className="mt-3 space-y-2 text-xs">
            <div className="flex justify-between">
              <dt className="text-muted">Consumers</dt>
              <dd className="font-mono">{health.queue.consumers}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-muted">Oldest item</dt>
              <dd className="font-mono">{health.queue.oldestItemAge}</dd>
            </div>
          </dl>
        </Panel>

        <Panel
          title="Alerts"
          subtitle="Firing and cleared"
          className="sm:col-span-2 lg:col-span-1"
        >
          <div className="flex items-center justify-between">
            <p className="text-[24px] font-semibold leading-none tabular-nums">
              {health.alerts.length}
            </p>
            <Badge variant={firingCount > 0 ? "critical" : "ok"}>
              {firingCount} firing
            </Badge>
          </div>
          <p className="mt-3 text-xs text-muted">
            {clearedCount} cleared. Every state is listed below.
          </p>
        </Panel>
      </div>

      <Panel
        title="API instances"
        subtitle="Two instances behind the load balancer"
        actions={
          <div className="flex items-center gap-2">
            <Badge variant="ok">{upCount} up</Badge>
            {downInstances.length > 0 && (
              <Badge variant="critical">{downInstances.length} down</Badge>
            )}
          </div>
        }
        bodyClassName="p-0"
      >
        <DataTable
          columns={instanceColumns}
          rows={health.instances}
          rowKey={(row) => row.name}
        />
      </Panel>

      <Panel title="Alerts" subtitle="Firing and cleared" bodyClassName="p-0">
        <ul className="divide-y divide-line/60">
          {health.alerts.map((alert) => (
            <li
              key={alert.title}
              className="flex flex-wrap items-center gap-3 px-4 py-3"
            >
              <Badge variant={alert.state === "Firing" ? alert.tone : "ok"}>
                {alert.state}
              </Badge>
              <div className="min-w-0 flex-1">
                <p className="text-sm text-ink">{alert.title}</p>
                <p className="text-xs text-muted">{alert.detail}</p>
              </div>
            </li>
          ))}
        </ul>
      </Panel>
    </div>
  );
}
