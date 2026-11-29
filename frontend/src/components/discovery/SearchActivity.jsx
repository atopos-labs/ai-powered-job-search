import { useId, useState } from 'react';
import { Button } from '@mantine/core';
import { ArrowRight, Check, Minus, Pause, Play, Square, X } from 'lucide-react';
import LiveSearchFlow from './LiveSearchFlow';
import './search-activity.css';

const STEPS = {
  collect: 'Collect employer listings',
  gate: 'Check posting evidence',
  audit: 'Check live job links',
  agent: 'Discover roles with AI',
  finalize: 'Verify and save results',
};

const STATES = {
  pending: 'Queued',
  running: 'Running',
  complete: 'Done',
  partial: 'Partially complete',
  failed: 'Failed',
  skipped: 'Skipped',
  incomplete: 'Incomplete',
};

const HEADINGS = {
  COMPLETED: 'Search complete',
  PARTIAL: 'Search partially complete',
  FAILED: 'Search failed',
  STOPPED: 'Search stopped',
  INTERRUPTED: 'Search interrupted',
};

function formatDuration(seconds) {
  if (seconds == null || !Number.isFinite(Number(seconds))) return null;
  const total = Math.max(0, Math.round(Number(seconds)));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor(total / 60) % 60;
  if (hours) return `${hours}h ${minutes}m`;
  return minutes ? `${minutes}m ${total % 60}s` : `${total}s`;
}

function formatUsage(usage) {
  if (!usage) return 'Usage metadata not reported';
  if (usage.source?.includes('no LLM')) return '0 LLM tokens (employer listings only)';
  if (usage.total_tokens == null) return 'Token usage not available';
  return `${Number(usage.total_tokens).toLocaleString()} tokens (${usage.source || 'engine metadata'})`;
}

function stepState(stage, running) {
  if (stage.note === 'skipped (0 new)') return 'skipped';
  if (stage.status === 'queued') return 'pending';
  if (stage.status === 'running' && !running) return 'incomplete';
  return stage.status || 'pending';
}

function stepName(stage, preview, running) {
  if (!stage) return 'Starting search';
  if (stage.analysis?.active && stage.status === 'running' && running) return 'Analyze job postings';
  if (stage.key === 'finalize' && preview) return 'Verify preview results';
  return STEPS[stage.key] || stage.label;
}

function stepCount(stage, state) {
  if (state === 'skipped') return null;
  if (state === 'running' && stage.analysis?.active) {
    return `${stage.analysis.done} / ${stage.analysis.total} checks`;
  }
  if (stage.total != null) {
    const units = { collect: 'sources', gate: 'postings', audit: 'links' };
    return [`${stage.done ?? 0} / ${stage.total}`, units[stage.key]].filter(Boolean).join(' ');
  }
  if (stage.done) return `${stage.done} ${stage.done === 1 ? 'event' : 'events'}`;
  return null;
}

function SearchTimeline({ stages, activeStep, running, preview }) {
  return <ol className="search-stage-list" role="list" aria-label="Search stages">
    {stages.map((stage, index) => {
      const state = stepState(stage, running);
      const active = stage === activeStep;
      const count = stepCount(stage, state);
      const eta = state === 'running' && !stage.analysis?.active && formatDuration(stage.eta_seconds);
      const elapsed = state === 'running' && (stage.key === 'agent' || stage.analysis?.active) && formatDuration(stage.elapsed_seconds);
      const stateLabel = state === 'pending' && !running ? 'Not started' : STATES[state] || state;
      const note = stage.note === 'skipped (0 new)' ? 'No new items to check' : stage.note;
      return <li key={stage.key} className="search-stage" data-state={state} aria-current={active ? 'step' : undefined}>
        <span className="search-stage-marker" aria-hidden="true">
          {state === 'complete' ? <Check size={13} strokeWidth={2.6} />
            : state === 'failed' ? <X size={13} strokeWidth={2.6} />
              : ['partial', 'skipped'].includes(state) ? <Minus size={13} /> : index + 1}
        </span>
        <div className="search-stage-copy">
          <strong>{stepName(stage, preview, running)}</strong>
          <small>{stateLabel}{note && <> · {note}</>}</small>
        </div>
        {(count || eta || elapsed) && <div className="search-stage-count">
          {count && <strong>{count}</strong>}
          {(eta || elapsed) && <small>{eta ? `About ${eta} left` : `${elapsed} elapsed`}</small>}
        </div>}
      </li>;
    })}
  </ol>;
}

