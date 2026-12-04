import { useCallback, useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { RecoveryComparison } from './components/RecoveryComparison';
import { Sidebar } from './components/Sidebar';
import { TopBar, type Role } from './components/TopBar';
import { Badge, Button, Panel, StatCard, Tabs } from './components/ui';
import { command, headline, request, reviewedFields, startPolling, type Controls, type Platform, type Report } from './live';

const BASE = (import.meta.env.VITE_API_BASE_URL ?? '/api').replace(/\/+$/, '');
const CACHE = 'cha-bagan:backend-snapshot:v2';
interface AuditEvent {
  id: number; kind: string; at: string; details: Record<string, unknown>;
  snapshot?: {state: string; agent?: {trajectory?: Record<string, unknown>[]}};
}
interface Snapshot { reports: Report[]; scenarios: string[]; platform: Platform; detail?: Report; controls?: Controls; history?: AuditEvent[]; savedAt: string }
function cached(): Snapshot | null {
  try { const value = JSON.parse(localStorage.getItem(CACHE) ?? 'null'); return value && Array.isArray(value.reports) && Array.isArray(value.scenarios) && value.platform && typeof value.savedAt === 'string' ? value : null; } catch { return null; }
}
function Json({value}: {value: unknown}) { return <pre className="max-h-[540px] overflow-auto whitespace-pre-wrap break-all text-xs leading-5">{JSON.stringify(value ?? {status:'Not observed'}, null, 2)}</pre>; }
const inputClass = 'rounded-control border border-line bg-raised px-3 py-2 text-sm text-ink';
const stages = ['observe','attribute','decide','verify'].map(id => ({id, label:id[0].toUpperCase()+id.slice(1)}));

export default function App() {
  const location = useLocation();
  return <LiveApp key={location.pathname} />;
}

function LiveApp() {
  const navigate = useNavigate();
  const location = useLocation();
  const selected = Number(location.pathname.match(/^\/incidents\/(\d+)$/)?.[1]) || null;
  const [snapshot, setSnapshot] = useState<Snapshot | null>(cached);
  const [offline, setOffline] = useState(true);
  const [message, setMessage] = useState('');
  const [connectionError, setConnectionError] = useState('');
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  const sequence = useRef(0);
  const retry = useRef<{signature: string; key: string} | null>(null);
  const [role, setRole] = useState<Role>('SRE');
  const [actor, setActor] = useState('');
  const [reason, setReason] = useState('');
  const [scenario, setScenario] = useState('A');
  const [tab, setTab] = useState(new URLSearchParams(location.search).get('tab') === 'decide' ? 'decide' : 'observe');
  const [eventIndex, setEventIndex] = useState(0);
  const event = snapshot?.history?.[eventIndex];
  const trajectory = event?.snapshot?.agent?.trajectory;
  const [action, setAction] = useState('verify');
  const [extra, setExtra] = useState('{}');
  const refresh = useCallback(async () => {
    const version = ++sequence.current;
    try {
      const [reports, scenarios, platform, detail, controls, history] = await Promise.all([
        request<Report[]>(BASE,'/incidents'), request<string[]>(BASE,'/scenarios'), request<Platform>(BASE,'/platform'),
        selected ? request<Report>(BASE,`/incidents/${selected}`) : undefined,
        selected ? request<Controls>(BASE,`/incidents/${selected}/controls`) : undefined,
        selected ? request<AuditEvent[]>(BASE,`/incidents/${selected}/history`) : undefined,
      ]);
      if (version !== sequence.current) return;
      if (!Array.isArray(reports) || !reports.every(r => Number.isInteger(r.report_id) && typeof r.state === 'string') || !Array.isArray(scenarios) || !platform.worker || !platform.queue) throw new Error('Unexpected backend response');
      const value = {reports, scenarios, platform, detail, controls, history, savedAt:new Date().toISOString()};
      setSnapshot(value); setOffline(false); setConnectionError('');
      try { localStorage.setItem(CACHE,JSON.stringify(value)); } catch { /* Cache failure must not interrupt live operation. */ }
    } catch(error) { if (version === sequence.current) { setOffline(true); setConnectionError(String(error)); } }
  }, [selected]);
  useEffect(() => {
    const stop = startPolling(async () => { if (!busyRef.current) await refresh(); });
    return () => { stop(); sequence.current++; };
  },[refresh]);
  const report = snapshot?.detail?.report_id === selected ? snapshot.detail : undefined;
  const controls = report ? snapshot?.controls : undefined;
  const canReview = role === 'Owner' || role === 'Team lead';
  const orderedReports = [...(snapshot?.reports ?? [])].sort((a,b) => a.report_id-b.report_id);
  const kill = controls?.kill_switch ?? false;
  const disabled = offline || busy || !report || !controls;
  const perform = async (fn: () => Promise<unknown>) => {
    if (busyRef.current) return;
    busyRef.current = true; setBusy(true); sequence.current++;
    try { await fn(); setMessage('Backend accepted the request. Worker actions remain queued until processed.'); await refresh(); }
    catch(error) { setMessage(String(error)); await refresh(); }
    finally { busyRef.current = false; setBusy(false); }
  };
  const send = (name: string, fields: Record<string,unknown> = {}) => perform(async () => {
    if (!report) throw new Error('Open an incident first.');
    const identity = {actor, role:role === 'Owner' ? 'service-owner' : role === 'Team lead' ? 'team-lead' : 'operator', reason};
    const payload = reviewedFields(report,name,fields);
    const signature = JSON.stringify([report.report_id,name,identity,payload]);
    if (retry.current?.signature !== signature) retry.current = {signature,key:crypto.randomUUID()};
    await command(BASE,report.report_id,name,identity,payload,retry.current.key);
    retry.current = null;
  });
  const open = (id: string) => {setTab('observe');navigate(`/incidents/${id}`);};
  const metrics = report ? headline(report) : null;
  const showHealth = location.pathname === '/health';
  const showHistory = location.pathname === '/history';
  return <div className="min-h-screen"><Sidebar /><div className="flex min-h-screen flex-col lg:pl-60">
    <TopBar scenarios={orderedReports.map(r => ({id:String(r.report_id),name:`#${r.report_id} · ${r.scenario} · ${r.state}`}))} scenarioId={selected ? String(selected) : null} onScenario={open} role={role} onRole={setRole} kill={kill} onKill={() => void send('controls',{kill_switch:!kill})} readOnly={disabled || !canReview} level={controls?.level ?? 'Unknown'} controlDisabledReason={offline ? 'Backend unavailable; cached evidence is read-only' : !report ? 'Open an incident first' : !canReview ? 'Team lead or service owner required' : busy ? 'A command is in progress' : undefined} />
    <main className="mx-auto w-full max-w-[1280px] flex-1 min-w-0 space-y-4 px-4 py-4 sm:px-6 sm:py-6">
      <nav className="flex gap-2 lg:hidden" aria-label="Main">{['incidents','history','health'].map(page => <Button key={page} aria-current={location.pathname.startsWith("/"+page) ? "page" : undefined} variant={location.pathname.startsWith("/"+page) ? "primary" : "secondary"} onClick={() => navigate(`/${page}`)}>{page}</Button>)}</nav>
      <div className="flex flex-wrap items-center gap-3 text-xs text-muted"><span>{offline ? 'Read-only: backend unavailable; cached evidence only.' : 'Connected · refresh every 5 seconds'} {snapshot && `Last successful read ${new Date(snapshot.savedAt).toLocaleTimeString()}`}</span><Button variant="secondary" disabled={busy} onClick={() => void refresh()}>Refresh</Button></div>
      {connectionError && <p role="alert" className="text-warn">{connectionError}</p>}
      {message && <p role="status" className="rounded-control border border-line bg-surface p-3 text-sm">{message}</p>}
      {kill && <p role="alert" className="text-critical">Backend kill switch engaged. Agent write actions are held.</p>}
      {!snapshot ? <Panel title="Connecting"><p>Waiting for incident and platform APIs.</p></Panel> : showHealth ? <>
        <h1 className="text-xl font-medium">Platform health</h1>
        <div className="grid gap-4 sm:grid-cols-3"><StatCard label="Worker" value={snapshot.platform.worker.healthy ? 'Healthy' : 'Stalled'} delta={snapshot.platform.worker.heartbeat ? new Date(typeof snapshot.platform.worker.heartbeat === 'number' ? snapshot.platform.worker.heartbeat * 1000 : snapshot.platform.worker.heartbeat).toLocaleString() : 'No heartbeat'} tone={snapshot.platform.worker.healthy ? 'ok' : 'critical'} /><StatCard label="Queue" value={String(snapshot.platform.queue.depth)} delta={`Oldest ${snapshot.platform.queue.oldest_age_seconds.toFixed(1)}s`} tone="info" /><StatCard label="Dependencies" value={snapshot.platform.mode} delta="Runtime observations and provenance below" tone="info" /></div>
        <Panel title="Alerts">{Object.entries(snapshot.platform.alerts).map(([name,a]) => <p key={name} className="mb-2"><Badge variant={a.firing ? 'critical' : 'ok'}>{a.firing ? 'Firing' : 'Clear'}</Badge> {name}: {a.condition}</p>)}</Panel><Panel title="Measured platform status" subtitle="Per-instance capacity is unknown unless supplied by runtime observations."><Json value={snapshot.platform} /></Panel>
      </> : showHistory ? <><h1 className="text-xl font-medium">History</h1><p>Select an incident to view its durable event journal.</p>{snapshot.reports.map(r => <Button key={r.report_id} variant="secondary" onClick={() => open(String(r.report_id))}>#{r.report_id} · {r.scenario}</Button>)}</> : !selected ? <>
        <h1 className="text-xl font-medium">Incidents</h1>
        <Panel title="Create a fixture replay" subtitle="Creates a persisted incident; this does not claim a live customer outage."><div className="flex flex-wrap items-end gap-3"><label>Scenario <select aria-label="Replay scenario" className={inputClass} value={scenario} onChange={e => setScenario(e.target.value)}>{snapshot.scenarios.map(s => <option key={s}>{s}</option>)}</select></label><Button variant="primary" disabled={offline || busy} onClick={() => void perform(async () => { const r=await request<Report>(BASE,'/incidents',{scenario});open(String(r.report_id)); })}>Create incident</Button></div></Panel>
        <Panel title="Persisted incidents">{!snapshot.reports.length && <p>No incidents yet. Create a replay above.</p>}<div className="space-y-3">{snapshot.reports.map(r => <div key={r.report_id} className="flex flex-wrap items-center gap-3 border-b border-line pb-3"><Badge variant={r.state === 'CLOSED' ? 'ok' : 'warn'}>{r.state}</Badge><Button variant="ghost" onClick={() => open(String(r.report_id))}>#{r.report_id} · Scenario {r.scenario}</Button><span className="text-sm text-muted">{headline(r).sli} customer SLI · {r.mechanism ?? r.reason ?? 'Evidence review required'}</span></div>)}</div></Panel>
      </> : !report ? <Panel title="Loading incident"><p>Waiting for this incident's evidence and controls.</p></Panel> : <>
        <Button variant="ghost" onClick={() => navigate('/incidents')}>← Incidents</Button>
        <div><h1 className="text-xl font-medium">#{report.report_id} · Scenario {report.scenario}</h1><div className="my-2"><Badge variant={report.state === 'CLOSED' ? 'ok' : 'warn'}>{report.state}</Badge> <span className="text-xs text-muted">{report.severity ?? 'Severity unknown'} · Autonomy {controls?.level ?? 'Unknown'}</span></div><p className="text-sm text-muted">{report.mechanism ?? report.reason}</p></div>
        <Tabs items={stages} value={tab} onChange={setTab} />
        {tab === 'decide' && <RecoveryComparison report={report} history={snapshot.history} />}
        <Panel title="Operator identity" subtitle="Local demonstration roles; this UI does not authenticate the named operator."><div className="grid gap-3 sm:grid-cols-2"><label className="text-xs">Name<input aria-label="Operator name" className={`${inputClass} mt-1 w-full`} value={actor} onChange={e => setActor(e.target.value)} /></label><label className="text-xs">Rationale<input aria-label="Command rationale" className={`${inputClass} mt-1 w-full`} value={reason} onChange={e => setReason(e.target.value)} /></label></div></Panel>

        {tab === 'observe' && <><div className="grid gap-4 sm:grid-cols-3"><StatCard label="Customer SLI" value={metrics!.sli} delta={report.impact?.reason ?? 'Configured exclusions applied by backend'} tone="info" /><StatCard label="5m burn" value={metrics!.burn} delta="Unknown when complete edge counters are absent" tone="info" /><StatCard label="Objective" value={report.impact?.objective ? `${report.impact.objective*100}%` : 'Unknown'} delta="Rolling budget coverage is explicit below" tone="info" /></div><div className="grid gap-4 sm:grid-cols-2">
          <StatCard label="Canary health" value={typeof report.impact?.canary_health?.success_rate === 'number' ? (100*report.impact.canary_health.success_rate).toFixed(2)+'%' : 'Unknown'} delta={typeof report.impact?.canary_health?.successful_requests === 'number' ? report.impact.canary_health.successful_requests+' successful / '+report.impact.canary_health.requests+' canary requests' : 'Canary counters unavailable'} tone="info" />
          <StatCard label="Request shed rate" value={typeof report.impact?.shed_rate === 'number' ? (100*report.impact.shed_rate).toFixed(2)+'%' : 'Unknown'} delta={typeof report.impact?.observed_requests === 'number' ? report.impact.shed_requests+' shed / '+report.impact.observed_requests+' first attempts' : 'First-attempt denominator unavailable'} tone="info" />
        </div><Panel title="Impact and service indicators"><Json value={{impact:report.impact,services:report.service_indicators,blast_radius:report.blast_radius,exclusions:report.exclusions}} /></Panel><Panel title="SLO evaluation and budget" subtitle="Paired tiers and incomplete coverage come directly from the backend."><Json value={{evaluation:report.slo_evaluation,budget:report.error_budget,latency:report.latency,availability:report.availability}} /></Panel></>}
        {tab === 'attribute' && <><Panel title="Attribution">{typeof report.discriminator === 'string' && <p className="mb-3"><strong>Discriminator</strong> · {report.discriminator}</p>}<Json value={{attribution:report.attribution,candidates:report.candidates,source_reads:report.source_reads,searched_sources:report.searched_sources,mesh_exonerated:report.mesh_exonerated,dependency:report.dependency,incident_groups:report.incident_groups,evidence_gaps:report.evidence_gaps,reason:report.reason}} /></Panel><Panel title="Source evidence"><Json value={report.evidence_bundle ?? report.input_sources} /></Panel></>}
        {tab === 'decide' && <>{Boolean(report.learning) && <Panel title="Prior operator correction"><Json value={{decision:report.learning,corrections:report.operator_corrections}} /></Panel>}<Panel title="Reviewed plan" subtitle="Approval covers this exact digest. Execution is a separate queued request."><Json value={{proposal:report.proposal,digest:report.plan_digest,refusal:report.refusal,dispatch:report.dispatch,git_saga:report.git_saga,provider_observation:report.provider_observation}} /><div className="mt-3 flex flex-wrap gap-2"><Button variant="primary" disabled={disabled || !canReview || report.state !== 'AWAITING_APPROVAL' || Boolean(report.git_saga)} onClick={() => void send('approve')}>Approve</Button><Button variant="danger" disabled={disabled || !canReview || report.state !== 'AWAITING_APPROVAL' || Boolean(report.git_saga)} onClick={() => void send('reject')}>Reject</Button><Button variant="primary" disabled={disabled || kill || report.state !== 'APPROVED' || Boolean(report.git_saga)} onClick={() => void send('execute')}>Execute approved plan</Button><Button variant="secondary" disabled={disabled || kill} onClick={() => void send('run-agent')}>Run bounded agent</Button></div></Panel><Panel title="Operator controls"><div className="flex flex-wrap gap-2">{['L0','L1','L2','L3'].map(level => <Button key={level} variant={controls?.level === level ? "primary" : "secondary"} aria-pressed={controls?.level === level} disabled={disabled || !canReview} onClick={() => void send('controls',{level})}>{level}</Button>)}<Button variant="secondary" aria-pressed={Boolean(controls?.takeover)} disabled={disabled || !canReview} onClick={() => void send('controls',{takeover:!controls?.takeover})}>{controls?.takeover ? 'Release takeover' : 'Take over'}</Button></div><Json value={{controls,agent:report.agent}} /></Panel></>}
        {tab === 'verify' && <Panel title="Customer recovery" subtitle="Configuration restoration alone cannot close an incident."><Json value={{verification:report.verification,git_verification:report.git_verification,simulation:report.simulation,follow_up:report.follow_up,follow_up_digest:report.follow_up_digest,budget_consumption:report.budget_consumption}} /><Button variant="primary" disabled={disabled || kill || report.state !== 'READY_TO_CLOSE'} onClick={() => void send('close')}>Close verified incident</Button></Panel>}
        <Panel title="Evidence and plan commands" subtitle="Supply JSON fields for the selected command. Backend validation, roles and guardrails apply."><div className="space-y-3"><label className="block text-xs">Command<select aria-label="Backend command" className={`${inputClass} ml-3`} value={action} onChange={e => {setAction(e.target.value);setExtra(e.target.value === 'edit-plan' ? JSON.stringify({proposal:report.proposal},null,2) : '{}');}}>{['verify','run-agent','edit-plan','recompute','confirm-attribution','correct-attribution','plan-git','open-pr','observe-git','git-event','plan-follow-up','approve-follow-up','reject-follow-up','execute-follow-up','undo-follow-up','undo-refresh'].map(a => <option key={a}>{a}</option>)}</select></label><label className="block text-xs">Command fields<textarea aria-label="Command JSON" className={`${inputClass} mt-1 min-h-28 w-full font-mono`} value={extra} onChange={e => setExtra(e.target.value)} /></label><p className="text-xs text-muted">verify: {'{"observation":{...fresh counters, configuration and window...}}'} · recompute: {'{"objective":0.999}'} · plan-git: {'{"field":"attributed field"}'}</p><Button variant="primary" disabled={disabled} onClick={() => {try {const fields=JSON.parse(extra);if (!fields || Array.isArray(fields) || typeof fields !== 'object') throw new Error('Command fields must be a JSON object');void send(action,fields);} catch(error) {setMessage(String(error));}}}>Send command</Button></div></Panel>
        <Panel title="Trajectory replay">
          {event ? <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-3">
              <Button variant="secondary" disabled={eventIndex === 0} onClick={() => setEventIndex(i => i-1)}>Previous event</Button>
              <span>Event {eventIndex+1} of {snapshot.history?.length}</span>
              <Button variant="secondary" disabled={eventIndex+1 >= (snapshot.history?.length ?? 0)} onClick={() => setEventIndex(i => i+1)}>Next event</Button>
            </div>
            <h3 className="font-medium">{event.kind} · {event.snapshot?.state}</h3>
            <p className="text-xs text-muted">{event.at}</p>
            <Json value={event.kind === 'agent_step' && trajectory?.length ? trajectory[trajectory.length-1] : event.details} />
            <details><summary className="cursor-pointer">Recorded incident snapshot</summary><Json value={event.snapshot} /></details>
          </div> : <p>No events recorded.</p>}
        </Panel>
      </>}
    </main></div></div>;
}
