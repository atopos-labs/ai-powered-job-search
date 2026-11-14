/** Normalize live completion events and recovered run records into the same UI data. */
export function discoveryBatch(primary, fallback = {}) {
  const status = String(primary.status || fallback.status || 'COMPLETED').toUpperCase();
  return {
    country: primary.country || fallback.country || 'UK',
    date: primary.batch_key || fallback.batch_key || (primary.started_at || fallback.started_at)?.slice(0, 10),
    count: Number(primary.saved_jobs ?? primary.saved_jobs_count ?? fallback.saved_jobs ?? fallback.saved_jobs_count ?? 0),
    status,
    summary: primary.summary || fallback.summary,
    sourceCoverage: primary.source_coverage || fallback.source_coverage,
    failedStages: primary.failed_stages || fallback.failed_stages || [],
    metrics: primary.run_metrics || fallback.run_metrics,
    stopped: status === 'STOPPED' || status === 'INTERRUPTED',
  };
}
