import { useMemo, useState } from 'react';
import {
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
  SimpleGrid,
  Stack,
  Switch,
  Text,
  TextInput,
  Title,
} from '@mantine/core';
import { ArrowLeft, ArrowRight, CalendarDays, Download, Files, MoreHorizontal, RefreshCw, Search, Upload } from 'lucide-react';
import JobCard from '../components/JobCard';
import ManualJobImportModal from '../components/ManualJobImportModal';
import { ARCHIVE_SORT_OPTIONS, sortArchiveJobs } from '../utils/jobPresentation';

const JOBS_PER_PAGE = 20;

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
  setDedupedFuzzy,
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
  const selectedCountry = countries.find((item) => item.code === country) || {};
  const allDates = selectedCountry.dates || [];

  const openBatch = (...args) => {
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
    return (
      <Stack gap="md">
        <Group justify="space-between" align="flex-end" wrap="wrap">
          <PageHeading title="Search history" description="Browse past discoveries by market and run date. New searches start in Find jobs." />
          <Button leftSection={<Upload size={15} />} onClick={() => { setImportOutcome(null); setManualImportOpened(true); }}>Upload jobs</Button>
        </Group>
        <ManualJobImportModal
          opened={manualImportOpened}
          onClose={() => setManualImportOpened(false)}
          countries={countries}
          defaultCountry={country}
          onImported={handleManualImport}
        />
        {loadingCountries ? <CenterLoader /> : countries.length === 0 ? <EmptyState title="No markets loaded" text="The backend did not return country data." onRetry={() => setCurrentView('find')} action="Find jobs" /> : (
          <SimpleGrid cols={{ base: 1, sm: 2, xl: 4 }}>
            {countries.map((item) => {
              const hasJobs = Number(item.total_jobs || 0) > 0;
              return (
                <Card key={item.code} withBorder radius="lg" padding="md">
                  <Stack gap="sm">
                    <Group justify="space-between" align="flex-start">
                      <div>
                        <Text size="xs" fw={700} tt="uppercase" c="dimmed">{item.code}</Text>
                        <Title order={3} size="h4" mt={3}>{item.name}</Title>
                      </div>
                      <Badge variant="light" color={hasJobs ? 'blue' : 'gray'}>{Number(item.total_jobs || 0)} roles</Badge>
                    </Group>
                    <Stack gap={3}>
                      <Text size="sm" fw={600}>{item.visa_type || 'Work pathway'}</Text>
                      <Text size="xs" c="dimmed" lineClamp={2}>{item.description || 'No pathway details provided.'}</Text>
                    </Stack>
                    <Group gap="xs" wrap="wrap">
                      <Badge variant="outline" color="gray">{item.confirmed_sponsors || 0} confirmed sponsors</Badge>
                      <Badge variant="outline" color="gray">{item.dates?.length || 0} runs</Badge>
                    </Group>
                    <Group grow>
                      <Button
                        variant={hasJobs ? 'filled' : 'default'}
                        rightSection={<ArrowRight size={15} />}
                        onClick={() => {
                          if (hasJobs) {
                            setCountry(item.code);
                            setStep('dates');
                          } else {
                            setSearchCountry(item.code);
                            setCurrentView('find');
                          }
                        }}
                      >
                        {hasJobs ? 'Browse runs' : 'Find jobs'}
                      </Button>
                      {hasJobs && (
                        <Menu position="bottom-end" withinPortal>
                          <Menu.Target>
                            <Button variant="default" leftSection={<MoreHorizontal size={15} />}>More</Button>
                          </Menu.Target>
                          <Menu.Dropdown>
                            <Menu.Item leftSection={<Files size={15} />} onClick={() => { setDedupedSearch(''); setDedupedPage(1); loadDedupedView(item.code); }}>Compare reposts</Menu.Item>
                          </Menu.Dropdown>
                        </Menu>
                      )}
                    </Group>
                  </Stack>
                </Card>
              );
            })}
          </SimpleGrid>
        )}
      </Stack>
    );
  }

  if (step === 'dates') {
    const weeks = selectedCountry.weeks || [];
    return (
      <Stack gap="md">
        <Group justify="space-between" align="center" wrap="wrap">
          <Stack gap={2}>
            <Anchor component="button" type="button" size="xs" onClick={() => setStep('country')}><ArrowLeft size={13} /> All markets</Anchor>
            <Title order={2} size="h3">{selectedCountry.name || country} history</Title>
            <Text size="sm" c="dimmed">Past discoveries, grouped by week and date.</Text>
          </Stack>
          <Button variant="default" onClick={() => openBatch(country, 'all', `All runs · ${selectedCountry.name || country}`)}>View all roles</Button>
        </Group>

        {weeks.length === 0 && allDates.length === 0 ? <EmptyState title="No dated runs" text="Nothing has been saved for this market yet." onRetry={() => setCurrentView('find')} action="Find jobs" /> : (
          <Stack gap="md">
            {weeks.length > 0 ? weeks.map((week) => (
              <section key={week.week_key}>
                <Group gap="xs" mb="sm">
                  <CalendarDays size={16} />
                  <Text size="sm" fw={700}>{week.label}</Text>
                  <Badge variant="light" color="gray">{week.total_jobs} roles</Badge>
                </Group>
                <SimpleGrid cols={{ base: 1, sm: 2, xl: 3 }}>
                  {(week.dates || []).map((date) => <RunCard key={date.date} date={date} country={country} countryName={selectedCountry.name} onOpen={openBatch} />)}
                </SimpleGrid>
              </section>
            )) : (
              <SimpleGrid cols={{ base: 1, sm: 2, xl: 3 }}>
                {allDates.map((date) => <RunCard key={date.date} date={date} country={country} countryName={selectedCountry.name} onOpen={openBatch} />)}
              </SimpleGrid>
            )}
          </Stack>
        )}
      </Stack>
    );
  }

  if (step === 'batch') {
    return (
      <Stack gap="md">
        <Group justify="space-between" align="center" wrap="wrap">
          <Stack gap={2}>
            <Anchor component="button" type="button" size="xs" onClick={() => setStep('dates')}><ArrowLeft size={13} /> Back to runs</Anchor>
            <Title order={2} size="h3">{batchTitle || 'Saved roles'}</Title>
            <Text size="sm" c="dimmed">Save roles you want to track in Pipeline.</Text>
          </Stack>
          <Group>
            <Badge variant="light" color="blue">{batchJobs.length} roles</Badge>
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
        {batchLoading ? <CenterLoader /> : batchJobs.length === 0 ? <EmptyState title="No roles in this run" text="This batch contains no saved records." onRetry={() => setStep('dates')} action="Choose another run" /> : (
          <ArchiveRoles jobs={batchJobs} search={batchSearch} setSearch={setBatchSearch} page={batchPage} setPage={setBatchPage}
            sort={archiveSort} setSort={setArchiveSort} searchLabel="Search roles in this run"
            onInspect={onInspect} onStatusChange={onStatusChange} onRoleDispositionChange={onRoleDispositionChange} />
        )}
      </Stack>
    );
  }

  return (
    <Stack gap="md">
      <Group justify="space-between" align="center" wrap="wrap">
        <Stack gap={2}>
          <Anchor component="button" type="button" size="xs" onClick={() => setStep('country')}><ArrowLeft size={13} /> All markets</Anchor>
          <Title order={2} size="h3">Compare reposts</Title>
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
              label="Fuzzy repost merge"
              description="Compare likely duplicate titles within an employer."
              checked={dedupedFuzzy}
              onChange={(event) => {
                const value = event.currentTarget.checked;
                setDedupedFuzzy(value);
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
                loadDedupedView(country, dedupedFuzzy, next);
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
      <Group justify="space-between" wrap="wrap">
        <TextInput w={{ base: '100%', sm: 300 }} size="sm" placeholder="Search title, company, location…" aria-label={searchLabel}
          leftSection={<Search size={15} />} value={search}
          onChange={(event) => { setSearch(event.currentTarget.value); setPage(1); }} />
        <SegmentedControl w={190} size="xs" aria-label="Archive results view" value={groupMode}
          onChange={setGroupMode} data={[{ label: 'Roles', value: 'list' }, { label: 'Companies', value: 'companies' }]} />
        <Select size="sm" w={275} aria-label="Sort roles" value={sort} data={ARCHIVE_SORT_OPTIONS}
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


function RunCard({ date, country, countryName, onOpen }) {
  return (
    <Card withBorder radius="lg" padding="md">
      <Stack gap="sm">
        <Group justify="space-between" align="flex-start">
          <div>
            <Text fw={700}>{date.display_label || date.date}</Text>
            <Text size="xs" c="dimmed">{date.prompt || 'Saved discovery run'}</Text>
          </div>
          <Badge variant="light" color={date.manual_import ? 'blue' : 'gray'}>
            {date.manual_import ? `${date.imported_count || date.jobs_count || 0} imported` : `${date.jobs_count || 0} eligible`}
          </Badge>
        </Group>
        <Group gap="xs" wrap="wrap">
          {!date.manual_import && <Badge variant="outline" color="gray">{date.confirmed_sponsors || 0} confirmed</Badge>}
          <Badge variant="outline" color="gray">{date.total_inspected || 0} inspected</Badge>
          {date.shortlisted_count > 0 && <Badge variant="outline" color="yellow">{date.shortlisted_count} saved</Badge>}
        </Group>
        <Button size="xs" variant="default" rightSection={<ArrowRight size={14} />} onClick={() => onOpen(country, date.date, `${countryName} · ${date.display_label || date.date}`)}>Open this run</Button>
      </Stack>
    </Card>
  );
}

function PageHeading({ title, description }) {
  return (
    <Stack gap={4}>
      <Text size="xs" fw={700} tt="uppercase">SEARCH HISTORY</Text>
      <Title order={1} size="h2">{title}</Title>
      <Text size="sm">{description}</Text>
    </Stack>
  );
}

function EmptyState({ title, text, action, onRetry }) {
  return (
    <Card withBorder radius="lg" padding="md">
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
  return <Card withBorder radius="lg" padding="md"><Group justify="center"><Loader size="sm" /><Text size="sm" c="dimmed">Loading records…</Text></Group></Card>;
}

function searchableValue(value) {
  if (typeof value === 'string' || typeof value === 'number') return String(value);
  if (Array.isArray(value)) return value.map(searchableValue).join(' ');
  if (value && typeof value === 'object') return Object.values(value).map(searchableValue).join(' ');
  return '';
}
