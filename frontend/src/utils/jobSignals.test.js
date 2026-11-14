import assert from 'node:assert/strict';
import { test } from 'node:test';
import { getJobSignal, jobSignalLabel } from './jobSignals.js';
import { buildShortlistQuery } from './shortlistQuery.js';
import { parseUrlState, serializeUrlState } from './shortlistUrlState.js';

test('signal filtering survives URLs and applies to list and export queries', () => {
  const filters = { country: 'UK', signal: 'VISA_CONFLICT', sortBy: 'signal_review', page: 3 };
  assert.deepEqual(parseUrlState(serializeUrlState(filters)), filters);
  const query = buildShortlistQuery(filters);
  assert.equal(query.get('signal'), 'VISA_CONFLICT');
  assert.equal(query.get('sort_by'), 'signal_review');
  assert.equal(buildShortlistQuery({ signal: 'ALL' }).has('signal'), false);
  assert.equal(parseUrlState('?signal=invented').signal, undefined);
});

test('stage and validity queries keep explicit All and Applied filters across reloads', () => {
  assert.equal(buildShortlistQuery({}).get('application_status'), 'ALL');
  const filters = { status: 'applied', roleDisposition: 'EXPIRED', country: 'UK' };
  const restored = parseUrlState(serializeUrlState(filters));
  const query = buildShortlistQuery(restored);
  assert.equal(query.get('application_status'), 'applied');
  assert.equal(query.get('role_disposition'), 'EXPIRED');
  assert.equal(buildShortlistQuery({ ...restored, status: 'ALL' }).get('application_status'), 'ALL');
});

test('badges distinguish contradictory evidence from confirmed sponsorship', () => {
  const job = { sponsorship: { status: 'ROLE_CONFIRMED' }, hard_disqualifiers: ['EXPLICIT_NO_SPONSORSHIP'] };
  assert.equal(getJobSignal(job), 'VISA_CONFLICT');
  assert.equal(jobSignalLabel(job), 'Visa evidence conflicts');
  assert.equal(getJobSignal({ sponsorship: { status: 'ROLE_CONFIRMED' } }), 'ROLE_CONFIRMED');
  assert.equal(getJobSignal({ country_code: 'REMOTE', engagement: { status: 'B2B_CONFIRMED' } }), 'B2B_CONFIRMED');
  assert.equal(getJobSignal({ country_code: 'REMOTE' }), 'ENGAGEMENT_UNKNOWN');
});
