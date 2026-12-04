const $ = id => document.getElementById(id);
let selected;
let reviewedPlanDigest;
async function api(path, body) {
  const response = await fetch(path, body === undefined ? {} : {method:'POST', headers:{'Content-Type':'application/json','Idempotency-Key':crypto.randomUUID()},body:JSON.stringify(body)});
  const value = await response.json();
  if (!response.ok) throw new Error(value.error || value.reason || 'Request failed');
  return value;
}
async function show(id) {
  selected = Number(id);
  if (!selected) return;
  const [report, history] = await Promise.all([api(`/incidents/${selected}`),api(`/incidents/${selected}/history`)]);
  $('report').textContent = JSON.stringify(report,null,2);
  reviewedPlanDigest = report.plan_digest;
  $('history').textContent = JSON.stringify(history,null,2);
  $('plan').value = JSON.stringify(report.proposal || {},null,2);
}
async function refresh() {
  const records = await api('/incidents');
  $('incidents').replaceChildren(...records.map(r => new Option(`#${r.report_id} · ${r.scenario} · ${r.state}`,r.report_id)));
  if (selected) $('incidents').value = selected;
  await show(selected || records[0]?.report_id);
}
async function command(action, extra={}) {
  if (!selected) throw new Error('Select an incident first');
  const payload = {actor:$('actor').value,role:$('role').value,reason:$('reason').value,...extra};
  if (action === 'approve') payload.expected_plan_digest = reviewedPlanDigest;
  await api(`/incidents/${selected}/${action}`,payload);
  $('message').textContent = 'Decision recorded.';
  await refresh();
}
function handle(fn) {return async () => {try {await fn();} catch(error) {$('message').textContent=error.message;}};}
$('scenario').replaceChildren(...Array.from('ABCDEFGHIJKLMNOPQR',s=>new Option(s,s)));
api('/scenarios').then(scenarios=>$('scenario').replaceChildren(...scenarios.map(s=>new Option(s,s)))).catch(error=>{$('message').textContent=error.message;});
$('create').onclick=handle(async()=>{const r=await api('/incidents',{scenario:$('scenario').value});selected=r.report_id;await refresh();});
$('reload').onclick=handle(refresh);
$('incidents').onchange=handle(()=>show($('incidents').value));
document.querySelectorAll('[data-action]').forEach(button=>button.onclick=handle(()=>command(button.dataset.action)));
$('autonomy').onclick=handle(()=>command('controls',{level:$('level').value}));
$('kill').onclick=handle(()=>command('controls',{kill_switch:true}));
$('resume').onclick=handle(()=>command('controls',{kill_switch:false,takeover:false}));
$('takeover').onclick=handle(()=>command('controls',{takeover:true}));
$('edit-plan').onclick=handle(()=>command('edit-plan',{proposal:JSON.parse($('plan').value)}));
$('correct').onclick=handle(()=>command('correct-attribution',{correction:$('correction').value}));
$('verify').onclick=handle(()=>command('verify',{observation:JSON.parse($('observation').value)}));
$('verify-history').onclick=handle(()=>command('verify',{fixture_history:true}));
$('recompute').onclick=handle(()=>command('recompute',{objective:Number($('objective').value)}));
$('git-plan').onclick=handle(()=>command('plan-git',{field:$('git-field').value}));
$('git-open').onclick=handle(()=>command('open-pr'));
$('git-checkpoint').onclick=handle(()=>command('git-event',JSON.parse($('git-event').value)));
$('review').onclick=handle(async()=>{$('review-output').textContent=JSON.stringify(await api(`/incidents/${selected}/review`),null,2);});
handle(refresh)();
setInterval(async()=>{try {const health=await api('/readyz');$('health').textContent=`Platform: ${health.status} · dependencies ${health.mode || 'unknown'}`;}catch(error){$('health').textContent=`Platform degraded: ${error.message}`;}},5000);
