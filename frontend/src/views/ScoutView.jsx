import { useRef } from 'react';
import { Button, Code, Menu, Progress, ScrollArea, Select, Stack, Switch, Text, Textarea, Title } from '@mantine/core';
import { useMediaQuery } from '@mantine/hooks';
import { ArrowRight, Check, ChevronDown, CircleHelp, ListPlus, Minus, Search, SlidersHorizontal, Square, Telescope, X } from 'lucide-react';
import { browserDiscoveryOptions, postingAnalysisOptions } from '../utils/discoveryPresentation';

const SENIORITY_GUIDE = [
  {
    title: 'SDE 1 · under 2 YOE',
    description: 'Roles requiring less than 2 years. Junior, graduate, and Engineer I titles are fallback signals when the posting does not state a years requirement.',
  },
  {
    title: 'SDE 2 · 2 to under 5 YOE',
    description: 'Roles requiring at least 2 but less than 5 years. Engineer II and mid-level titles are fallback signals.',
  },
  {
    title: 'Senior Engineer · 5 to under 8 YOE',
    description: 'Roles requiring at least 5 but less than 8 years. Senior/Sr. Engineer titles are fallback signals.',
  },
  {
    title: 'Lead / Staff · 8 to under 12 YOE',
    description: 'Roles requiring at least 8 but less than 12 years. Lead and Staff titles are fallback signals.',
  },
  {
    title: 'Principal · 12+ YOE',
    description: 'Roles requiring at least 12 years. Principal and Distinguished Engineer titles are fallback signals.',
  },
  {
    title: 'All levels',
    description: 'Applies no seniority filter.',
  },
];

const GUIDANCE_PRESETS = [
  { label: 'Senior backend', text: 'Prioritize senior backend/platform roles using distributed systems, Go or Java, Kafka, or AWS.' },
  { label: 'Explicit sponsorship', text: 'Only include roles whose posting explicitly confirms visa sponsorship.' },
  { label: 'Location clarity', text: 'Prefer London or remote-friendly roles; call out office and relocation requirements.' },
];

const MARKET_GUIDANCE_PRESETS = [
  {
    country: 'UK',
    label: 'United Kingdom',
    text: 'For United Kingdom roles, state the exact work location, office attendance, relocation requirements, and whether sponsorship is confirmed for the specific role or only the employer.',
  },
  {
    country: 'CA',
    label: 'Canada',
    text: 'For Canada roles, state the exact work location, onsite or hybrid requirements, relocation expectations, and any role-specific work-authorization support in the posting.',
  },
  {
    country: 'DE',
    label: 'Germany',
    text: 'For Germany roles, state the city, work arrangement, language requirements, relocation expectations, and any role-specific work-authorization support in the posting.',
  },
  {
    country: 'NL',
    label: 'Netherlands',
    text: 'For Netherlands roles, state the city, work arrangement, language requirements, relocation expectations, and any role-specific work-authorization support in the posting.',
  },
  {
    country: 'IE',
    label: 'Ireland',
    text: 'For Ireland roles, state the exact work location, office attendance, relocation requirements, and any role-specific work-authorization support in the posting.',
  },
  {
    country: 'AU',
    label: 'Australia',
    text: 'For Australia roles, state the city, onsite or hybrid requirements, relocation expectations, and any role-specific work-authorization support in the posting.',
  },
  {
    country: 'REMOTE',
    label: 'Global Remote',
    text: 'For global remote roles, verify that hiring from the configured residence is allowed. State eligible countries, employment or contract type, compensation currency and period, and time-zone overlap.',
  },
];

function appendGuidance(current, text) {
  const existing = current.trim();
  if (existing.includes(text)) return current;
  return existing ? `${existing}\n${text}` : text;
}

