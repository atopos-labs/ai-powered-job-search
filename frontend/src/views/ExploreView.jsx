import { useEffect, useMemo, useRef, useState } from 'react';
import {
  ActionIcon,
  Alert,
  Anchor,
  Accordion,
  Badge,
  Button,
  Card,
  Group,
  Loader,
  Menu,
  Pagination,
  SegmentedControl,
  Select,
  Stack,
  Switch,
  Text,
  TextInput,
  Title,
} from '@mantine/core';
import { ArrowLeft, ArrowRight, CalendarDays, Download, Files, Globe, MoreHorizontal, RefreshCw, Search, Upload } from 'lucide-react';
import JobCard from '../components/JobCard';
import ManualJobImportModal from '../components/ManualJobImportModal';
import { ARCHIVE_SORT_OPTIONS, sortArchiveJobs } from '../utils/jobPresentation';
import './search-history.css';

const REPOST_PROVIDER_NAMES = { jev: 'JEV', gemini: 'Google Gemini CLI', codex: 'Codex CLI', opencode: 'OpenCode CLI' };

const JOBS_PER_PAGE = 20;
const RUNS_PER_PAGE = 12;

export default function ExploreView({
  countries,
  loadingCountries,
  step,
  setStep,
  country,
  setCountry,
  setCurrentView,
  setSearchCountry,
  batchTitle,
  batchJobs,
  batchLoading,
  loadBatchJobs,
  dedupedJobs,
  dedupedLoading,
  dedupedMeta,
  dedupedFuzzy,
  repostMatchingEngine,
  dedupedHireType,
  setDedupedHireType,
  loadDedupedView,
  onExportDeduped,
  onInspect,
  onStatusChange,
  onRoleDispositionChange,
  onManualImport,
}) {
  const [manualImportOpened, setManualImportOpened] = useState(false);
  const [importOutcome, setImportOutcome] = useState(null);
  const [batchSearch, setBatchSearch] = useState('');
  const [batchPage, setBatchPage] = useState(1);
  const [archiveSort, setArchiveSort] = useState('fit');
  const [dedupedSearch, setDedupedSearch] = useState('');
  const [dedupedPage, setDedupedPage] = useState(1);
  const [historyMarket, setHistoryMarket] = useState('');
  const [historyPage, setHistoryPage] = useState(1);
  const [batchReturnStep, setBatchReturnStep] = useState('dates');
  const previousStep = useRef(step);
  const historyHeading = useRef(null);
  const selectedCountry = countries.find((item) => item.code === country) || {};
  const allDates = marketDates(selectedCountry);

  useEffect(() => {
    if (previousStep.current !== step) {
      previousStep.current = step;
      historyHeading.current?.focus();
    }
  }, [step]);

  const openBatch = (...args) => {
    setBatchReturnStep(step);
    setImportOutcome(null);
    setBatchSearch('');
    setBatchPage(1);
    loadBatchJobs(...args);
  };

  const handleManualImport = async (result) => {
    setImportOutcome(result);
    await onManualImport?.(result);
  };

  if (step === 'country') {
    const runs = countries
      .filter((item) => !historyMarket || item.code === historyMarket)
      .flatMap((market) => marketDates(market).map((date) => ({ market, date })))
      .sort((a, b) => runDay(b.date).localeCompare(runDay(a.date))
        || (Number(b.date.run_num) || 0) - (Number(a.date.run_num) || 0)
        || (a.market.name || a.market.code).localeCompare(b.market.name || b.market.code));
    const pageCount = Math.max(1, Math.ceil(runs.length / RUNS_PER_PAGE));
    const activePage = Math.min(historyPage, pageCount);
    const offset = (activePage - 1) * RUNS_PER_PAGE;
    return (
      <div className="search-history">
        <ManualJobImportModal
          opened={manualImportOpened}
          onClose={() => setManualImportOpened(false)}
          countries={countries}
          defaultCountry={country}
          onImported={handleManualImport}
        />
        <div className="search-history-layout">
          <section className="search-history-index" aria-labelledby="saved-runs-heading">
            <header className="search-history-heading">
              <div>
                <h2 id="saved-runs-heading" ref={historyHeading} tabIndex={-1}>Saved searches</h2>
              </div>
              <Button variant="default" leftSection={<Upload size={15} />} onClick={() => { setImportOutcome(null); setManualImportOpened(true); }}>Upload jobs</Button>
            </header>
            {loadingCountries ? <CenterLoader /> : (
              <>
                <div className="search-history-filter">
                  {countries.length > 0 && (
                    <Select label="Market" value={historyMarket || 'all'} allowDeselect={false}
                      data={[{ value: 'all', label: 'All markets' }, ...countries.map((item) => ({ value: item.code, label: item.name || item.code }))]}
                      onChange={(value) => { setHistoryMarket(value === 'all' ? '' : value || ''); setHistoryPage(1); }} />
                  )}
                  <p role="status">{countLabel(runs.length, 'run')}{runs.length > RUNS_PER_PAGE && ` · ${offset + 1}–${Math.min(offset + RUNS_PER_PAGE, runs.length)} shown`}</p>
                </div>
                {runs.length === 0 ? (
                  <EmptyState title={countries.length === 0 ? 'No markets loaded' : 'No saved searches here'}
                    text={countries.length === 0 ? 'Market data is unavailable. You can still open Find jobs.' : 'Your searches and imports will appear here.'}
                    onRetry={historyMarket ? () => { setHistoryMarket(''); setHistoryPage(1); } : () => setCurrentView('find')}
                    action={historyMarket ? 'Show all markets' : 'Find jobs'} />
                ) : (
                  <div className="search-history-ledger">
                    <div className="search-history-columns" aria-hidden="true">
                      <span>Date</span><span>Search</span><span>Results</span>
                    </div>
                    <ul className="search-history-runs search-history-results" key={`${historyMarket}:${activePage}`}>
                      {runs.slice(offset, offset + RUNS_PER_PAGE).map(({ market, date }) => (
                        <RunCard key={`${market.code}:${date.date}`} date={date} country={market.code} countryName={market.name}
                          showMarket onOpen={openBatch} />
                      ))}
                    </ul>
                  </div>
                )}
                {pageCount > 1 && <Pagination className="search-history-pages" boundaries={1} size="sm" total={pageCount} value={activePage} onChange={setHistoryPage} />}
              </>
            )}
          </section>
          {!loadingCountries && countries.length > 0 && (
            <aside className="search-history-directory" aria-labelledby="market-directory-heading">
              <h2 id="market-directory-heading"><Globe size={19} aria-hidden="true" /> Markets</h2>
              <ul className="search-history-markets">
                {countries.map((item) => {
                  const runCount = marketDates(item).length;
                  const hasJobs = Number(item.total_jobs || 0) > 0;
                  const hasArchive = runCount > 0 || hasJobs;
                  const name = item.name || item.code;
                  const findJobs = () => { setSearchCountry(item.code); setCurrentView('find'); };
                  return (
                    <li key={item.code}>
                      <span className="search-history-code">{item.code}</span>
                      <button type="button" className="search-history-market-link"
                        aria-label={runCount ? `Browse runs for ${name}` : hasJobs ? `Browse saved roles for ${name}` : `Find jobs in ${name}`}
                        onClick={() => {
                          if (runCount) { setCountry(item.code); setStep('dates'); }
                          else if (hasJobs) openBatch(item.code, 'all', `Saved roles · ${name}`);
                          else findJobs();
                        }}>
                        <strong>{name}</strong>
                        <span>{hasArchive ? `${countLabel(runCount, 'run')}${knownCount(item.total_jobs) ? ` · ${countLabel(item.total_jobs, 'role')}` : ''}` : 'Find jobs'}</span>
                      </button>
                      <Menu position="bottom-end" withinPortal>
                        <Menu.Target><ActionIcon aria-label={`Market details for ${name}`} variant="subtle"><MoreHorizontal size={17} /></ActionIcon></Menu.Target>
                        <Menu.Dropdown>
                          <Menu.Label>{item.visa_type || 'Work pathway'}</Menu.Label>
                          {item.description && <Text size="sm" px="sm" maw={300}>{item.description}</Text>}
                          {knownCount(item.confirmed_sponsors) && <Menu.Label>{countLabel(item.confirmed_sponsors, 'confirmed sponsor')}</Menu.Label>}
                          {hasArchive && !hasJobs && <Menu.Item leftSection={<Search size={15} />} onClick={findJobs}>Find jobs</Menu.Item>}
                          {hasJobs && <Menu.Item leftSection={<Files size={15} />} onClick={() => { setDedupedSearch(''); setDedupedPage(1); loadDedupedView(item.code); }}>Compare reposts</Menu.Item>}
                        </Menu.Dropdown>
                      </Menu>
                    </li>
                  );
                })}
              </ul>
            </aside>
          )}
        </div>
      </div>
    );
  }

  if (step === 'dates') {
    const weeks = (selectedCountry.weeks || []).map(week => ({ ...week, dates: marketDates(week) })).filter(week => week.dates.length);
    return (
      <Stack gap="md" className="search-history">
        <Group className="search-history-section-heading" justify="space-between" align="center" wrap="wrap">
          <Stack gap={2}>
            <Anchor component="button" type="button" size="sm" onClick={() => setStep('country')}><ArrowLeft size={14} aria-hidden="true" /> All markets</Anchor>
            <Title order={2} ref={historyHeading} tabIndex={-1}>{selectedCountry.name || country} history</Title>
          </Stack>
          <Button variant="default" onClick={() => openBatch(country, 'all', `All runs · ${selectedCountry.name || country}`)}>View all roles</Button>
        </Group>

        {weeks.length === 0 && allDates.length === 0 ? <EmptyState title="No dated runs" text="This market has no dated search records." onRetry={() => setCurrentView('find')} action="Find jobs" /> : (
          <Stack gap="md">
            {weeks.length > 0 ? weeks.map((week) => (
              <section className="search-history-week" key={week.week_key}>
                <Group gap="xs" mb="sm">
                  <CalendarDays size={16} />
                  <Text component="h3" size="sm" fw={700}>{week.label}</Text>
                  {knownCount(week.total_jobs) && <Badge variant="light" color="gray">{week.total_jobs} roles</Badge>}
                </Group>
                <ul className="search-history-runs">
                  {(week.dates || []).map((date) => <RunCard key={date.date} date={date} country={country} countryName={selectedCountry.name} onOpen={openBatch} />)}
                </ul>
              </section>
            )) : (
              <ul className="search-history-runs">
                {allDates.map((date) => <RunCard key={date.date} date={date} country={country} countryName={selectedCountry.name} onOpen={openBatch} />)}
              </ul>
            )}
          </Stack>
        )}
      </Stack>
    );
  }

  if (step === 'batch') {
    return (
      <Stack gap="md" className="search-history">
        <Group className="search-history-section-heading" justify="space-between" align="center" wrap="wrap">
          <Stack gap={2}>
            <Anchor component="button" type="button" size="sm" onClick={() => setStep(batchReturnStep)}><ArrowLeft size={14} aria-hidden="true" /> {batchReturnStep === 'country' ? 'Saved searches' : 'Back to runs'}</Anchor>
            <Title order={2} ref={historyHeading} tabIndex={-1}>{batchTitle || 'Saved roles'}</Title>
            <Text size="sm" c="dimmed">Save roles you want to track in Pipeline.</Text>
          </Stack>
          <Group>
            {!batchLoading && <Badge variant="light" color="blue">{batchJobs.length} roles</Badge>}
            <Button variant="default" onClick={() => setCurrentView('jobs')}>Open pipeline</Button>
          </Group>
        </Group>
        {importOutcome && (
          <Alert color={importOutcome.error_count ? 'yellow' : 'blue'} title="Import complete" withCloseButton onClose={() => setImportOutcome(null)}>
            <Text size="sm">
              Imported {importOutcome.imported_count} jobs. Skipped {importOutcome.duplicate_count || 0} duplicates and {importOutcome.error_count || 0} invalid rows.
            </Text>
            {importOutcome.errors?.length > 0 && (
              <Stack gap={2} mt="xs">
                {importOutcome.errors.slice(0, 5).map((item) => <Text key={`${item.line}-${item.message}`} size="xs">Row {item.line}: {item.message}</Text>)}
                {importOutcome.errors.length > 5 && <Text size="xs">And {importOutcome.errors.length - 5} more row errors.</Text>}
              </Stack>
            )}
          </Alert>
        )}
        {batchLoading ? <CenterLoader /> : batchJobs.length === 0 ? <EmptyState title="No roles in this run" text="This batch contains no saved records." onRetry={() => setStep(batchReturnStep)} action="Choose another run" /> : (
          <ArchiveRoles jobs={batchJobs} search={batchSearch} setSearch={setBatchSearch} page={batchPage} setPage={setBatchPage}
            sort={archiveSort} setSort={setArchiveSort} searchLabel="Search roles in this run"
            onInspect={onInspect} onStatusChange={onStatusChange} onRoleDispositionChange={onRoleDispositionChange} />
        )}
      </Stack>
    );
  }

  return (
    <Stack gap="md" className="search-history">
      <Group className="search-history-section-heading" justify="space-between" align="center" wrap="wrap">
        <Stack gap={2}>
          <Anchor component="button" type="button" size="sm" onClick={() => setStep('country')}><ArrowLeft size={14} aria-hidden="true" /> All markets</Anchor>
          <Title order={2} ref={historyHeading} tabIndex={-1}>Compare reposts</Title>
          <Text size="sm" c="dimmed">An advanced view for checking likely duplicates within a market.</Text>
        </Stack>
        <Menu position="bottom-end" withinPortal>
          <Menu.Target><Button variant="default" leftSection={<MoreHorizontal size={15} />}>More</Button></Menu.Target>
          <Menu.Dropdown>
            <Menu.Item leftSection={<Download size={15} />} onClick={() => onExportDeduped('csv')}>Export CSV</Menu.Item>
            <Menu.Item leftSection={<Download size={15} />} onClick={() => onExportDeduped('report')}>Download report</Menu.Item>
          </Menu.Dropdown>
        </Menu>
      </Group>

      <Card withBorder radius="lg" padding="md">
        <Group justify="space-between" align="center" wrap="wrap">
          <Group gap="lg" wrap="wrap">
            <Switch
              label="Match likely reposts"
              description={repostMatchingEngine === 'off' ? 'Exact comparison. Optional matching is off in Settings.' : `Compare likely duplicate titles within an employer using ${REPOST_PROVIDER_NAMES[repostMatchingEngine]}.`}
              checked={repostMatchingEngine !== 'off' && (dedupedLoading ? dedupedFuzzy : dedupedMeta?.fuzzy === true)}
              disabled={repostMatchingEngine === 'off' || dedupedLoading}
              onChange={(event) => {
                const value = event.currentTarget.checked;
                setDedupedPage(1);
                loadDedupedView(country, value, dedupedHireType);
              }}
            />
            <Select
              label="Engagement type"
              w={210}
              value={dedupedHireType}
              onChange={(value) => {
                const next = value || 'ALL';
                setDedupedHireType(next);
                setDedupedPage(1);
                loadDedupedView(country, dedupedMeta?.fuzzy === true, next);
              }}
              data={HIRE_TYPE_OPTIONS}
            />
          </Group>
          <Group gap="xs">
            <Badge variant="light" color="gray">{dedupedMeta?.total_unique ?? dedupedJobs.length} unique roles</Badge>
            {dedupedMeta?.newest && <Badge variant="outline" color="gray">Newest {dedupedMeta.newest}</Badge>}
          </Group>
        </Group>
        {dedupedMeta?.counts && <Group gap="xs" mt="md">{Object.entries(dedupedMeta.counts).map(([name, count]) => <Badge key={name} variant="outline" color="gray">{name.replaceAll('_', ' ')} · {count}</Badge>)}</Group>}
      </Card>

      {dedupedMeta?.repost_warning && <Alert color="yellow" title="Repost matching">{dedupedMeta.repost_warning}</Alert>}

      {dedupedLoading ? <CenterLoader /> : dedupedJobs.length === 0 ? <EmptyState title="Nothing to deduplicate" text="No roles came back for this market and filter." onRetry={() => { setDedupedSearch(''); setDedupedPage(1); loadDedupedView(country); }} action="Refresh" /> : (
        <ArchiveRoles jobs={dedupedJobs} search={dedupedSearch} setSearch={setDedupedSearch} page={dedupedPage} setPage={setDedupedPage}
          sort={archiveSort} setSort={setArchiveSort} searchLabel="Search deduplicated roles"
          onInspect={onInspect} onStatusChange={onStatusChange} onRoleDispositionChange={onRoleDispositionChange} />
      )}
    </Stack>
  );
}

