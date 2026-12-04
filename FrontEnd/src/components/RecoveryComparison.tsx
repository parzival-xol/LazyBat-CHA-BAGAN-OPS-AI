import { Badge, Panel } from './ui';
import type { Report } from '../live';

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' ? value as Record<string, unknown> : {};
}

export function RecoveryComparison({report, history}: {
  report: Report;
  history?: {kind: string; at: string; details: Record<string, unknown>}[];
}) {
  const run = report.reasoning;
  if (!run?.comparison || typeof run.comparison.recommendation !== 'string' || !Array.isArray(run.comparison.options)) {
    return report.scenario === 'F' ? <Panel title="Recovery comparison">No comparison has been recorded for this incident.</Panel> : null;
  }
  const {comparison, input} = run;
  const source = run.fallback === 'rules' || (run.adapter === 'llm' && run.status === 'NEEDS_REVIEW') ? 'Rules fallback' : run.adapter === 'llm' ? 'Ollama' : 'Rules';
  const evidence = input?.evidence ?? {};
  const changes = Object.entries(evidence).filter(([key]) => key.startsWith('change:')).map(([,v]) => record(v));
  const metric = Object.values(evidence).map(record).find(v => v.name === 'envoy_cluster_upstream_rq_pending_overflow');
  const span = record(evidence.span);
  const attrs = record(span.attributes);
  const log = record(evidence.log);
  const linked = span.span_kind === 'CLIENT' && attrs['http.response.status_code'] === 503 &&
    attrs.response_flags === 'UO' && typeof span.trace_id === 'string' && span.trace_id === log.trace_id && log.response_flags === 'UO';
  const messages = [...new Set(changes.filter(c => c.is_emergency && typeof c.message === 'string').map(c => String(c.message)))];
  const labels: Record<string,string> = {approve:'Approved', reject:'Rejected', approval_timed_out:'Approval timed out', plan_edited:'Plan edited'};
  const events = history?.filter(e => Object.prototype.hasOwnProperty.call(labels,e.kind)) ?? [];
  const timedOut = report.state === 'ESCALATED' && events.some(e => e.kind === 'approval_timed_out');
  const status = timedOut ? 'Escalated after timeout' : report.state === 'AWAITING_APPROVAL' ? 'Awaiting human approval' : report.state.replace(/_/g,' ').toLowerCase();
  const requested = typeof report.approval_requested_at === 'string' ? report.approval_requested_at : undefined;
  const timeline = [...(requested ? [{label:'Approval requested',at:requested}] : []), ...events.map(e => ({label:labels[e.kind],at:e.at}))].sort((a,b) => Date.parse(a.at)-Date.parse(b.at));
  return <Panel title="Recovery decision" subtitle={[source,run.model,run.status].filter(Boolean).join(' · ')}>
    <div className="space-y-4 text-sm">
      <div className="flex flex-wrap items-center gap-3">
        <h3 className="text-xl font-medium">Recommended · {comparison.recommendation.replace(/_/g,' ')}</h3>
        <Badge variant="warn">{status}</Badge>
        <strong>{report.executed === false ? 'No remediation executed' : report.executed ? 'Remediation executed' : 'Execution unknown'}</strong>
      </div>
      {run.failure && <p role="status">Model call failed: {run.failure}</p>}
      <div className="grid gap-4 border-y border-line py-4 sm:grid-cols-2">
        <div className="space-y-2"><h3 className="font-medium">Investigation evidence</h3>
          {changes.filter(c => typeof c.field === 'string').map((c,i) => <p key={i}><code className="break-all" title={String(c.field)}>{String(c.field).split('.').pop()}</code> · {String(c.previous_value)} → {String(c.current_value)}</p>)}
          {typeof metric?.value === 'number' && <p>{metric.value.toLocaleString()} pending-queue overflows.</p>}
          {linked && <p>The client span and proxy log share a trace for a 503 upstream overflow.</p>}
          {comparison.recommendation === 'rollback' && linked && typeof metric?.value === 'number' && metric.value > 0 &&
            changes.some(c => String(c.field).endsWith('.http1MaxPendingRequests') && Number(c.current_value) < Number(c.previous_value)) &&
            <p>Restoring the previous queue limit could relieve these rejections.</p>}
          {!changes.length && !metric && !linked && <p>Inspect the recorded comparison and its evidence below.</p>}
        </div>
        <div className="space-y-2"><h3 className="font-medium">Why approval was held</h3>
          {input?.approval_holds?.length ? <ul className="list-disc space-y-1 pl-5">{input.approval_holds.map(h => <li key={h.guard}>{h.reason}</li>)}</ul> : <p>{input ? 'No active hold at analysis time.' : 'Approval context unavailable.'}</p>}
          {messages.map(m => <p key={m} className="border-l-2 border-warn pl-2 text-muted">Change author’s explanation · {m}</p>)}
        </div>
      </div>
      {timeline.length > 0 && <div><h3 className="font-medium">Approval history</h3><ol className="mt-1 flex flex-wrap gap-x-5 gap-y-1">{timeline.map((e,i) => <li key={i}>{e.label} · <time dateTime={e.at}>{new Date(e.at).toLocaleTimeString()}</time></li>)}</ol></div>}
      <details><summary className="cursor-pointer font-medium">Read the exact reasoning and cited evidence</summary>
        {comparison.options.map(option => <div key={option.action} className="mt-3">
          <h4 className="font-medium">{option.action.replace(/_/g,' ')}</h4><p>{option.rationale}</p>
          {option.evidence_ids.map(id => <details key={id} className="ml-3"><summary className="cursor-pointer">{id}</summary>
            <pre className="overflow-auto whitespace-pre-wrap break-words text-xs">{JSON.stringify(evidence[id] ?? 'Evidence missing from saved input',null,2)}</pre>
          </details>)}
        </div>)}<p className="mt-3"><strong>Uncertainty</strong> · {comparison.uncertainty}</p>
      </details>
    </div>
  </Panel>;
}