export default function ScoutView({
  demo, onBrowseHistory, countries, options, onOptionsChange, isRunning, runStatus,
  onLaunch, onStop, canStop, stopRequest, logs, progress, completedBatch, onReview, traceEvents, traceAgent,
}) {
  const activityTitle = useRef(null);
  const startSearch = () => {
    onLaunch();
    requestAnimationFrame(() => activityTitle.current?.focus());
  };
  const hasRun = Boolean(isRunning || runStatus || completedBatch || logs.length || progress);
  const form = <SearchForm countries={countries} options={options} onChange={onOptionsChange}
    isRunning={isRunning} demo={demo} onLaunch={startSearch} onBrowseHistory={onBrowseHistory} />;

  return <div className="discovery-page">
    {hasRun && <SearchActivity titleRef={activityTitle} progress={progress} isRunning={isRunning} status={runStatus}
      batch={completedBatch} onReview={onReview} onStop={onStop} canStop={canStop} stopRequest={stopRequest}
      errorMessage={logs.findLast(line => line.startsWith('[ERROR]'))?.slice(7).trim()} />}
    {hasRun ? <details className="disclosure search-again" key={isRunning ? 'active' : 'finished'}>
      <summary><SlidersHorizontal size={16} />{isRunning ? 'Options for your next search' : 'Set up another search'}<ChevronDown size={16} /></summary>
      {form}
    </details> : form}
    {(traceEvents.length > 0 || logs.length > 0) && <details className="disclosure">
      <summary>Diagnostics and run logs<ChevronDown size={16} /></summary>
      {traceEvents.length > 0 && <section aria-label="Call trace">
        <Title order={3} size="h4">Call trace</Title>
        <Text size="sm" c="dimmed">{traceAgent.cli} · {traceAgent.model} · {traceEvents.length} events</Text>
        {traceAgent.analysis && <Text size="sm" c="dimmed">{traceAgent.analysis}</Text>}
        <ScrollArea.Autosize mah={330}><ol className="trace-list">
          {traceEvents.slice(-60).reverse().map(event => <li key={event.id}>
            <time>{event.time}</time><div><strong>{event.title}</strong><small>{event.source} · {event.state || 'Info'}</small>
              {event.detail && <p>{event.detail}</p>}</div>
          </li>)}
        </ol></ScrollArea.Autosize>
      </section>}
      {logs.length > 0 && <ScrollArea h={240} type="auto" aria-label="Run log"><Code block>{logs.slice(-250).join('\n')}</Code></ScrollArea>}
    </details>}
  </div>;
}

const levelOptions = [
  { value: 'ALL', label: 'All levels' }, { value: 'SDE_I', label: 'Entry level · under 2 years' },
  { value: 'SDE_II', label: 'Mid-level · 2 to under 5 years' }, { value: 'SENIOR', label: 'Senior · 5 to under 8 years' },
  { value: 'STAFF', label: 'Lead or staff · 8 to under 12 years' }, { value: 'PRINCIPAL', label: 'Principal · 12+ years' },
];
function SearchForm({ countries, options, onChange, isRunning, demo, onLaunch, onBrowseHistory }) {
  const { country, engineOverride, analysisOverride, savedBrowserEngine, savedAnalysisEngine, guidance, level, dryRun, auditDrops } = options;
  const withSavedChoice = (choices, savedValue) => [
    { value: 'settings', label: `Use Settings · ${choices.find(({ value }) => value === savedValue)?.label || savedValue}` },
    ...choices,
  ];
  const compact = useMediaQuery('(max-width: 59em)');
  const addPreset = (text, market) => onChange(current => ({
    ...(market && { country: market }), guidance: appendGuidance(current.guidance, text),
  }));
  return <div className="search-composer">
    <section className="search-criteria" aria-labelledby="criteria-heading">
      <Title order={2} id="criteria-heading">Search criteria</Title>
      <div className="criteria-fields">
        <Select label="Market" data={countries.map(item => ({ value: item.code, label: item.name }))}
          value={country} onChange={value => value && onChange({ country: value })} searchable allowDeselect={false} />
        <Select label="Seniority" data={levelOptions} value={level} allowDeselect={false}
          onChange={value => value && onChange({ level: value })} />
      </div>
      <details className="level-guide">
        <summary><CircleHelp size={14} />Seniority guide</summary>
        <dl>{SENIORITY_GUIDE.map(item => <div key={item.title}><dt>{item.title}</dt><dd>{item.description}</dd></div>)}</dl>
      </details>
      <div className="guidance-label">
        <label htmlFor="search-guidance">Additional guidance <span>(optional)</span></label>
        <Menu position="bottom-end" withinPortal>
          <Menu.Target><Button variant="subtle" size="compact-sm" leftSection={<ListPlus size={15} />}>Add a preset</Button></Menu.Target>
          <Menu.Dropdown>
            <Menu.Label>Search guidance</Menu.Label>
            {GUIDANCE_PRESETS.map(item => <Menu.Item key={item.label} onClick={() => addPreset(item.text)}>{item.label}</Menu.Item>)}
            <Menu.Divider /><Menu.Label>Market guidance</Menu.Label>
            {MARKET_GUIDANCE_PRESETS.map(item => <Menu.Item key={item.country} onClick={() => addPreset(item.text, item.country)}>{item.label}</Menu.Item>)}
          </Menu.Dropdown>
        </Menu>
      </div>
      <Textarea id="search-guidance" placeholder="e.g. Remote platform engineering roles in Canada" minRows={3} maxRows={6} autosize
        value={guidance} onChange={event => onChange({ guidance: event.currentTarget.value })} />
    </section>
    <aside className="search-method" aria-labelledby="method-heading">
      <details className="method-disclosure" key={compact ? 'compact' : 'wide'} open={!compact}>
        <summary>
          <span className="method-heading" id="method-heading"><Telescope size={20} />Search method</span>
          {compact && <span className="method-selection">{browserDiscoveryOptions.find(({ value }) => value === (engineOverride || savedBrowserEngine))?.label}</span>}
          <ChevronDown size={15} />
        </summary>
        <div className="method-controls">
          <Text size="sm" c="dimmed">Every search collects listings directly from employers.</Text>
          <Select label="Posting analysis" description="Override the saved analysis provider for the next search."
            value={analysisOverride || 'settings'} data={withSavedChoice(postingAnalysisOptions, savedAnalysisEngine)} allowDeselect={false} disabled={isRunning}
            onChange={value => value && onChange({ analysisOverride: value === 'settings' ? null : value })} />
          <Select label="Additional discovery" description="Choose how the next search looks beyond employer listings."
            value={engineOverride || 'settings'} data={withSavedChoice(browserDiscoveryOptions, savedBrowserEngine)} allowDeselect={false} disabled={isRunning}
            onChange={value => value && onChange({ engineOverride: value === 'settings' ? null : value })} />
          <details className="disclosure search-options">
            <summary>Advanced options<ChevronDown size={15} /></summary>
            <Stack gap="sm">
              <Switch label="Role-by-role audit" description="Record why each role was kept or skipped." checked={auditDrops} onChange={event => onChange({ auditDrops: event.currentTarget.checked })} />
              <Switch label="Dry run" description="Preview the search without saving results." checked={dryRun} onChange={event => onChange({ dryRun: event.currentTarget.checked })} />
            </Stack>
          </details>
        </div>
      </details>
    </aside>
    <div className="search-launch">
      {demo ? <><Button onClick={onBrowseHistory} rightSection={<ArrowRight size={16} />}>Browse demo history</Button>
        <Text size="sm" c="dimmed">Live discovery is off in the fictional demo.</Text></> :
        !isRunning && <><Button size="md" leftSection={<Search size={16} />} onClick={onLaunch}>Search jobs</Button>
          {dryRun && <Text size="sm" c="dimmed">Dry run · results won’t be saved</Text>}</>}
    </div>
  </div>;
}