function ArchiveRoles({ jobs, search, setSearch, page, setPage, sort, setSort, searchLabel, ...jobActions }) {
  const [groupMode, setGroupMode] = useState('list');
  const [collapsedCompanies, setCollapsedCompanies] = useState(() => new Set());
  const filteredJobs = useMemo(() => {
    const query = search.trim().toLocaleLowerCase();
    const matches = query ? jobs.filter((job) => [job.title, job.company, job.location, job.level]
      .map(searchableValue).join(' ').toLocaleLowerCase().includes(query)) : jobs;
    return sortArchiveJobs(matches, sort);
  }, [jobs, search, sort]);
  const companyGroups = useMemo(() => {
    const groups = new Map();
    for (const job of filteredJobs) {
      const raw = String(job?.company || '').trim() || 'Employer unlisted';
      const key = raw.replace(/\s+/g, ' ').toLocaleLowerCase();
      if (!groups.has(key)) groups.set(key, { key, company: raw, jobs: [] });
      groups.get(key).jobs.push(job);
    }
    return [...groups.values()]
      .map((group) => {
        const scores = group.jobs.map((job) => Number(job?.fit?.score ?? job?.fit_score)).filter(Number.isFinite);
        const markets = [...new Set(group.jobs.map((job) => String(job?.country_code || job?.country || '').trim().toUpperCase()).filter(Boolean))];
        return { ...group, topFit: scores.length ? Math.max(...scores) : null, markets };
      })
      .sort((a, b) => a.company.localeCompare(b.company, undefined, { sensitivity: 'base' }));
  }, [filteredJobs]);
  const openCompanyKeys = companyGroups.filter((group) => !collapsedCompanies.has(group.key)).map((group) => group.key);
  const pageCount = Math.max(1, Math.ceil(filteredJobs.length / JOBS_PER_PAGE));
  const activePage = Math.min(page, pageCount);
  const offset = (activePage - 1) * JOBS_PER_PAGE;
  return (
    <>
      <Group className="search-history-role-filters" justify="space-between" wrap="wrap">
        <TextInput w={{ base: '100%', sm: 300 }} size="sm" placeholder="Search title, company, location…" aria-label={searchLabel}
          leftSection={<Search size={15} />} value={search}
          onChange={(event) => { setSearch(event.currentTarget.value); setPage(1); }} />
        <SegmentedControl w={190} size="xs" aria-label="Archive results view" value={groupMode}
          onChange={setGroupMode} data={[{ label: 'Roles', value: 'list' }, { label: 'Companies', value: 'companies' }]} />
        <Select size="sm" w={{ base: '100%', xs: 275 }} aria-label="Sort roles" value={sort} data={ARCHIVE_SORT_OPTIONS}
          onChange={(value) => { setSort(value || 'fit'); setPage(1); }} />
        <Text size="xs" c="dimmed">{groupMode === 'companies' ? `${companyGroups.length} employers, ${filteredJobs.length} matching roles` : filteredJobs.length === 0 ? 'No matches' : `${offset + 1}–${Math.min(offset + JOBS_PER_PAGE, filteredJobs.length)} of ${filteredJobs.length}`}</Text>
        {groupMode === 'list' && pageCount > 1 && <Pagination size="sm" total={pageCount} value={activePage} onChange={setPage} />}
      </Group>
      {sort.startsWith('salary_') && <Text size="xs" c="dimmed">Salary sorting uses stated amounts; currencies are not converted. Remote pay uses annualized USD estimates when available. Missing amounts sort last.</Text>}
      {filteredJobs.length === 0 ? <EmptyState title="No matching roles" text="Try a different employer, title, or location." onRetry={() => setSearch('')} action="Clear search" /> : groupMode === 'companies' ? (
        <Stack gap="xs">
          <Group gap="xs" wrap="wrap">
            <Button size="compact-xs" variant="subtle" disabled={openCompanyKeys.length === companyGroups.length}
              onClick={() => setCollapsedCompanies(new Set())}>Expand all</Button>
            <Button size="compact-xs" variant="subtle" disabled={openCompanyKeys.length === 0}
              onClick={() => setCollapsedCompanies(new Set(companyGroups.map((group) => group.key)))}>Collapse all</Button>
          </Group>
          <Accordion variant="default" multiple value={openCompanyKeys}
            onChange={(keys) => setCollapsedCompanies(new Set(companyGroups.map((group) => group.key).filter((key) => !keys.includes(key))))}>
            {companyGroups.map((group) => (
              <Accordion.Item key={group.key} value={group.key}>
                <Accordion.Control>
                  <Group justify="space-between" align="center" wrap="wrap" style={{ width: '100%' }}>
                    <Text fw={600} style={{ flex: '1 1 14rem', minWidth: 0, overflowWrap: 'anywhere' }}>{group.company}</Text>
                    <Group gap="md" wrap="wrap">
                      <Text size="xs" c="dimmed">{group.jobs.length} {group.jobs.length === 1 ? 'role' : 'roles'}</Text>
                      {group.markets.length > 0 && <Text size="xs" c="dimmed">{group.markets.slice(0, 3).join(', ')}</Text>}
                      {group.topFit !== null && <Text size="xs" fw={600} c="blue">Top fit {Math.round(group.topFit)}</Text>}
                    </Group>
                  </Group>
                </Accordion.Control>
                <Accordion.Panel>
                  <Stack gap={4}>
                    {group.jobs.map((job) => (
                      <JobCard key={job.id || job.job_id || job.canonical_key} job={job} {...jobActions} />
                    ))}
                  </Stack>
                </Accordion.Panel>
              </Accordion.Item>
            ))}
          </Accordion>
        </Stack>
      ) : (
        <Stack gap="sm">
          {filteredJobs.slice(offset, offset + JOBS_PER_PAGE).map((job) => (
            <JobCard key={job.id || job.job_id || job.canonical_key} job={job} {...jobActions} />
          ))}
        </Stack>
      )}
    </>
  );
}

