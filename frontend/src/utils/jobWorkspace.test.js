import assert from 'node:assert/strict';
import { test } from 'node:test';
import { patchLoadedJobs } from './jobWorkspace.js';
import { discoveryBatch } from './discoveryPresentation.js';

function workspace() {
  const job = { job_id: 'a', title: 'Role A', application_status: 'shortlisted' };
  const other = { job_id: 'b', title: 'Role B' };
  return { batch: [job, other], deduped: [job], shortlist: [job, other], total: 30, selected: job };
}

test('one role patch updates every loaded copy without mutating the rollback snapshot', () => {
  const before = workspace();
  const copy = structuredClone(before);
  const after = patchLoadedJobs(before, 'a', { application_status: 'applied' });
  for (const key of ['batch', 'deduped', 'shortlist']) assert.equal(after[key][0].application_status, 'applied');
  assert.equal(after.selected.application_status, 'applied');
  assert.equal(after.total, 30);
  assert.equal(after.batch[1], before.batch[1]);
  assert.deepEqual(before, copy);
});

test('invalidating a loaded role removes it from active views and adjusts the pipeline count once', () => {
  const before = workspace();
  const after = patchLoadedJobs(before, 'a', { role_disposition: 'INVALID' }, { shortlistDisposition: 'ACTIVE' });
  assert.deepEqual(after.batch.map((job) => job.job_id), ['b']);
  assert.deepEqual(after.deduped, []);
  assert.deepEqual(after.shortlist.map((job) => job.job_id), ['b']);
  assert.equal(after.total, 29);
  assert.equal(after.selected.role_disposition, 'INVALID');
  assert.equal(patchLoadedJobs(after, 'a', { role_disposition: 'INVALID' }, { shortlistDisposition: 'ACTIVE' }).total, 29);
  assert.equal(patchLoadedJobs({ ...before, total: 0 }, 'a', { role_disposition: 'INVALID' }, { shortlistDisposition: 'ACTIVE' }).total, 0);
});

test('all-validity pipeline keeps invalid roles while archives keep only active roles', () => {
  const after = patchLoadedJobs(workspace(), 'a', { role_disposition: 'EXPIRED' }, { shortlistDisposition: 'ALL' });
  assert.equal(after.shortlist.length, 2);
  assert.equal(after.total, 30);
  assert.equal(after.batch.length, 1);
  const restored = patchLoadedJobs(after, 'a', { role_disposition: 'ACTIVE' }, { shortlistDisposition: 'EXPIRED' });
  assert.equal(restored.shortlist.some((job) => job.job_id === 'a'), false);
  assert.equal(restored.total, 29);
});

test('metadata replacement, unchanged inspector and absent records retain their contracts', () => {
  const before = workspace();
  const replacement = { job_id: 'a', title: 'Re-extracted role' };
  const replaced = patchLoadedJobs(before, 'a', () => replacement);
  assert.equal(replaced.selected, replacement);
  assert.equal(replaced.shortlist[0], replacement);
  assert.equal(replaced.selected.application_status, undefined);
  const draft = patchLoadedJobs(before, 'a', { application_status: 'drafted' }, { includeSelected: false });
  assert.equal(draft.selected, before.selected);
  assert.equal(draft.shortlist[0].application_status, 'drafted');
  assert.deepEqual(patchLoadedJobs(before, 'missing', { role_disposition: 'INVALID' }, { shortlistDisposition: 'ACTIVE' }), before);
  assert.equal(patchLoadedJobs(before, null, {}), before);
  assert.equal(patchLoadedJobs({ ...before, selected: null }, 'a', {}).selected, null);
});

test('discovery completion normalizes live and recovered records with zero-count precedence', () => {
  const run = { country: 'DE', started_at: '2026-10-15T09:00:00Z', status: 'RUNNING', saved_jobs: 12,
    source_coverage: 'partial', failed_stages: ['browser'], run_metrics: { inspected_count: 20 } };
  const result = discoveryBatch({ status: 'stopped', saved_jobs: 0 }, run);
  assert.equal(result.status, 'STOPPED');
  assert.equal(result.stopped, true);
  assert.equal(result.count, 0);
  assert.equal(result.country, 'DE');
  assert.equal(result.date, '2026-10-15');
  assert.deepEqual(result.failedStages, ['browser']);
  assert.deepEqual(result.metrics, run.run_metrics);
  assert.equal(discoveryBatch({ saved_jobs_count: 2, batch_key: '2026-10-16_2' }, run).date, '2026-10-16_2');
  assert.equal(discoveryBatch({ saved_jobs_count: 2 }, run).count, 2);
  assert.equal(discoveryBatch({ status: 'INTERRUPTED' }).stopped, true);
  assert.equal(discoveryBatch({}).date, undefined);
});
