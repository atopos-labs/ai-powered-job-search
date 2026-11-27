import assert from 'node:assert/strict';
import test from 'node:test';
import { discoveryBatch } from './discoveryPresentation.js';

test('retains saved postings and reports analysis and browser failures independently', () => {
  const analysisWarning = 'Codex analysis was unavailable. Direct employer results were retained.';
  const recordedRun = {
    status: 'PARTIAL',
    saved_jobs: 2,
    analysis_review_count: 1,
    analysis_warning: analysisWarning,
    stage_outcomes: { stage2: { error: "browserType.launch: executable doesn't exist" } },
  };

  for (const batch of [discoveryBatch(recordedRun), discoveryBatch({}, recordedRun)]) {
    assert.equal(batch.count, 2);
    assert.equal(batch.reviewCount, 1);
    assert.equal(batch.analysisWarning, analysisWarning);
    assert.match(batch.browserError, /JEV Browser could not start/);
  }
});