const HIRE_TYPE_OPTIONS = [
  { value: 'ALL', label: 'All engagement types' },
  { value: 'B2B_CONTRACT', label: 'B2B contract' },
  { value: 'EOR', label: 'Employer of record' },
  { value: 'DIRECT_EMPLOYMENT', label: 'Direct employment' },
  { value: 'AI_EVAL_CONTRACT', label: 'Platform contract' },
  { value: 'UNKNOWN', label: 'Unknown' },
];


function marketDates(market) {
  const dates = market.dates?.length ? market.dates : (market.weeks || []).flatMap((week) => week.dates || []);
  return dates.filter(date => date.file !== 'registry');
}

function runDay(date) {
  return date.raw_date || String(date.date || '').slice(0, 10);
}

function knownCount(count) {
  return (typeof count === 'number' || (typeof count === 'string' && count.trim() !== ''))
    && Number.isFinite(Number(count));
}

function countLabel(count, noun) {
  return `${count} ${noun}${Number(count) === 1 ? '' : 's'}`;
}

function RunCard({ date, country, countryName, showMarket = false, onOpen }) {
  const market = countryName || country;
  const label = String(date.display_label || date.date || 'Undated run');
  const day = runDay(date);
  const year = /^\d{4}-\d{2}-\d{2}$/.test(day) ? day.slice(0, 4) : '';
  const resultCount = date.manual_import ? date.imported_count ?? date.jobs_count : date.eligible_count ?? date.jobs_count;
  const metrics = [
    knownCount(date.total_inspected) && `${date.total_inspected} inspected`,
    !date.manual_import && knownCount(date.confirmed_sponsors) && `${countLabel(date.confirmed_sponsors, 'confirmed sponsor')}`,
    date.shortlisted_count > 0 && `${date.shortlisted_count} shortlisted`,
  ].filter(Boolean);
  return (
    <li>
      <button type="button" className="search-history-run" data-import={date.manual_import ? '' : undefined}
        onClick={() => onOpen(country, date.date, `${market} · ${label}`)}>
        <span className="search-history-date">
          {year ? <time dateTime={day}>{label}</time> : <strong>{label}</strong>}
          {year && !label.includes(year) && <small>{year}</small>}
        </span>
        <span className="search-history-run-label">
          {showMarket && <strong>{market}</strong>}
          <span>{date.manual_import ? 'Manual import' : date.prompt || 'Discovery run'}</span>
        </span>
        <span className="search-history-counts">
          {knownCount(resultCount) && <strong>{resultCount} {date.manual_import ? 'imported' : knownCount(date.eligible_count) ? 'eligible' : 'postings'}</strong>}
          {metrics.length > 0 && <small>{metrics.join(' · ')}</small>}
        </span>
        <ArrowRight className="search-history-open" size={17} aria-hidden="true" />
      </button>
    </li>
  );
}

function EmptyState({ title, text, action, onRetry }) {
  return (
    <Card className="search-history-empty" withBorder radius="lg" padding="md">
      <Stack align="center" gap="xs">
        <Files size={22} />
        <Text fw={700}>{title}</Text>
        <Text size="sm" c="dimmed" ta="center">{text}</Text>
        <Button mt="xs" variant="default" leftSection={<RefreshCw size={14} />} onClick={onRetry}>{action}</Button>
      </Stack>
    </Card>
  );
}

function CenterLoader() {
  return <Card className="search-history-empty" withBorder radius="lg" padding="md"><Group justify="center" role="status"><Loader size="sm" /><Text size="sm" c="dimmed">Loading records…</Text></Group></Card>;
}

function searchableValue(value) {
  if (typeof value === 'string' || typeof value === 'number') return String(value);
  if (Array.isArray(value)) return value.map(searchableValue).join(' ');
  if (value && typeof value === 'object') return Object.values(value).map(searchableValue).join(' ');
  return '';
}
