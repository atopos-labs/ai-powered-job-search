import assert from 'node:assert/strict';
import { test } from 'node:test';
import { DEFAULT_FILTERS, parseUrlState, presetFilters, savePresetFilters, serializeUrlState } from './shortlistUrlState.js';
import { trackingForm } from './trackingForm.js';

test('shortlist defaults, saved preset aliases and exports preserve all filters', () => {
  const filters = { ...DEFAULT_FILTERS, country: 'REMOTE', status: 'shortlisted', minimumScore: 80,
    hireType: 'B2B_CONTRACT', signal: 'VISA_CONFLICT', sortBy: 'signal_review', dateType: 'applied', dateFrom: '2026-10-01' };
  const saved = savePresetFilters(filters);
  assert.equal(saved.minimum_score, 80);
  assert.equal(saved.hire_type, 'B2B_CONTRACT');
  assert.equal(saved.role_disposition, undefined);
  assert.deepEqual(presetFilters(saved), filters);
  assert.deepEqual(presetFilters(parseUrlState(serializeUrlState(filters))), filters);
  assert.deepEqual(presetFilters(parseUrlState('')), DEFAULT_FILTERS);
  assert.equal(presetFilters({ minimum_score: 0, minimumScore: 90 }).minimumScore, 0);
});

test('URL parsing accepts current pages and rejects malformed filters', () => {
  for (const view of ['today', 'find', 'settings', 'jobs']) {
    assert.equal(parseUrlState(`?view=${view}`).view, view);
  }
  assert.deepEqual(parseUrlState('?view=bad&min_score=101&page=Infinity&date_from=bad&signal=bad&country=123'), {});
  assert.deepEqual(parseUrlState('?country=uk&min_score=0&page=2.9'), { country: 'UK', minimumScore: 0, page: 2 });
  assert.deepEqual(parseUrlState('?view=jobs&tab=history'), { view: 'find', tab: 'history' });
  assert.deepEqual(parseUrlState(serializeUrlState({ view: 'find', tab: 'activity' })), { view: 'find', tab: 'activity' });
  assert.deepEqual(parseUrlState('?view=explore'), { view: 'find', tab: 'history' });
  assert.deepEqual(parseUrlState('?density=compact'), {});
  assert.equal(serializeUrlState({ view: 'find', tab: 'history', density: 'compact' }), 'view=find&tab=history');
});

test('tracker draft hydration preserves explicit empty edits and falls back field by field', () => {
  const payload = { next_action: 'Follow up', next_action_due_at: '2026-10-20', contact_route: 'Recruiter',
    applied_at: '2026-10-10T09:00:00Z', contacts: [{ name: 'Recruiter' }], interviews: [{ round: 'Screen' }] };
  const before = structuredClone(payload);
  const server = trackingForm(payload);
  assert.equal(server.appliedAt, '2026-10-10');
  assert.deepEqual(trackingForm(payload, { nextAction: '', dueAt: '', contacts: [], interviews: 'invalid', note: 'Unsaved' }),
    { ...server, nextAction: '', dueAt: '', contacts: [], note: 'Unsaved' });
  assert.deepEqual(trackingForm(payload, { contactRoute: null, contacts: null }), server);
  assert.deepEqual(payload, before);
  assert.deepEqual(trackingForm({ contacts: 'invalid', interviews: null }), trackingForm());
});
