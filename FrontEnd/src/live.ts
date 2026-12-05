export interface Report {
  report_id: number;
  scenario: string;
  state: string;
  executed?: boolean;
  plan_digest?: string;
  follow_up_digest?: string;
  mechanism?: string;
  reason?: string;
  severity?: string;
  severity_reason?: string;
  recovery_verified?: boolean;
  lifecycle?: {status: string; transitions: {from_status: string; to_status: string; actor: string; reason: string; extension?: string | null}[]};
  recovery_plan?: {order: string; actions: {order: number; ladder_level: string; action: string; target: string; idempotency_class: string; reversibility: string; requires_approval: boolean; approval_reason?: string | null; autonomy_required: string; reason: string; executable?: boolean}[]};
  ladder_execution?: {status: string; digest: string; attempt: number; step: {order: number; ladder_level: string; action: string; target: string}};
  reasoning?: {
    adapter: string; status: string; model?: string; failure?: string; fallback?: string;
    input?: {approval_holds?: {guard: string; reason: string}[]; evidence: Record<string, unknown>};
    comparison: {recommendation: string; uncertainty: string; options: {action: string; rationale: string; evidence_ids: string[]}[]};
  };
  proposal?: Record<string, unknown>;
  impact?: { canary_health?: {success_rate: number | null; successful_requests: number | null; requests: number | null; present?: boolean; reason?: string}; proxy?: {window: string; burn_5m: number; error_rate: number; source: string; scope: string}; shed_present?: boolean; shed_reason?: string; shed_rate?: number | null; shed_requests?: number; observed_requests?: number; error_rate?: number | null; burn_5m?: number | null; objective?: number; reason?: string };
  [key: string]: unknown;
}
/** Display an ISO timestamp in Bangladesh Standard Time (UTC+6), whatever the browser's zone. */
export function bst(value: string | number | Date): string {
  return new Date(value).toLocaleString('en-GB', {timeZone: 'Asia/Dhaka', hour12: false}) + ' BST';
}
export interface Identity { actor: string; role: string; reason: string }
export interface Controls {level: string; kill_switch: boolean; takeover?: boolean}
export interface Platform {
  mode: string;
  worker: {healthy: boolean; heartbeat: string | number | null};
  queue: {depth: number; oldest_age_seconds: number};
  alerts: Record<string, {firing: boolean; condition: string}>;
  [key: string]: unknown;
}
export async function request<T>(base: string, path: string, body?: unknown, key?: string): Promise<T> {
  const response = await fetch(`${base}${path}`, {
    ...(body === undefined ? {} : {method:'POST', body:JSON.stringify(body)}),
    headers: {Accept:'application/json', ...(body === undefined ? {} : {'Content-Type':'application/json'}), ...(key ? {'Idempotency-Key':key} : {})},
    signal: AbortSignal.timeout(15000),
  });
  const value = await response.json().catch(() => {
    throw new Error(response.ok ? 'The API response could not be read. Retry to reconnect.' : `API returned ${response.status}. Retry to reconnect.`);
  });
  if (!response.ok) throw new Error(value.error || `API returned ${response.status}`);
  return value as T;
}
export function command(base: string, id: number, action: string, identity: Identity, extra: Record<string, unknown> = {}, key: string = crypto.randomUUID()) {
  if (!identity.actor.trim() || !identity.reason.trim()) throw new Error('Enter your name and rationale before sending a command.');
  return request<Report>(base, `/incidents/${id}/${action}`, {...extra, ...identity}, key);
}
export function headline(report: Report) {
  const rate = report.impact?.error_rate;
  const burn = report.impact?.burn_5m;
  const proxy = report.impact?.proxy;
  return {
    sli: typeof rate === 'number' ? `${((1-rate)*100).toFixed(2)}%` : proxy ? `${((1-proxy.error_rate)*100).toFixed(2)}% (proxy)` : 'Unknown',
    burn: typeof burn === 'number' ? `${burn.toFixed(1)}x` : proxy ? `${proxy.burn_5m.toFixed(1)}x (proxy)` : 'Unknown',
    proxy: typeof rate !== 'number' && proxy ? `${proxy.scope} Source: ${proxy.source}.` : undefined,
  };
}

export function reviewedFields(report: Report, action: string, fields: Record<string, unknown>) {
  if (action === 'observe-git') {
    const saga=report.git_saga;
    if (!saga || typeof saga !== 'object' || !('plan_digest' in saga)) throw new Error('Open and review a Git plan first.');
    return {...fields, expected_git_plan_digest:saga.plan_digest};
  }
  if (action === 'approve') return {...fields, expected_plan_digest:report.plan_digest};
  if (action === 'approve-follow-up') return {...fields, expected_follow_up_digest:report.follow_up_digest};
  return fields;
}

export function startPolling(read: () => Promise<unknown>, interval = 5000) {
  let active = true;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const next = async () => {
    try { await read(); }
    catch { /* The read callback owns error presentation. Keep polling for recovery. */ }
    if (active) timer = setTimeout(() => void next(), interval);
  };
  void next();
  return () => { active = false; clearTimeout(timer); };
}
