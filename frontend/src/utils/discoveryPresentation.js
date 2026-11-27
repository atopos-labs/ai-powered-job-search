export const browserDiscoveryOptions = [
  { value: 'direct', label: 'Off (employer listings only)' },
  { value: 'gemini', label: 'Gemini Antigravity' },
  { value: 'codex', label: 'Codex CLI' },
];

export const postingAnalysisOptions = [
  { value: 'jev', label: 'JEV (Typesafe)' },
  { value: 'gemini', label: 'Google Gemini CLI' },
  { value: 'codex', label: 'Codex CLI' },
  { value: 'off', label: 'Off' },
];

/** Normalize live completion events and recovered run records into the same UI data. */
export function discoveryBatch(primary, fallback = {}) {
  const status = String(primary.status || fallback.status || 'COMPLETED').toUpperCase();
  const outcomes = primary.stage_outcomes || fallback.stage_outcomes;
  const browserError = outcomes?.stage2?.error;
  return {
    country: primary.country || fallback.country || 'UK',
    date: primary.batch_key || fallback.batch_key || (primary.started_at || fallback.started_at)?.slice(0, 10),
    count: Number(primary.saved_jobs ?? primary.saved_jobs_count ?? fallback.saved_jobs ?? fallback.saved_jobs_count ?? 0),
    reviewCount: Number(primary.analysis_review_count ?? fallback.analysis_review_count ?? 0),
    status,
    summary: primary.summary || fallback.summary,
    browserError: /browserType\.launch.*executable doesn't exist/is.test(browserError || '')
      ? 'JEV Browser could not start because its required Chromium version was missing during this run.'
      : browserError,
    sourceCoverage: primary.source_coverage || fallback.source_coverage,
    analysisWarning: primary.analysis_warning ?? fallback.analysis_warning,
    failedStages: primary.failed_stages || fallback.failed_stages || [],
    metrics: primary.run_metrics || fallback.run_metrics,
    stopped: status === 'STOPPED' || status === 'INTERRUPTED',
  };
}