function SearchNumbers({ label, items, className }) {
  return <dl className={className} aria-label={label}>
    {items.map(([name, value, detail]) => <div key={name}>
      <dt>{name}</dt>
      <dd>{value ?? '—'}</dd>
      {detail && <dd className="search-number-detail">{detail}</dd>}
    </div>)}
  </dl>;
}

export default function SearchActivity({
  titleRef, progress, isRunning, status, batch, onReview, onStop, canStop, stopRequest,
  errorMessage, countryName, levelLabel, dryRun, reconnecting,
}) {
  const titleId = useId();
  const [motionPaused, setMotionPaused] = useState(false);
  const overall = progress?.overall;
  const stats = batch?.metrics;
  const preview = stats?.preview;
  const isPreview = Boolean(preview || dryRun);
  const stages = progress?.stages?.length ? progress.stages : (isRunning
    ? Object.keys(STEPS).map(key => ({ key, status: 'pending' }))
    : []);
  const activeStep = isRunning ? stages.findLast(stage => stepState(stage, true) === 'running') : null;
  const activeName = stepName(activeStep, isPreview, isRunning);
  const stopping = isRunning && Boolean(stopRequest && !stopRequest.error);
  const terminal = status || batch?.status;
  const failed = terminal?.startsWith('FAILED') || terminal?.startsWith('ERROR');
  const heading = isRunning ? (stopping ? 'Stopping search' : isPreview ? 'Running a preview' : 'Search in progress')
    : failed ? HEADINGS.FAILED : terminal === 'COMPLETED' && isPreview ? 'Preview complete'
      : HEADINGS[terminal] || (batch ? HEADINGS.COMPLETED : 'Search activity');
  const rawPct = overall?.pct;
  const pct = isRunning && rawPct != null && Number.isFinite(Number(rawPct))
    ? Math.min(99, Math.max(0, Number(rawPct))) : undefined;
  const elapsed = isRunning && formatDuration(overall?.elapsed_seconds);
  const eta = isRunning && formatDuration(overall?.eta_seconds);
  const partial = terminal === 'PARTIAL';
  const savedCount = isPreview ? 0 : batch?.savedCount;
  const eligibleCount = preview?.eligible ?? batch?.count;
  const reviewCount = preview?.needs_review ?? batch?.reviewCount;
  const canReview = !isRunning && !isPreview && savedCount > 0 && Boolean(batch?.date);
  const issue = !isRunning && (batch?.browserError || ((failed || partial) && (
    errorMessage || (!batch?.sourceCoverage && batch?.summary !== batch?.analysisWarning && batch?.summary)
    || (failed && !batch?.sourceCoverage && 'Try starting a new search.')
  )));
  const context = [countryName, levelLabel].filter(Boolean).join(' / ');

  return <section
    className="discovery-activity"
    aria-labelledby={titleId}
    data-run-state={stopping || reconnecting ? 'waiting' : isRunning ? 'running' : failed ? 'failed' : partial ? 'partial' : 'finished'}
  >
    <header className="search-activity-header">
      <div>
        {context && <p className="search-activity-context">{context}</p>}
        <h2 ref={titleRef} tabIndex={-1} id={titleId} aria-live="polite">{heading}</h2>
      </div>
      {isRunning && <Button variant="default" leftSection={<Square size={13} />} disabled={!canStop || stopping} onClick={onStop}>
        {stopping ? 'Stopping…' : 'Stop search'}
      </Button>}
    </header>
    <div className="search-activity-body" data-timeline={stages.length > 0}>
      <div className="search-activity-overview">
        {isRunning ? <>
          <div className="search-activity-instrument">
            <div className="search-instrument-toolbar">
              <span className="search-instrument-label">{activeStep ? `Step ${stages.indexOf(activeStep) + 1} of ${stages.length}` : 'Preparing search'}</span>
              <button type="button" className="search-flow-toggle" disabled={stopping || reconnecting}
                aria-label={motionPaused ? 'Resume flow animation' : 'Pause flow animation'}
                title={motionPaused ? 'Resume flow animation' : 'Pause flow animation'}
                onClick={() => setMotionPaused(value => !value)}>
                {motionPaused ? <Play size={15} /> : <Pause size={15} />}
              </button>
            </div>
            <h3 aria-live="polite" aria-atomic="true"><span key={activeName} className="search-phase-name">{activeName}</span></h3>
            <LiveSearchFlow percent={pct} stage={activeStep?.key} paused={motionPaused || stopping || reconnecting} />
            <div className="search-instrument-measure" data-determinate={pct != null}>
              <progress aria-label="Estimated overall search progress" max={100} value={pct} />
              {pct != null && <span className="search-instrument-percent" aria-hidden="true">{pct}%</span>}
              <div className="search-instrument-track" aria-hidden="true">
                <div className="search-instrument-fill" style={pct == null ? undefined : { '--sa-progress': pct / 100 }} />
              </div>
            </div>
            <div className="search-instrument-meta">
              <span>Estimated progress</span>
              {eta ? <span>About {eta} remaining</span> : elapsed && <span>{elapsed} elapsed</span>}
            </div>
          </div>
          {stopping && <p role="status">Waiting for the search to stop.</p>}
          {reconnecting && <p role="status">Reconnecting to live updates. Counts show the last update received.</p>}
          {stopRequest?.error && <p className="search-activity-error" role="alert">{stopRequest.error}. You can try stopping the search again.</p>}
        </> : <>
          {batch && <SearchNumbers className="search-result-numbers" label={isPreview ? 'Preview results' : 'Search results'} items={[
            ['Eligible', eligibleCount], ['Need review', reviewCount], ['Saved', savedCount],
          ]} />}
          {!isPreview && terminal === 'COMPLETED' && eligibleCount === 0 && reviewCount === 0 && <p>No qualifying postings were found.</p>}
          {isPreview && (preview || terminal === 'COMPLETED') && <p>This was a dry run. No results were saved.</p>}
          {terminal === 'INTERRUPTED' && <p>The local server restarted. Previously saved postings are in My jobs and search history.</p>}
          {terminal === 'STOPPED' && !batch && <p>Check My jobs or search history for any postings saved before the search stopped.</p>}
          {issue && <p className="search-activity-error" role="alert">{issue}</p>}
          {batch?.sourceCoverage && batch.sourceCoverage !== issue && <p>{batch.sourceCoverage}</p>}
          {canReview && <Button w="fit-content" rightSection={<ArrowRight size={16} />} onClick={onReview}>Review saved postings</Button>}
        </>}
        {batch?.analysisWarning && <p role="status">{batch.analysisWarning}</p>}
      </div>
      {stages.length > 0 && <SearchTimeline stages={stages} activeStep={activeStep} running={isRunning} preview={isPreview} />}
    </div>
    {!isRunning && stats && <SearchNumbers className="search-run-numbers" label="Discovery run totals" items={[
      ['Target', stats.requested_total ?? 'Open', stats.request_limit_per_source != null && `Up to ${stats.request_limit_per_source} per source`],
      ['Inspected', stats.inspected_count],
      ['Unique retained', stats.unique_count],
      ['Verified', stats.verified_count],
      ['Duration', formatDuration(stats.duration_seconds), formatUsage(stats.usage_metadata)],
    ]} />}
  </section>;
}
