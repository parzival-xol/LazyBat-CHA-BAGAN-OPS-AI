import assert from 'node:assert/strict';
import { test } from 'node:test';
import { request, command, headline, startPolling, reviewedFields } from '../src/live.ts';

test('unknown customer totals stay unknown; downstream totals are not substituted', () => {
  assert.equal(headline({ report_id: 1, scenario: 'I', state: 'AWAITING_APPROVAL', impact: { error_rate: null }, availability: { eligible: 100, errors: 0 } }).sli, 'Unknown');
  assert.equal(headline({ report_id: 2, scenario: 'A', state: 'AWAITING_APPROVAL', impact: { error_rate: .142 } }).sli, '85.80%');
});

test('commands send the reviewed plan digest, identity, rationale and idempotency key', async () => {
  let sent: RequestInit | undefined;
  globalThis.fetch = async (_url, options) => { sent = options; return new Response('{}'); };
  await command('/api', 12, 'approve', {actor:'Farhana', role:'service-owner', reason:'Reviewed evidence'}, {expected_plan_digest:'reviewed-plan'}, 'retry-key');
  assert.equal(sent?.method, 'POST');
  assert.equal(new Headers(sent?.headers).get('Idempotency-Key'), 'retry-key');
  assert.deepEqual(JSON.parse(String(sent?.body)), {actor:'Farhana', role:'service-owner', reason:'Reviewed evidence', expected_plan_digest:'reviewed-plan'});
});

test('backend refusals propagate without a fake success', async () => {
  globalThis.fetch = async () => new Response(JSON.stringify({error:'Plan changed'}), {status:409});
  await assert.rejects(request('/api','/incidents/1/approve', {}), /Plan changed/);
});

test('a proxy HTML failure reports the HTTP status', async () => {
  globalThis.fetch = async () => new Response('<html>Gateway unavailable</html>', {status:502});
  await assert.rejects(request('/api','/incidents'), /API returned 502/);
});

test('slow reads settle before the next poll; an outage marks prior live data offline', async t => {
  t.mock.timers.enable({apis:['setTimeout']});
  let finish: (online: boolean) => void = () => {};
  let calls = 0;
  let online = true;
  const stop = startPolling(async () => {
    calls++;
    online = await new Promise<boolean>(resolve => {finish=resolve;});
  });
  t.mock.timers.tick(6000);
  assert.equal(calls,1);
  finish(true);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(online,true);
  t.mock.timers.tick(5000);
  assert.equal(calls,2);
  t.mock.timers.tick(15000);
  assert.equal(calls,2);
  finish(false);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(online,false);
  stop();
  t.mock.timers.tick(20000);
  assert.equal(calls,2);
});

test('follow-up approval binds the displayed digest even if editable JSON supplies another', () => {
  const report = {report_id:1,scenario:'M',state:'AWAITING_VERIFICATION',follow_up_digest:'reviewed-follow-up'};
  assert.deepEqual(reviewedFields(report,'approve-follow-up',{expected_follow_up_digest:'other'}), {expected_follow_up_digest:'reviewed-follow-up'});
});

test('hosted observation binds the displayed Git saga plan', () => {
  const report={report_id:1,scenario:'A',state:'AWAITING_APPROVAL',git_saga:{plan_digest:'reviewed-git-plan'}};
  assert.deepEqual(reviewedFields(report,'observe-git',{}),{expected_git_plan_digest:'reviewed-git-plan'});
});

