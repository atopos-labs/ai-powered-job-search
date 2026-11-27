import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Accordion,
  ActionIcon,
  Badge,
  Button,
  Card,
  Checkbox,
  Group,
  Loader,
  Menu,
  Modal,
  Pagination,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Text,
  Textarea,
  TextInput,
  Title,
} from '@mantine/core';
import { Bookmark, BookmarkPlus, Briefcase, Download, Keyboard, Plus, MoreHorizontal, Search, SlidersHorizontal, Sparkles, X } from 'lucide-react';
import JobCard from '../components/JobCard';
import JobInspectorDrawer from '../components/JobInspectorDrawer';
import SavedSearchLibraryModal from '../components/SavedSearchLibraryModal';
import SearchDiffModal from '../components/SearchDiffModal';
import AppFeedback from '../components/AppFeedback';
import { ModalError } from '../hooks/useModal';
import { getJobId, getJobUrl } from '../utils/jobPresentation';
import { DEFAULT_FILTERS, PRESETS, savePresetFilters } from '../utils/shortlistUrlState';
import { SIGNAL_OPTIONS } from '../utils/jobSignals';
import { buildCompaniesQuery, buildShortlistQuery } from '../utils/shortlistQuery';

const JOBS_PER_PAGE = 20;
const EMPTY_COMPANY_KEYS = [];
const EMPTY_COMPANY_GROUPS = { jobs: {}, loading: {}, errors: {} };

const PIPELINE_STAGES = [
  { value: 'ALL', label: 'All', count: (counts) => counts?.ALL },
  { value: 'not_applied', label: 'New', count: (counts) => counts?.not_applied },
  { value: 'shortlisted', label: 'Saved', count: (counts) => counts?.shortlisted },
  { value: 'drafted', label: 'Drafting', count: (counts) => counts?.drafted },
  { value: 'applied', label: 'Applied', count: (counts) => counts?.applied },
  { value: 'interviewing', label: 'Interviewing', count: (counts) => counts?.interviewing },
  { value: 'offer', label: 'Offers', count: (counts) => counts?.offer },
  { value: 'CLOSED', label: 'Closed', count: (counts) => counts ? ['rejected', 'withdrawn', 'archived'].reduce((sum, key) => sum + Number(counts[key] || 0), 0) : undefined },
];

const LEVEL_FILTERS = [
  { value: 'ALL', label: 'All seniority' },
  { value: 'SDE_I', label: 'SDE 1 · <2 YOE' },
  { value: 'SDE_II', label: 'SDE 2 · 2–<5 YOE' },
  { value: 'SENIOR', label: 'Senior Engineer · 5–<8 YOE' },
  { value: 'STAFF', label: 'Lead / Staff · 8–<12 YOE' },
  { value: 'PRINCIPAL', label: 'Principal · 12+ YOE' },
];

const HIRE_TYPE_FILTERS = [
  { value: 'ALL', label: 'All engagement types' },
  { value: 'B2B_CONTRACT', label: 'B2B contract' },
  { value: 'EOR', label: 'Employer of record' },
  { value: 'DIRECT_EMPLOYMENT', label: 'Direct employment' },
  { value: 'AI_EVAL_CONTRACT', label: 'Platform contract' },
  { value: 'UNKNOWN', label: 'Unknown' },
];

const SORT_OPTIONS = [
  { value: 'best_fit', label: 'Best fit' },
  { value: 'signal_strength', label: 'Signals · confirmed first' },
  { value: 'signal_review', label: 'Signals · needs review first' },
  { value: 'recently_added', label: 'Recently added' },
  { value: 'recently_applied', label: 'Recently applied' },
  { value: 'next_action', label: 'Next action' },
  { value: 'company', label: 'Company · A to Z' },
];

const DATE_TYPE_OPTIONS = [
  { value: 'added', label: 'Added date' },
  { value: 'applied', label: 'Applied date' },
];

