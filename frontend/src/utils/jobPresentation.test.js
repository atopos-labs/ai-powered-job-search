import assert from 'node:assert/strict';
import { test } from 'node:test';
import { formatJobPay, getJobDisplayDate } from './jobPresentation.js';

test('pay labels distinguish posted ranges, estimates, and older records with unknown provenance', () => {
  assert.equal(formatJobPay({ salary: '£50k', is_salary_posted: true }), '£50k');
  assert.equal(formatJobPay({ salary: '£50k', is_salary_posted: false }), 'Estimated pay · £50k');
  assert.equal(formatJobPay({ expected_tc: '£50k' }), 'Estimated pay · £50k');
  assert.equal(formatJobPay({ salary: '£50k' }), 'Unverified pay · £50k');
  assert.equal(formatJobPay({ salary: 'Not posted (no benchmark configured for this level)' }), '');
  assert.equal(formatJobPay({}), '');
});

test('saved and applied dates take precedence over discovery and checks', () => {
  for (const label of ['Added', 'Applied']) {
    const value = '2026-10-16T12:00:00Z';
    assert.deepEqual(getJobDisplayDate({
      pipeline_date: value, pipeline_date_label: label,
      first_seen_at: '2026-10-01T09:00:00Z', last_checked_at: '2026-10-17T09:00:00Z',
    }), { value, label });
  }
});

test('new roles show discovery or check dates with the correct meaning', () => {
  const checked = '2026-10-16T12:00:00Z';
  const discovered = '2026-10-01T09:00:00Z';
  assert.deepEqual(getJobDisplayDate({ first_seen_at: discovered, last_checked_at: checked }), { value: discovered, label: 'Discovered' });
  assert.deepEqual(getJobDisplayDate({ pipeline_date: 'invalid', last_checked_at: checked }), { value: checked, label: 'Checked' });
  assert.deepEqual(getJobDisplayDate({ first_seen_at: '', last_checked_at: 'invalid', audit: { checked_at: checked } }), { value: checked, label: 'Checked' });
});

test('missing or invalid timestamps remain unknown rather than inventing an event date', () => {
  assert.equal(getJobDisplayDate(), null);
  assert.equal(getJobDisplayDate({ pipeline_date: 'invalid', first_seen_at: null, last_checked_at: '', updated_at: '2026-10-17T09:00:00Z' }), null);
});