const stageNames = {
  collect: 'Collect job listings',
  gate: 'Check posting evidence',
  audit: 'Check live job links',
  agent: 'Discover roles with AI',
  finalize: 'Verify and save results',
};

function SearchActivity({ titleRef, progress, isRunning, status, batch, onReview, onStop, canStop, stopRequest, errorMessage }) {
  const stages = progress?.stages || [];
  const overall = progress?.overall;
  const current = stages.find(stage => stage.status === 'running');
  const showProgress = isRunning || status === 'COMPLETED';
  const pct = !showProgress || overall?.pct == null ? null : Math.min(100, Math.max(0, Number(overall.pct)));
  const failed = status?.startsWith('FAILED') || status?.startsWith('ERROR');
  const heading = isRunning ? 'Search in progress' : failed ? 'Search failed' : ({
    INTERRUPTED: 'Search interrupted', STOPPED: 'Search stopped', PARTIAL: 'Search partially complete', COMPLETED: 'Search complete',
  })[status] || (batch ? 'Search complete' : 'Search activity');
  const stats = batch?.metrics;
  const resultText = stats?.preview
    ? `Dry run · ${stats.preview.eligible} eligible · ${stats.preview.needs_review} need review · 0 saved`
    : batch && `${batch.savedCount} ${batch.savedCount === 1 ? 'posting' : 'postings'} saved · ${batch.count} eligible`;
  const terminalNotice = batch?.browserError || ((failed || status === 'PARTIAL') && (
    errorMessage || (batch?.summary !== batch?.analysisWarning && batch?.summary) || batch?.sourceCoverage || (failed && 'Try starting a new search.')
  ));
  return <section className="search-activity" aria-label="Search activity">
    <div className="activity-heading"><Title order={2} ref={titleRef} tabIndex={-1} aria-live="polite">{heading}</Title>
      {isRunning && <Button leftSection={<Square size={12} />} variant="default" disabled={!canStop || Boolean(stopRequest && !stopRequest.error)} onClick={onStop}>
        {stopRequest && !stopRequest.error ? 'Stopping…' : 'Stop search'}
      </Button>}
    </div>
    <div className="activity-layout">
      <div className="run-overview">
        {pct !== null && <div className="run-percent">{pct}<span>%</span></div>}
        {pct !== null && <Progress aria-label="Overall search progress" value={pct} size={4} />}
        {(isRunning || batch) && <Text fw={600} mt="sm">{isRunning ? stageNames[current?.key] || current?.label || 'Starting search…' : resultText}</Text>}
        {terminalNotice && <Text size="sm" role="alert">{terminalNotice}</Text>}
        {batch?.analysisWarning && <Text size="sm" role="status">{batch.analysisWarning}</Text>}
        {batch?.reviewCount > 0 && <Text size="sm" c="dimmed">{batch.reviewCount} {batch.reviewCount === 1 ? 'posting needs' : 'postings need'} manual review.</Text>}
        {isRunning && stopRequest?.error && <Text size="sm" role="alert">{stopRequest.error}. You can try stopping the search again.</Text>}
        {isRunning && overall?.eta_seconds != null && <Text size="sm" c="dimmed">About {formatDuration(overall.eta_seconds)} remaining</Text>}
        {status === 'INTERRUPTED' && <Text size="sm" c="dimmed">The local server restarted. Previously saved roles are in My jobs and search history.</Text>}
        {status === 'COMPLETED' && batch?.sourceCoverage && <Text size="sm" c="dimmed">{batch.sourceCoverage}</Text>}
        {(batch?.count > 0 || batch?.reviewCount > 0) && <Button w="fit-content" mt="sm" rightSection={<ArrowRight size={15} />} onClick={onReview}>Review saved {batch.reviewCount ? 'postings' : 'roles'}</Button>}
      </div>
      {stages.length > 0 && <ol className="run-timeline" aria-label="Search stages">
        {stages.map(stage => {
          const active = stage.status === 'running' && isRunning;
          const state = active ? 'Running' : stage.status === 'complete' ? 'Done' : stage.status === 'running' ? 'Incomplete' : stage.status === 'pending' && !isRunning ? 'Not started' : stage.status || 'Queued';
          return <li key={stage.key} data-state={active ? 'active' : stage.status} aria-current={active ? 'step' : undefined}>
            <span className="stage-marker" aria-hidden="true">
              {stage.status === 'complete' && <Check size={12} strokeWidth={3} />}
              {stage.status === 'failed' && <X size={12} strokeWidth={3} />}
              {['partial', 'skipped'].includes(stage.status) && <Minus size={12} />}
            </span>
            <div className="stage-copy"><strong>{stageNames[stage.key] || stage.label}</strong><small>{state}{stage.note ? ` · ${stage.note}` : ''}</small></div>
            <span className="stage-count">{active && stage.analysis?.active ? `${stage.analysis.done} / ${stage.analysis.total} checks finished` : stage.status === 'skipped' ? '' : stage.total != null ? `${stage.done || 0} / ${stage.total}` : stage.done ? `${stage.done} events` : ''}
              {active && (stage.eta_seconds != null || ((stage.key === 'agent' || stage.analysis?.active) && stage.elapsed_seconds != null)) &&
                <small>{stage.eta_seconds != null ? `${formatDuration(stage.eta_seconds)} left` : `${formatDuration(stage.elapsed_seconds)} elapsed`}</small>}
            </span>
          </li>;
        })}
      </ol>}
    </div>
    {stats && <dl className="run-totals" aria-label="Discovery run totals">
      {[
        ['Target', stats.requested_total ?? 'Open', `Up to ${stats.request_limit_per_source ?? '—'} per source`],
        ['Inspected', stats.inspected_count], ['Unique retained', stats.unique_count], ['Verified', stats.verified_count],
        ['Saved postings', batch.savedCount], [stats.preview ? 'Preview eligible' : 'Saved eligible', stats.preview?.eligible ?? stats.eligible_count ?? batch.count], ['Duration', formatDuration(stats.duration_seconds), formatUsage(stats.usage_metadata)],
      ].map(([label, value, detail]) => <div key={label}><dt>{label}</dt><dd>{value ?? '—'}</dd>{detail && <small>{detail}</small>}</div>)}
    </dl>}
  </section>;
}

function formatDuration(seconds) {
  if (seconds == null || !Number.isFinite(Number(seconds))) return '—';
  const total = Math.max(0, Math.round(Number(seconds)));
  return total < 60 ? `${total}s` : `${Math.floor(total / 60)}m ${total % 60}s`;
}

function formatUsage(usage) {
  if (!usage) return 'Usage metadata not reported';
  if (usage.source?.includes('no LLM')) return '0 LLM tokens · ATS only';
  if (usage.total_tokens == null) return 'Token usage not available';
  return `${Number(usage.total_tokens).toLocaleString()} tokens · ${usage.source || 'engine metadata'}`;
}