export default function ShortlistView({
  countries,
  jobs,
  total,
  stageCounts,
  jobsUpdatedAt,
  loading,
  error,
  onRetry,
  importFeedback,
  onRefreshImportedMetadata,
  refreshingImportedMetadata,
  onDismissImportFeedback,
  statusMutationError,
  clearStatusMutationError,
  page,
  setPage,
  filters,
  onFilterChange,
  onExport,
  onInspect,
  onStatusChange,
  onRoleDispositionChange,
  onOutreach,
  onAutofillV2,
  onAutofillGemini,
  autofillLoadingJobIds = [],
  onTrackApplication,
  onMarkSubmitted,
  onAddByLink,
  addJobLabel = 'Add a job',
  selectedJobIds = [],
  setSelectedJobIds,
  onBulkStatus,
  bulkUpdating = false,
  onApplyPreset,
  activePreset = null,
  presets = PRESETS,
  onSavePreset,
  onRefreshPresets,
  onOpenHelpSheet,
  splitPane = false,
  isDesktop = true,
  selectedJob = null,
  onCloseInspector,
  onVerificationSaved,
  preparationSessions = [],
  onClosePreparation,
  onPrepareApplication,
  alternateAutofillLabel,
  followUpSummary = {},
  onGoToday,
}) {
  const { country, status, roleDisposition, level, minimumScore, search, hireType, signal, sortBy, dateType, dateFrom, dateTo } = filters;
  const [savePresetModalOpen, setSavePresetModalOpen] = useState(false);
  const [libraryModalOpen, setLibraryModalOpen] = useState(false);
  const [searchDiffModalOpen, setSearchDiffModalOpen] = useState(false);
  const [newPresetLabel, setNewPresetLabel] = useState('');
  const [savingPreset, setSavingPreset] = useState(false);
  const [presetError, setPresetError] = useState('');
  const [pendingSubmit, setPendingSubmit] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [pendingStatusChange, setPendingStatusChange] = useState(null);
  const [statusNote, setStatusNote] = useState('');
  const [savingStatus, setSavingStatus] = useState(false);
  const [keyboardActiveIndex, setKeyboardActiveIndex] = useState(0);
  const [usingRowShortcuts, setUsingRowShortcuts] = useState(false);
  const [viewMode, setViewMode] = useState('list');
  const [filtersOpened, setFiltersOpened] = useState(false);
  const [companies, setCompanies] = useState([]);
  const [companiesTotal, setCompaniesTotal] = useState({ roles: 0, firms: 0 });
  const [companiesLoadedQueryKey, setCompaniesLoadedQueryKey] = useState('');
  const [companiesErrorState, setCompaniesErrorState] = useState({ queryKey: '', message: '' });
  const [companyListRetry, setCompanyListRetry] = useState(0);
  const [openCompanyGroups, setOpenCompanyGroups] = useState({ queryKey: '', keys: [] });
  const [companyGroupsState, setCompanyGroupsState] = useState({ queryKey: '', jobs: {}, loading: {}, errors: {} });
  const companyJobsRequests = useRef(new Map());
  const rowRefs = useRef([]);
  const countryOptions = [{ value: 'ALL', label: 'All markets' }, ...countries.map((item) => ({ value: item.code, label: item.name }))];
  const hasFilters = country !== 'ALL' || status !== 'ALL' || roleDisposition !== 'ACTIVE' || level !== 'ALL' || minimumScore > 0 || search || hireType !== 'ALL' || signal !== 'ALL' || sortBy !== 'best_fit' || dateFrom || dateTo;
  const shownJobs = jobs;
  const pageCount = Math.max(1, Math.ceil(total / JOBS_PER_PAGE));
  const activePage = Math.min(page, pageCount);
  const visibleJobs = shownJobs;

  const isSplitActive = Boolean(splitPane && isDesktop);
  const selectedIndex = selectedJob ? visibleJobs.findIndex((j) => getJobId(j) === getJobId(selectedJob)) : -1;
  const hasPrevJob = selectedIndex > 0;
  const hasNextJob = selectedIndex >= 0 && selectedIndex < visibleJobs.length - 1;
  const handlePrevJob = () => { if (hasPrevJob) onInspect?.(visibleJobs[selectedIndex - 1]); };
  const handleNextJob = () => { if (hasNextJob) onInspect?.(visibleJobs[selectedIndex + 1]); };

  const allVisibleSelected = visibleJobs.length > 0 && visibleJobs.every((j) => selectedJobIds.includes(getJobId(j)));
  const someVisibleSelected = visibleJobs.some((j) => selectedJobIds.includes(getJobId(j)));

  const toggleSelectAllVisible = () => {
    if (!setSelectedJobIds) return;
    if (allVisibleSelected) {
      const visibleIds = new Set(visibleJobs.map(getJobId));
      setSelectedJobIds((prev) => prev.filter((id) => !visibleIds.has(id)));
    } else {
      const visibleIds = visibleJobs.map(getJobId);
      setSelectedJobIds((prev) => Array.from(new Set([...prev, ...visibleIds])));
    }
  };

  const toggleSelectJob = useCallback((id) => {
    if (!setSelectedJobIds) return;
    setSelectedJobIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  }, [setSelectedJobIds]);

  const companiesQueryKey = useMemo(() => buildCompaniesQuery({
    ...filters, applicationStatus: status,
  }).toString(), [filters, status]);
  const companiesCacheKey = `${companiesQueryKey}:${jobsUpdatedAt}`;
  const companiesLoading = viewMode === 'companies' && companiesLoadedQueryKey !== companiesCacheKey;
  const companiesError = companiesErrorState.queryKey === companiesCacheKey ? companiesErrorState.message : '';
  const openKeys = openCompanyGroups.queryKey === companiesQueryKey ? openCompanyGroups.keys : EMPTY_COMPANY_KEYS;
  const currentCompanyGroups = companyGroupsState.queryKey === companiesCacheKey
    ? companyGroupsState
    : EMPTY_COMPANY_GROUPS;
  const { jobs: companyJobs, loading: companyJobsLoading, errors: companyJobsErrors } = currentCompanyGroups;

  useEffect(() => {
    if (viewMode !== 'companies') return;
    let cancelled = false;
    const controller = new AbortController();
    const activeCompanyRequests = companyJobsRequests.current;
    activeCompanyRequests.forEach((request) => request.abort());
    activeCompanyRequests.clear();
    fetch(`/api/jobs/companies?${companiesQueryKey}`, { headers: { Accept: 'application/json' }, signal: controller.signal })
      .then(async (res) => {
        if (!res.ok) throw new Error(`Companies request failed (${res.status})`);
        return res.json();
      })
      .then((data) => {
        if (cancelled) return;
        const list = Array.isArray(data.companies) ? data.companies : [];
        setCompanies(list);
        setCompaniesTotal({ roles: Number(data.total_roles || 0), firms: Number(data.total_companies || 0) });
        setCompaniesLoadedQueryKey(companiesCacheKey);
        setCompaniesErrorState({ queryKey: companiesCacheKey, message: '' });
      })
      .catch((err) => {
        if (cancelled || err.name === 'AbortError') return;
        setCompaniesLoadedQueryKey(companiesCacheKey);
        setCompaniesErrorState({ queryKey: companiesCacheKey, message: err.message || 'Could not load companies.' });
      });
    return () => {
      cancelled = true;
      controller.abort();
      activeCompanyRequests.forEach((request) => request.abort());
      activeCompanyRequests.clear();
    };
  }, [viewMode, companiesQueryKey, companiesCacheKey, companyListRetry]);

  const ensureCompanyJobs = useCallback((normalized, { retry = false } = {}) => {
    if (companyJobsRequests.current.has(normalized) || companyJobsLoading[normalized]) return;
    if (!retry && companyJobs[normalized]) return;

    const controller = new AbortController();
    companyJobsRequests.current.set(normalized, controller);
    setCompanyGroupsState((current) => {
      const base = current.queryKey === companiesCacheKey
        ? current
        : { queryKey: companiesCacheKey, jobs: {}, loading: {}, errors: {} };
      return {
        ...base,
        loading: { ...base.loading, [normalized]: true },
        errors: { ...base.errors, [normalized]: '' },
      };
    });
    const params = buildShortlistQuery({ ...filters, applicationStatus: status, company: normalized }, { limit: 5000 });
    fetch(`/api/jobs?${params}`, { headers: { Accept: 'application/json' }, signal: controller.signal })
      .then(async (res) => {
        if (!res.ok) throw new Error(`Company roles request failed (${res.status})`);
        return res.json();
      })
      .then((data) => {
        if (controller.signal.aborted) return;
        setCompanyGroupsState((current) => {
          if (current.queryKey !== companiesCacheKey) return current;
          return { ...current, jobs: { ...current.jobs, [normalized]: Array.isArray(data.jobs) ? data.jobs : [] } };
        });
      })
      .catch((err) => {
        if (controller.signal.aborted || err.name === 'AbortError') return;
        setCompanyGroupsState((current) => {
          if (current.queryKey !== companiesCacheKey) return current;
          return { ...current, errors: { ...current.errors, [normalized]: err.message || 'Could not load roles for this company.' } };
        });
      })
      .finally(() => {
        if (companyJobsRequests.current.get(normalized) !== controller) return;
        companyJobsRequests.current.delete(normalized);
        setCompanyGroupsState((current) => {
          if (current.queryKey !== companiesCacheKey) return current;
          return { ...current, loading: { ...current.loading, [normalized]: false } };
        });
      });
  }, [companyJobs, companyJobsLoading, companiesCacheKey, filters, status]);

  useEffect(() => {
    if (viewMode !== 'companies') return;
    openKeys.forEach((key) => ensureCompanyJobs(key));
  }, [viewMode, openKeys, ensureCompanyJobs]);

  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.isComposing || e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey) return;
      const target = e.target;
      const isInput = Boolean(target?.closest('input, textarea, select, button, a, [role="button"], [role="combobox"], [role="menuitem"]')) || target?.isContentEditable;
      const isInModal = Boolean(target?.closest('.mantine-Modal-content') || target?.closest('.mantine-Drawer-content'));
      if (isInput || isInModal || pendingStatusChange || pendingSubmit) return;

      if (e.key === '?' || (e.shiftKey && e.key === '/')) {
        e.preventDefault();
        onOpenHelpSheet?.();
        return;
      }

      if (visibleJobs.length === 0) return;
      if (viewMode !== 'list') return;

      if (e.key === 'j' || e.key === 'ArrowDown') {
        e.preventDefault();
        setUsingRowShortcuts(true);
        setKeyboardActiveIndex((prev) => {
          const next = Math.min(visibleJobs.length - 1, prev + 1);
          rowRefs.current[next]?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
          if (isSplitActive && selectedJob) {
            onInspect?.(visibleJobs[next]);
          }
          return next;
        });
      } else if (e.key === 'k' || e.key === 'ArrowUp') {
        e.preventDefault();
        setUsingRowShortcuts(true);
        setKeyboardActiveIndex((prev) => {
          const next = Math.max(0, prev - 1);
          rowRefs.current[next]?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
          if (isSplitActive && selectedJob) {
            onInspect?.(visibleJobs[next]);
          }
          return next;
        });
      } else if (e.key === 's') {
        e.preventDefault();
        const activeJob = visibleJobs[keyboardActiveIndex];
        if (activeJob) {
          const jobId = getJobId(activeJob);
          const currentStatus = activeJob.application_status || 'not_applied';
          const nextStatus = currentStatus === 'shortlisted' ? 'not_applied' : 'shortlisted';
          onStatusChange?.(jobId, nextStatus, activeJob);
        }
      } else if (e.key === 'o') {
        e.preventDefault();
        const activeJob = visibleJobs[keyboardActiveIndex];
        const url = activeJob ? getJobUrl(activeJob) : null;
        if (url) {
          window.open(url, '_blank', 'noreferrer');
        }
      } else if (e.key === 'x') {
        e.preventDefault();
        const activeJob = visibleJobs[keyboardActiveIndex];
        if (activeJob) {
          toggleSelectJob(getJobId(activeJob));
        }
      } else if (e.key === 'Enter') {
        const activeJob = visibleJobs[keyboardActiveIndex];
        if (activeJob) {
          onInspect?.(activeJob);
        }
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [visibleJobs, viewMode, keyboardActiveIndex, onOpenHelpSheet, onStatusChange, onInspect, pendingStatusChange, pendingSubmit, toggleSelectJob, isSplitActive, selectedJob]);

  useEffect(() => {
    const lastPage = Math.max(1, Math.ceil(total / JOBS_PER_PAGE));
    if (!loading && !error && page > lastPage) setPage(lastPage);
  }, [page, setPage, total, loading, error]);

  const resetFilters = () => onFilterChange(DEFAULT_FILTERS);
  const activeFilters = [
    country !== 'ALL' && ['Market', country, { country: 'ALL' }],
    status !== 'ALL' && ['Stage', PIPELINE_STAGES.find((item) => item.value === status)?.label || status, { status: 'ALL' }],
    signal !== 'ALL' && ['Signal', SIGNAL_OPTIONS.find((item) => item.value === signal)?.label || signal, { signal: 'ALL' }],
    search && ['Search', search, { search: '' }],
    level !== 'ALL' && ['Seniority', LEVEL_FILTERS.find((item) => item.value === level)?.label || level, { level: 'ALL' }],
    roleDisposition !== 'ACTIVE' && ['Validity', roleDisposition.toLowerCase(), { roleDisposition: 'ACTIVE' }],
    hireType !== 'ALL' && ['Engagement', HIRE_TYPE_FILTERS.find((item) => item.value === hireType)?.label || hireType, { hireType: 'ALL' }],
    minimumScore > 0 && ['Minimum fit', `${minimumScore}+`, { minimumScore: 0 }],
    sortBy !== 'best_fit' && ['Sort', SORT_OPTIONS.find((item) => item.value === sortBy)?.label || sortBy, { sortBy: 'best_fit' }],
    (dateFrom || dateTo) && ['Date', `${dateFrom || '…'} – ${dateTo || '…'}`, { dateFrom: '', dateTo: '' }],
  ].filter(Boolean);

  const confirmSubmitted = async () => {
    if (!pendingSubmit || !onMarkSubmitted) return;
    setSubmitting(true);
    const saved = await onMarkSubmitted(pendingSubmit);
    setSubmitting(false);
    if (saved) {
      setPendingSubmit(null);
      setPage(1);
    }
  };

  const confirmStatusChange = async () => {
    if (!pendingStatusChange || !onStatusChange) return;
    setSavingStatus(true);
    const saved = await onStatusChange(
      pendingStatusChange.jobId,
      pendingStatusChange.status,
      pendingStatusChange.job,
      false,
      statusNote.trim() || null,
    );
    setSavingStatus(false);
    if (saved) {
      setPendingStatusChange(null);
      setStatusNote('');
    }
  };

  return (
    <Stack gap="md" className="pipeline-workspace">
      <Group justify="space-between" align="center" wrap="wrap" className="workspace-page-heading">
        <div><Title order={1} size="h2">My jobs</Title>
          <Text size="sm" c="dimmed" aria-live="polite">{loading ? 'Loading jobs…' : error ? 'Job list unavailable' : total === 1 ? '1 matching job' : `${total.toLocaleString()} matching jobs`}</Text>
        </div>
        <Group gap="xs" wrap="wrap">
          {pageCount > 1 && <Pagination size="xs" total={pageCount} value={activePage} onChange={setPage} />}
          <Button size="sm" leftSection={<Plus size={16} />} disabled={!onAddByLink} onClick={onAddByLink}>{addJobLabel}</Button>
          <Menu position="bottom-end" withinPortal>
            <Menu.Target>
              <ActionIcon size="lg" variant="default" aria-label="More job actions"><MoreHorizontal size={17} /></ActionIcon>
            </Menu.Target>
            <Menu.Dropdown>
              {onGoToday && <Menu.Item onClick={onGoToday}>Follow-ups ({(followUpSummary.overdue || 0) + (followUpSummary.dueToday || 0)} due)</Menu.Item>}
              <Menu.Item leftSection={<Download size={15} />} onClick={onExport}>Export filtered roles as CSV</Menu.Item>
              <Menu.Item leftSection={<Keyboard size={15} />} onClick={onOpenHelpSheet}>Keyboard shortcuts</Menu.Item>
              <Menu.Item leftSection={<Sparkles size={15} />} onClick={() => setSearchDiffModalOpen(true)}>What's new</Menu.Item>
            </Menu.Dropdown>
          </Menu>
        </Group>
      </Group>

      <Stack gap={6} className="pipeline-controls">
        <div className="jobs-toolbar">
          <TextInput className="pipeline-search" aria-label="Search roles" placeholder="Search jobs or companies" value={search} onChange={(event) => onFilterChange({ search: event.currentTarget.value })} leftSection={<Search size={16} />} size="sm" />
          <Button variant="default" onClick={() => setFiltersOpened(!filtersOpened)} aria-expanded={filtersOpened} aria-controls="jobs-filter-panel" leftSection={<SlidersHorizontal size={15} />}>Filters</Button>
          <Menu position="bottom-end" withinPortal>
            <Menu.Target><Button size="sm" variant="default" leftSection={<Bookmark size={14} />}>Saved views</Button></Menu.Target>
            <Menu.Dropdown>
              <Menu.Label>Apply view</Menu.Label>
              {presets.map((preset) => <Menu.Item key={preset.id} onClick={() => onApplyPreset?.(preset)}>{preset.label}</Menu.Item>)}
              <Menu.Divider />
              <Menu.Item leftSection={<BookmarkPlus size={14} />} onClick={() => { setNewPresetLabel(''); setPresetError(''); setSavePresetModalOpen(true); }}>Save current view</Menu.Item>
              <Menu.Item leftSection={<Bookmark size={14} />} onClick={() => setLibraryModalOpen(true)}>Manage saved views ({presets.length})</Menu.Item>
            </Menu.Dropdown>
          </Menu>
          <SegmentedControl
            size="xs"
            aria-label="Pipeline results view"
            value={viewMode}
            onChange={setViewMode}
            data={[{ label: 'Roles', value: 'list' }, { label: 'Companies', value: 'companies' }]}
          />
        </div>
        <div id="jobs-filter-panel" hidden={!filtersOpened}>
          <SimpleGrid cols={{ base: 1, xs: 2, md: 4 }} className="jobs-filter-fields">
            <Select label="Market" data={countryOptions} value={country} onChange={(value) => value && onFilterChange({ country: value })} searchable />
            <Select label="Signal" data={SIGNAL_OPTIONS} value={signal} onChange={(value) => value && onFilterChange({ signal: value })} searchable />
            <Select label="Sort by" data={SORT_OPTIONS} value={sortBy} onChange={(value) => value && onFilterChange({ sortBy: value })} />
            <Select label="Seniority" data={LEVEL_FILTERS} value={level} onChange={(value) => value && onFilterChange({ level: value })} />
            <Select label="Engagement type" data={HIRE_TYPE_FILTERS} value={hireType} onChange={(value) => value && onFilterChange({ hireType: value })} />
            <Select label="Minimum fit score" data={[{ value: '0', label: 'Any fit' }, ...[60, 70, 80, 90].map((value) => ({ value: String(value), label: `${value}+` }))]} value={String(minimumScore)} onChange={(value) => onFilterChange({ minimumScore: Number(value || 0) })} />
            <Select label="Role validity" data={[{ value: 'ACTIVE', label: 'Active roles' }, { value: 'EXPIRED', label: 'Expired roles' }, { value: 'INVALID', label: 'Invalid roles' }, { value: 'ALL', label: 'All roles' }]} value={roleDisposition} onChange={(value) => value && onFilterChange({ roleDisposition: value })} />
            <Select label="Date type" data={DATE_TYPE_OPTIONS} value={dateType} onChange={(value) => value && onFilterChange({ dateType: value })} />
            <TextInput label="From" type="date" value={dateFrom} onChange={(event) => onFilterChange({ dateFrom: event.currentTarget.value })} />
            <TextInput label="To" type="date" value={dateTo} onChange={(event) => onFilterChange({ dateTo: event.currentTarget.value })} />
          </SimpleGrid>
        </div>
        {hasFilters && <Group justify="space-between" gap="xs" wrap="wrap">
          <Group gap={5} wrap="wrap" aria-label="Active filters">
            {activeFilters.map(([label, value, patch]) => <Badge key={label} variant="light" color="gray" rightSection={<ActionIcon size="xs" variant="transparent" aria-label={`Remove ${label} filter`} onClick={() => onFilterChange(patch)}><X size={11} /></ActionIcon>}>{label}: {value}</Badge>)}
            {hasFilters && <Button size="compact-xs" variant="subtle" onClick={resetFilters}>Clear filters</Button>}
          </Group>
        </Group>}
        <Group gap="xs" wrap="nowrap" role="group" aria-label="Filter pipeline by stage" className="pipeline-stage-filters">
            {PIPELINE_STAGES.map((stage) => {
              const selected = status === stage.value;
              const count = stage.count(stageCounts);
              return (
                <Button
                  key={stage.value}
                  size="xs"
                  variant={selected ? 'light' : 'default'}
                  color={selected ? 'blue' : undefined}
                  aria-pressed={selected}
                  onClick={() => onFilterChange({ status: stage.value })}
                >
                  {stage.label} {Number.isFinite(count) ? count : '–'}
                </Button>
              );
            })}
        </Group>
        <Select className="jobs-mobile-stage" label="Application stage" value={status}
          allowDeselect={false} onChange={value => value && onFilterChange({ status: value })}
          data={[...PIPELINE_STAGES.map(stage => ({ value: stage.value, label: `${stage.value === 'ALL' ? 'All stages' : stage.label} (${stage.count(stageCounts) ?? '…'})` })),
            ...(!PIPELINE_STAGES.some(stage => stage.value === status) ? [{ value: status, label: activeFilters.find(([name]) => name === 'Stage')?.[1]?.replaceAll('_', ' ') || status }] : [])]} />
      </Stack>



      {importFeedback && (
        <AppFeedback tone={importFeedback.status === 'duplicate' ? 'warning' : importFeedback.status === 'applied' ? 'info' : 'success'} title={importFeedback.status === 'duplicate' ? (importFeedback.metadataRefreshed ? 'Role details refreshed' : 'Role already in your pipeline') : importFeedback.status === 'applied' ? 'Added to Applied' : 'Saved to your pipeline'}>
          <Group justify="space-between" align="center" wrap="wrap">
            <Text size="sm">
              {importFeedback.error
                ? importFeedback.error
                : importFeedback.status === 'duplicate' && importFeedback.metadataRefreshed
                ? 'Updated the extracted role details. Application stage, notes, and history were preserved.'
                : importFeedback.status === 'duplicate' && importFeedback.job
                ? `${importFeedback.job.title || 'Role'} at ${importFeedback.job.company || 'the company'} already exists. Its current role file is open; nothing was changed.`
                : importFeedback.status === 'duplicate'
                ? 'This posting already exists in your pipeline. No data was changed.'
                : importFeedback.job
                ? `${importFeedback.job.title || 'Role'} at ${importFeedback.job.company || 'the company'} is ${importFeedback.status === 'applied' ? 'marked Applied' : 'Saved'}. Its details are open for review.`
                : importFeedback.status === 'applied' ? 'The role is marked Applied.' : 'The role is saved and ready for your application workflow.'}
            </Text>
            {importFeedback.status === 'duplicate' && importFeedback.refreshProposal && importFeedback.job && (
              <Button size="xs" variant="light" color="orange" loading={refreshingImportedMetadata} disabled={refreshingImportedMetadata} onClick={() => onRefreshImportedMetadata?.(getJobId(importFeedback.job), importFeedback.refreshProposal)}>
                Refresh details from link
              </Button>
            )}
            <Button size="xs" variant="subtle" onClick={onDismissImportFeedback}>Dismiss</Button>
          </Group>
        </AppFeedback>
      )}

      {(error || (loading && shownJobs.length > 0)) && (
        <AppFeedback tone={error ? 'error' : 'info'} title={error ? 'Could not refresh roles' : 'Updating roles'}>
          <Group justify="space-between" align="center" wrap="wrap">
            <Text size="sm">{error ? `${shownJobs.length ? 'Showing the last loaded results.' : 'Could not load matching roles.'} ${error}` : 'Refreshing matching roles…'}</Text>
            {error && <Button size="xs" variant="light" color="red" onClick={onRetry}>Retry</Button>}
          </Group>
        </AppFeedback>
      )}

      {viewMode === 'companies' ? (
        <Stack gap="xs">
          <Group justify="space-between" align="center" wrap="wrap">
            <Stack gap={0}>
              <Text size="sm" fw={600}>Companies</Text>
              <Text size="xs" c="dimmed">
                {companiesLoading ? 'Loading company groups…' : `${companiesTotal.firms} employers, ${companiesTotal.roles} matching roles`}
              </Text>
            </Stack>
            <Group gap="xs" wrap="wrap">
              {companies.length > 0 && <>
                <Button size="compact-xs" variant="subtle" disabled={openKeys.length === companies.length} onClick={() => setOpenCompanyGroups({ queryKey: companiesQueryKey, keys: companies.map((entry) => entry.normalized) })}>Expand all</Button>
                <Button size="compact-xs" variant="subtle" disabled={openKeys.length === 0} onClick={() => setOpenCompanyGroups({ queryKey: companiesQueryKey, keys: [] })}>Collapse all</Button>
              </>}
              {companiesError && <Button size="xs" variant="light" color="red" onClick={() => { setCompaniesLoadedQueryKey(''); setCompanyListRetry((value) => value + 1); }}>Retry</Button>}
              {companiesError && <Button size="xs" variant="subtle" onClick={() => setViewMode('list')}>Back to roles</Button>}
            </Group>
          </Group>
          {companiesError && <Text size="sm" c="red" role="alert">{companiesError}</Text>}
          {companiesLoading ? (
            <Group justify="center" py="lg"><Loader size="sm" /><Text size="sm" c="dimmed">Loading employers and matching role counts…</Text></Group>
          ) : companiesError && companies.length === 0 ? null : companies.length === 0 ? (
            <Stack align="center" gap="xs" py="lg">
              <Text fw={600}>{hasFilters ? 'No matching companies' : 'No companies to show yet'}</Text>
              <Button variant="default" disabled={!hasFilters && !onAddByLink} onClick={hasFilters ? resetFilters : onAddByLink}>{hasFilters ? 'Clear filters' : addJobLabel}</Button>
            </Stack>
          ) : (
          <>
          {openKeys.length > 0 && (
            <div className="company-group-column-heading" aria-hidden="true">
              <span>Role / employer</span>
              <span>Fit</span>
              <span>Signal</span>
              <span>Stage</span>
              <span>Date</span>
              <span>Actions</span>
            </div>
          )}
          <Accordion className="company-group-list" variant="default" multiple value={openKeys} onChange={(keys) => setOpenCompanyGroups({ queryKey: companiesQueryKey, keys })}>
              {companies.map((entry) => {
                const key = entry.normalized;
                const roles = companyJobs[key] || [];
                const busy = companyJobsLoading[key];
                const rolesError = companyJobsErrors[key];
                return (
                  <Accordion.Item key={key} value={key}>
                    <Accordion.Control>
                      <Group justify="space-between" align="center" wrap="wrap" style={{ width: '100%' }}>
                        <Text fw={600} style={{ flex: '1 1 14rem', minWidth: 0, overflowWrap: 'anywhere' }}>{entry.company}</Text>
                        <Group gap="md" wrap="wrap">
                          <Text size="xs" c="dimmed">{entry.count} {entry.count === 1 ? 'role' : 'roles'}</Text>
                          {(entry.countries || []).length > 0 && <Text size="xs" c="dimmed">{entry.countries.slice(0, 3).join(', ')}</Text>}
                          {entry.top_fit != null && Number.isFinite(Number(entry.top_fit)) && <Text size="xs" fw={600} c="dimmed">Top fit {Math.round(Number(entry.top_fit))}</Text>}
                        </Group>
                      </Group>
                    </Accordion.Control>
                    <Accordion.Panel>
                      {busy ? (
                        <Group justify="center" py="xs"><Loader size="xs" /><Text size="xs" c="dimmed">Loading roles…</Text></Group>
                      ) : rolesError ? (
                        <Group justify="space-between" wrap="wrap">
                          <Text size="xs" c="red">{rolesError}</Text>
                          <Button size="xs" variant="light" onClick={() => ensureCompanyJobs(key, { retry: true })}>Retry</Button>
                        </Group>
                      ) : roles.length === 0 ? (
                        <Text size="xs" c="dimmed">No matching roles are available. Refresh the pipeline to update this group.</Text>
                      ) : (
                        <Stack className="company-group-roles" gap={4}>
                          {roles.map((job) => (
                            <JobCard
                              key={job.id || job.job_id || job.canonical_key}
                              job={job}
                              shortlistMode
                              onSignalFilter={(value) => onFilterChange({ signal: value })}
                              selectable
                              selected={selectedJobIds.includes(getJobId(job))}
                              onToggleSelect={toggleSelectJob}
                              onInspect={onInspect}
                              onStatusChange={(jobId, nextStatus, targetJob) => {
                                if (nextStatus === 'applied') { clearStatusMutationError?.(); setPendingSubmit(targetJob); return; }
                                clearStatusMutationError?.();
                                setPendingStatusChange({ jobId, status: nextStatus, job: targetJob });
                                setStatusNote('');
                              }}
                              onRoleDispositionChange={onRoleDispositionChange}
                              onOutreach={onOutreach}
                              onAutofillV2={onAutofillV2}
                              onAutofillGemini={onAutofillGemini}
                              alternateAutofillLabel={alternateAutofillLabel}
                              onTrackApplication={onTrackApplication}
                              autofillV2Loading={autofillLoadingJobIds.includes(getJobId(job))}
                              autofillV2Disabled={autofillLoadingJobIds.includes(getJobId(job))}
                              autofillGeminiLoading={autofillLoadingJobIds.includes(getJobId(job))}
                              autofillGeminiDisabled={autofillLoadingJobIds.includes(getJobId(job))}
                              onMarkSubmitted={setPendingSubmit}
                            />
                          ))}
                        </Stack>
                      )}
                    </Accordion.Panel>
                  </Accordion.Item>
                );
              })}
            </Accordion>
          </>
          )}
        </Stack>
      ) : loading && shownJobs.length === 0 ? (
        <Card withBorder radius="lg" padding="md"><Group justify="center"><Loader size="sm" /><Text size="sm" c="dimmed">Loading your roles…</Text></Group></Card>
      ) : error && shownJobs.length === 0 ? null : shownJobs.length === 0 ? (
        <Card withBorder radius="lg" padding="md">
          <Stack align="center" gap="xs" py="lg" ta="center">
            <Briefcase size={26} aria-hidden="true" />
            <Title order={2} size="h4">{hasFilters ? 'No jobs match this view' : 'Add your first job'}</Title>
            <Text size="sm" c="dimmed">{hasFilters ? status === 'applied' ? 'After you submit on the employer’s site, mark the job as Applied here.' : 'Try a different search or clear your filters.' : 'Save a posting to track its application stage and your next follow-up.'}</Text>
            <Button variant="default" disabled={!hasFilters && !onAddByLink} onClick={hasFilters ? resetFilters : onAddByLink}>{hasFilters ? 'Clear filters' : addJobLabel}</Button>
          </Stack>
        </Card>
      ) : (
        <>
          {selectedJobIds.length > 0 && (
            <Card withBorder radius="md" padding="xs">
              <Group justify="space-between" align="center" wrap="wrap">
                <Group gap="sm" align="center">
                  <Badge size="md" variant="filled" color="blue">
                    {selectedJobIds.length} {selectedJobIds.length === 1 ? 'role' : 'roles'} selected
                  </Badge>
                  <Button size="xs" variant="subtle" onClick={() => setSelectedJobIds?.([])}>Clear selection</Button>
                </Group>
                <Group gap="xs">
                  <Button
                    size="xs"
                    color="blue"
                    loading={bulkUpdating}
                    onClick={() => onBulkStatus?.(selectedJobIds, 'shortlisted')}
                  >
                    Save selected
                  </Button>
                  <Button
                    size="xs"
                    variant="default"
                    color="orange"
                    loading={bulkUpdating}
                    onClick={() => onBulkStatus?.(selectedJobIds, 'archived')}
                  >
                    Archive selected
                  </Button>
                </Group>
              </Group>
            </Card>
          )}

          <div className={`pipeline-results${isSplitActive && selectedJob ? ' pipeline-results--inspecting' : ''}`}>
            <div className="pipeline-list">
              <Checkbox className="pipeline-mobile-select-all" size="xs" label="Select all visible roles"
                checked={allVisibleSelected} indeterminate={someVisibleSelected && !allVisibleSelected}
                onChange={toggleSelectAllVisible} aria-label="Select all visible roles" />
              <div className="pipeline-table" role="table" aria-label="Pipeline roles">
                <div role="rowgroup">
                  <div className="pipeline-table-heading" role="row">
                    <span className="pipeline-heading-role" role="columnheader"><Checkbox size="xs"
                      checked={allVisibleSelected} indeterminate={someVisibleSelected && !allVisibleSelected}
                      onChange={toggleSelectAllVisible} aria-label="Select all visible roles" />Role / employer</span>
                    <span role="columnheader">Fit</span>
                    <span role="columnheader">Signal</span>
                    <span role="columnheader">Stage</span>
                    <span role="columnheader">Date</span>
                    <span role="columnheader" aria-label="Actions" />
                  </div>
                </div>
                <Stack gap={4} role="rowgroup">
                  {visibleJobs.map((job, idx) => (
                    <div key={job.id || job.job_id || job.canonical_key} ref={(el) => (rowRefs.current[idx] = el)} role="presentation">
                      <JobCard
                        job={job}
                        shortlistMode
                        onSignalFilter={(value) => onFilterChange({ signal: value })}
                        selectable
                        selected={selectedJobIds.includes(getJobId(job))}
                        isKeyboardActive={usingRowShortcuts && idx === keyboardActiveIndex}
                        onToggleSelect={toggleSelectJob}
                        onInspect={onInspect}
                        onStatusChange={(jobId, nextStatus, targetJob) => {
                          if (nextStatus === 'applied') {
                            clearStatusMutationError?.();
                            setPendingSubmit(targetJob);
                            return;
                          }
                          clearStatusMutationError?.();
                          setPendingStatusChange({ jobId, status: nextStatus, job: targetJob });
                          setStatusNote('');
                          clearStatusMutationError?.();
                        }}
                        onRoleDispositionChange={onRoleDispositionChange}
                        onOutreach={onOutreach}
                        onAutofillV2={onAutofillV2}
                        onAutofillGemini={onAutofillGemini}
                        alternateAutofillLabel={alternateAutofillLabel}
                        onTrackApplication={onTrackApplication}
                        autofillV2Loading={autofillLoadingJobIds.includes(getJobId(job))}
                        autofillV2Disabled={autofillLoadingJobIds.includes(getJobId(job))}
                        autofillGeminiLoading={autofillLoadingJobIds.includes(getJobId(job))}
                        autofillGeminiDisabled={autofillLoadingJobIds.includes(getJobId(job))}
                        onMarkSubmitted={setPendingSubmit}
                      />
                    </div>
                  ))}
                </Stack>
              </div>
            </div>
            {isSplitActive && selectedJob && (
              <aside className="pipeline-inspector">
                <JobInspectorDrawer
                  key={getJobId(selectedJob) || 'empty-split-role'}
                  job={selectedJob}
                  onClose={onCloseInspector || (() => onInspect?.(null))}
                  onUpdateStatus={onStatusChange}
                  onRoleDispositionChange={onRoleDispositionChange}
                  onOutreach={onOutreach}
                  onVerificationSaved={onVerificationSaved}
                      preparationSessions={preparationSessions}
                      onClosePreparation={onClosePreparation}
                      onPrepare={onPrepareApplication}
                  layoutMode="split"
                  onPrevJob={handlePrevJob}
                  onNextJob={handleNextJob}
                  hasPrevJob={hasPrevJob}
                  hasNextJob={hasNextJob}
                  jobIndex={selectedIndex >= 0 ? selectedIndex : undefined}
                  totalJobs={visibleJobs.length}
                />
              </aside>
            )}
          </div>
        </>
      )}

      <Modal opened={Boolean(pendingStatusChange)} onClose={() => { if (!savingStatus) { setPendingStatusChange(null); clearStatusMutationError?.(); } }} centered size="sm" title="Update application status?">
        <Stack gap="md">
          <Text size="sm">Move <b>{pendingStatusChange?.job?.title}</b> at <b>{pendingStatusChange?.job?.company}</b> to <b>{pendingStatusChange?.status?.replaceAll('_', ' ')}</b>?</Text>
          <ModalError error={statusMutationError} title="Status was not saved" />
          <Textarea label="Optional timeline note" placeholder="Why did the status change? What did the recruiter say?" value={statusNote} onChange={(event) => setStatusNote(event.currentTarget.value)} minRows={2} maxRows={4} maxLength={4000} />
          <Group justify="flex-end">
            <Button variant="default" onClick={() => { setPendingStatusChange(null); clearStatusMutationError?.(); }} disabled={savingStatus}>Cancel</Button>
            <Button color="blue" onClick={confirmStatusChange} loading={savingStatus}>Save status</Button>
          </Group>
        </Stack>
      </Modal>

      <Modal opened={Boolean(pendingSubmit)} onClose={() => !submitting && setPendingSubmit(null)} centered size="sm" title="Mark as applied?">
        <Stack gap="md">
          <Text size="sm">Confirm that you submitted <b>{pendingSubmit?.title}</b> to <b>{pendingSubmit?.company}</b> on the employer’s site. This only updates your local tracker; it does not submit anything.</Text>
          <ModalError error={statusMutationError} title="Applied status was not saved" />
          <Group justify="flex-end">
            <Button variant="default" onClick={() => { setPendingSubmit(null); clearStatusMutationError?.(); }} disabled={submitting}>Not yet</Button>
            <Button color="blue" onClick={confirmSubmitted} loading={submitting}>Yes, mark applied</Button>
          </Group>
        </Stack>
      </Modal>

      <Modal opened={savePresetModalOpen} onClose={() => !savingPreset && setSavePresetModalOpen(false)} centered size="sm" title="Save current search preset">
        <Stack gap="md">
          <Text size="sm" c="dimmed">Saves your current market, level, status, score, and search filters for fast 1-click recall.</Text>
          <TextInput
            label="Preset name"
            placeholder="e.g. High Fit Remote Python"
            value={newPresetLabel}
            onChange={(e) => setNewPresetLabel(e.currentTarget.value)}
            error={presetError}
            data-autofocus
          />
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setSavePresetModalOpen(false)} disabled={savingPreset}>Cancel</Button>
            <Button
              color="blue"
              onClick={async () => {
                if (!newPresetLabel.trim()) {
                  setPresetError('Preset name is required.');
                  return;
                }
                setSavingPreset(true);
                setPresetError('');
                try {
                  await onSavePreset?.({
                    label: newPresetLabel.trim(),
                    filters: savePresetFilters(filters),
                  });
                  setSavePresetModalOpen(false);
                } catch (err) {
                  setPresetError(err.message || 'Could not save preset.');
                } finally {
                  setSavingPreset(false);
                }
              }}
              loading={savingPreset}
            >
              Save preset
            </Button>
          </Group>
        </Stack>
      </Modal>

      <SavedSearchLibraryModal
        opened={libraryModalOpen}
        onClose={() => setLibraryModalOpen(false)}
        presets={presets}
        onApplyPreset={onApplyPreset}
        onRefreshPresets={onRefreshPresets}
      />

      <SearchDiffModal
        opened={searchDiffModalOpen}
        onClose={() => setSearchDiffModalOpen(false)}
        searchKey={activePreset || 'DEFAULT'}
        presetLabel={presets.find((p) => p.id === activePreset)?.label || 'All stored roles in this market'}
        country={country}
        onInspectRole={onInspect}
      />
    </Stack>
  );
}
