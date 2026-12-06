import { lazy, startTransition, Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import {
  ActionIcon,
  Alert,
  AppShell,
  Burger,
  Button,
  Checkbox,
  Container,
  Drawer,
  Group,
  Kbd,
  MantineProvider,
  Modal,
  NavLink,
  Stack,
  Tabs,
  Text,
  Tooltip,
  Menu,
  useMantineColorScheme,
  localStorageColorSchemeManager,
} from '@mantine/core';
import { useDisclosure, useLocalStorage, useMediaQuery, useSetState } from '@mantine/hooks';
import { Bookmark, Briefcase, CalendarCheck, ChevronDown, Keyboard, Moon, MoreHorizontal, Plus, RefreshCw, Search, Sparkles, Sun, Settings2 } from 'lucide-react';
import FindJobsHeader from './components/discovery/FindJobsHeader';
import SearchWorkflowGuide from './components/discovery/SearchWorkflowGuide';
const SearchSetup = lazy(() => import('./components/discovery/SearchSetup'));
const ScoutView = lazy(() => import('./views/ScoutView'));
const ExploreView = lazy(() => import('./views/ExploreView'));
const ShortlistView = lazy(() => import('./views/ShortlistView'));
const ConfigView = lazy(() => import('./views/ConfigView'));
const ExtensionConnect = lazy(() => import('./views/ExtensionConnect'));
const TodayView = lazy(() => import('./views/TodayView'));
import WorkspaceSetup from './components/WorkspaceSetup';
import JobInspectorDrawer from './components/JobInspectorDrawer';
import OutreachComposer from './components/OutreachComposer';
import ApplicationTrackerModal from './components/ApplicationTrackerModal';
import ManualJobLinkModal from './components/ManualJobLinkModal';
const ManualJobImportModal = lazy(() => import('./components/ManualJobImportModal'));
import CommandPaletteModal from './components/CommandPaletteModal';
import KeyboardShortcutsModal from './components/KeyboardShortcutsModal';
import SourceHealthModal from './components/SourceHealthModal';
import OutcomeFunnelModal from './components/OutcomeFunnelModal';
import PreferenceFeedbackModal from './components/PreferenceFeedbackModal';
import { getJobId, hasUsableApplicationUrl, postingCheckIsFresh } from './utils/jobPresentation';
import { discoveryBatch } from './utils/discoveryPresentation';
import { patchLoadedJobs } from './utils/jobWorkspace';
import { buildShortlistQuery } from './utils/shortlistQuery';
import { useQueryRequest, useRequestMutation, useResourceQuery } from './hooks/useRequests';
import { parseUrlState, serializeUrlState, PRESETS, DEFAULT_FILTERS, presetFilters } from './utils/shortlistUrlState';
import { DEFAULT_PALETTE, WORKSPACE_PALETTES, getWorkspaceAccentColors, workspacePaletteVariables, workspaceVariantColors } from './utils/workspaceThemes';

const colorSchemeManager = localStorageColorSchemeManager({ key: 'foreign-job-search-theme-v2' });
const NEUTRAL_GRAY = ['#fafafa', '#f2f2f2', '#e5e5e5', '#d4d4d4', '#b8b8b8', '#969696', '#767676', '#616161', '#404040', '#262626'];
const SURFACE_EASING = 'cubic-bezier(.16, 1, .3, 1)';
const DIALOG_TRANSITION = {
  in: { opacity: 1, transform: 'scale(1)' },
  out: { opacity: 0, transform: 'scale(.985)' },
  transitionProperty: 'opacity, transform',
};
const DRAWER_TRANSITION = {
  in: { opacity: 1, transform: 'translateX(0)' },
  out: { opacity: 0, transform: 'translateX(12px)' },
  transitionProperty: 'opacity, transform',
};

const AUTOFILL_CLI_NAMES = { gemini: 'Google Antigravity (AGY)', codex: 'Codex', opencode: 'OpenCode' };

const COUNTRY_FALLBACKS = [
  { code: 'UK', name: 'United Kingdom', visa_type: 'Skilled Worker Visa' },
  { code: 'CA', name: 'Canada', visa_type: 'Global Talent Stream / LMIA' },
  { code: 'DE', name: 'Germany', visa_type: 'EU Blue Card' },
  { code: 'NL', name: 'Netherlands', visa_type: 'Highly Skilled Migrant' },
  { code: 'IE', name: 'Ireland', visa_type: 'Critical Skills Permit' },
  { code: 'AU', name: 'Australia', visa_type: 'Skills in Demand visa' },
  { code: 'REMOTE', name: 'Global Remote', visa_type: 'Remote employment / contract' },
];

const NAV_ITEMS = [
  { id: 'today', label: 'Today', icon: CalendarCheck },
  { id: 'find', label: 'Find jobs', icon: Sparkles },
  { id: 'jobs', label: 'My jobs', icon: Briefcase },
  { id: 'settings', label: 'Settings', icon: Settings2 },
];

export default function App() {
  const [storedPalette, setPalette] = useLocalStorage({
    key: 'job-search-workspace-palette',
    defaultValue: DEFAULT_PALETTE,
    getInitialValueInEffect: false,
  });
  const paletteId = typeof storedPalette === 'string' && Object.hasOwn(WORKSPACE_PALETTES, storedPalette)
    ? storedPalette : DEFAULT_PALETTE;
  const palette = WORKSPACE_PALETTES[paletteId];
  const customPalette = paletteId !== DEFAULT_PALETTE;

  useLayoutEffect(() => {
    const root = document.documentElement;
    root.dataset.jobSearchWorkspace = '';
    if (customPalette) root.dataset.appPalette = paletteId;
    else delete root.dataset.appPalette;
    return () => {
      delete root.dataset.jobSearchWorkspace;
      delete root.dataset.appPalette;
    };
  }, [customPalette, paletteId]);

  const cssVariablesResolver = useMemo(
    () => customPalette ? () => workspacePaletteVariables(palette) : undefined,
    [customPalette, palette],
  );
  const theme = useMemo(() => ({
    fontFamily: '"Segoe UI Variable", "Segoe UI", system-ui, sans-serif',
    headings: { fontFamily: 'inherit', fontWeight: '600' },
    primaryColor: 'teal',
    primaryShade: 6,
    ...(customPalette && {
      variantColorResolver: workspaceVariantColors,
      other: { workspaceArtwork: palette.accentRamp },
    }),
    respectReducedMotion: true,
    components: {
      Modal: { defaultProps: { closeButtonProps: { 'aria-label': 'Close dialog' }, transitionProps: { transition: DIALOG_TRANSITION, duration: 220, exitDuration: 140, timingFunction: SURFACE_EASING } } },
      Drawer: { defaultProps: { closeButtonProps: { 'aria-label': 'Close panel' }, transitionProps: { transition: DRAWER_TRANSITION, duration: 240, exitDuration: 160, timingFunction: SURFACE_EASING } } },
      Accordion: { defaultProps: { transitionDuration: 220 } },
      Menu: { defaultProps: { transitionProps: { transition: 'fade', duration: 140, exitDuration: 90, timingFunction: SURFACE_EASING } } },
    },
    defaultRadius: 'md',
    radius: { xs: '4px', sm: '5px', md: '7px', lg: '10px', xl: '14px' },
    colors: {
      ...getWorkspaceAccentColors(palette),
      grape: NEUTRAL_GRAY,
      cyan: NEUTRAL_GRAY,
      gray: NEUTRAL_GRAY,
      dark: customPalette
        ? [palette.dark.text, palette.dark.text, palette.dark.muted, palette.dark.inputLine, palette.dark.divider,
          palette.dark.wash, palette.dark.surface, palette.dark.raised, palette.dark.canvas, palette.dark.canvas]
        : ['#eff4ec', '#dae4d9', '#b0c4b2', '#8ba48f', '#647d68', '#425a47', '#293e31', '#213328', '#192a21', '#142219'],
    },
  }), [customPalette, palette]);

  return (
    <MantineProvider colorSchemeManager={colorSchemeManager} defaultColorScheme="light"
      cssVariablesResolver={cssVariablesResolver} theme={theme}>
      {window.location.pathname === '/extension/connect' ? (
        <Suspense fallback={<Text role="status" p="md">Opening connection request…</Text>}>
          <ExtensionConnect />
        </Suspense>
      ) : <Workspace paletteId={paletteId} setPalette={setPalette} />}
    </MantineProvider>
  );
}

function Workspace({ paletteId, setPalette }) {
  const initialUrlState = useMemo(() => parseUrlState(window.location.search), []);
  const urlSyncMountedRef = useRef(false);
  const restoringUrlRef = useRef(false);
  const [currentView, setCurrentView] = useState(() => initialUrlState.view === 'find' || ['explore', 'scout'].includes(initialUrlState.view) || (initialUrlState.view === 'jobs' && initialUrlState.tab === 'history') ? 'find' : initialUrlState.view || 'jobs');
  const contentRef = useRef(null);
  const previousViewRef = useRef(currentView);
  useLayoutEffect(() => {
    if (previousViewRef.current === currentView) return;
    previousViewRef.current = currentView;
    if (!contentRef.current?.animate || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const animation = contentRef.current.animate([{ opacity: .72 }, { opacity: 1 }], { duration: 180, easing: SURFACE_EASING });
    return () => animation.cancel();
  }, [currentView]);
  const [myJobsTab, setMyJobsTab] = useState(() => ['explore', 'scout'].includes(initialUrlState.view) ? 'history' : initialUrlState.tab || 'pipeline');
  const [settingsDirty, setSettingsDirty] = useState(false);
  const [settingsEntry, setSettingsEntry] = useState('candidate');
  const workspaceInfo = useResourceQuery('Could not load workspace information', '/api/workspace');
  const demo = workspaceInfo.data?.demo === true;
  const addJobLabel = demo ? 'Import CSV' : 'Add a job';
  const { colorScheme, setColorScheme, toggleColorScheme } = useMantineColorScheme();
  const isDarkMode = colorScheme === 'dark';
  function changePalette(nextId) {
    const mode = WORKSPACE_PALETTES[nextId].preferredMode;
    setPalette(nextId);
    if (mode) setColorScheme(mode);
  }
  const [mobileNavOpened, mobileNav] = useDisclosure(false);
  const desktopNav = useMediaQuery('(min-width: 48em)');
  const closeMobileNav = mobileNav.close;
  useEffect(() => { if (desktopNav) closeMobileNav(); }, [desktopNav, closeMobileNav]);
  const [workspaceRefreshing, setWorkspaceRefreshing] = useState({ countries: false, shortlist: false, queue: false });

  const countriesQuery = useResourceQuery('Countries request failed', '/api/countries', { strictJson: true, statusOnly: true, initialOnlyLoading: true });
  const countries = Array.isArray(countriesQuery.data?.countries) ? countriesQuery.data.countries : [];
  const countriesLoading = countriesQuery.loading || workspaceRefreshing.countries;
  const fetchCountries = countriesQuery.refresh;
  const [searchOptions, setSearchOptions] = useSetState({
    country: 'UK', engineOverride: null, analysisOverride: null, guidance: '', level: 'ALL',
    dryRun: false, auditDrops: false,
  });
  const [appSettings, setAppSettings] = useState(null);
  const [runCriteria, setRunCriteria] = useState({});
  const [streamReconnecting, setStreamReconnecting] = useState(false);
  const focusRunHeading = useRef(false);
  const [searchIsRunning, setSearchIsRunning] = useState(false);
  const [searchLogs, setSearchLogs] = useState([]);
  const [searchCompletedBatch, setSearchCompletedBatch] = useState(null);
  const [searchRunStatus, setSearchRunStatus] = useState(null);
  const [searchProgress, setSearchProgress] = useState(null);
  const [traceEvents, setTraceEvents] = useState([]);
  const [agentConfig, setAgentConfig] = useState(null);
  const [activeRunId, setActiveRunId] = useState(null);
  const [stopRequest, setStopRequest] = useState(null);
  const eventSourceRef = useRef(null);

  const [loadedJobs, setLoadedJobs] = useSetState({
    batch: [], deduped: [], shortlist: [], total: 0,
    selected: initialUrlState.jobId ? { job_id: initialUrlState.jobId, _pendingUrlLoad: true } : null,
    shortlistQueryKey: '',
  });
  const { batch: batchJobs, deduped: dedupedJobs, shortlist: shortlistJobs, total: shortlistTotal, selected: selectedJob } = loadedJobs;
  const setSelectedJob = useCallback((value) => setLoadedJobs((current) => ({
    selected: typeof value === 'function' ? value(current.selected) : value,
  })), [setLoadedJobs]);
  const patchJob = useCallback((jobId, change, options) => {
    setLoadedJobs((current) => patchLoadedJobs(current, jobId, change, options));
  }, [setLoadedJobs]);

  const [exploreStep, setExploreStep] = useState('country');
  const [exploreCountry, setExploreCountry] = useState('UK');
  const [batchTitle, setBatchTitle] = useState('');
  const [batchLoading, setBatchLoading] = useState(false);
  const [dedupedLoading, setDedupedLoading] = useState(false);
  const [dedupedMeta, setDedupedMeta] = useState(null);
  const [dedupedFuzzy, setDedupedFuzzy] = useState(false);
  const [dedupedHireType, setDedupedHireType] = useState('ALL');

  const [shortlistPage, setShortlistPage] = useState(() => initialUrlState.page || 1);
  const [shortlistFilters, setShortlistFilters] = useState(() => presetFilters(initialUrlState));
  const [shortlistSearchQuery, setShortlistSearchQuery] = useState(() => initialUrlState.search || '');
  const updateShortlistFilters = useCallback((patch) => {
    setShortlistFilters((current) => ({ ...current, ...patch }));
    setShortlistPage(1);
  }, []);
  const [selectedJobIds, setSelectedJobIds] = useState([]);
  const [bulkUpdating, setBulkUpdating] = useState(false);
  const [activePreset, setActivePreset] = useState(null);
  const presetsQuery = useResourceQuery('Could not load presets', '/api/search/presets', { strictJson: true, statusOnly: true });
  const presets = Array.isArray(presetsQuery.data?.presets) ? presetsQuery.data.presets : PRESETS;
  const fetchPresets = presetsQuery.refresh;
  const actionQueueQuery = useResourceQuery('Follow-up queue request failed', '/api/applications/action-queue', { strictJson: true, statusOnly: true, initialOnlyLoading: true });
  const actionQueue = {
    as_of: actionQueueQuery.data?.as_of,
    items: Array.isArray(actionQueueQuery.data?.items) ? actionQueueQuery.data.items : [],
    overdue_count: Number(actionQueueQuery.data?.overdue_count || 0),
    due_today_count: Number(actionQueueQuery.data?.due_today_count || 0),
    upcoming_count: Number(actionQueueQuery.data?.upcoming_count || 0),
  };
  const actionQueueLoading = actionQueueQuery.loading || workspaceRefreshing.queue;
  const fetchActionQueue = actionQueueQuery.refresh;
  const preparationSessionsQuery = useResourceQuery('Could not load preparation sessions', '/api/applications/preparation-sessions', {
    strictJson: true, statusOnly: true,
    refetchInterval: ({ state }) => Array.isArray(state.data)
      && state.data.some((session) => ['INSPECTING', 'NEEDS_USER'].includes(session.state)) ? 5000 : false,
  });
  const preparationSessions = Array.isArray(preparationSessionsQuery.data) ? preparationSessionsQuery.data : [];
  const [manualLinkOpened, setManualLinkOpened] = useState(false);
  const [manualImportFeedback, setManualImportFeedback] = useState(null);
  const [refreshingImportedMetadata, setRefreshingImportedMetadata] = useState(false);
  const [actionFeedback, setActionFeedback] = useState(null);
  const [statusMutationError, setStatusMutationError] = useState('');
  const [commandPaletteOpen, setCommandPaletteOpen] = useState(false);
  const [shortcutsHelpOpen, setShortcutsHelpOpen] = useState(false);
  const [sourceHealthOpened, setSourceHealthOpened] = useState(false);
  const [outcomeFunnelOpened, setOutcomeFunnelOpened] = useState(false);
  const [preferenceFeedbackOpened, setPreferenceFeedbackOpened] = useState(false);

  const jobDetailsCacheRef = useRef(new Map());
  const urlRoleRequestRef = useRef(null);
  const trackingReturnFocusRef = useRef(null);
  const [outreachJob, setOutreachJob] = useState(null);
  const [trackingJob, setTrackingJob] = useState(null);
  const [pendingAutofill, setPendingAutofill] = useState(null);
  const [attachResumeConfirmed, setAttachResumeConfirmed] = useState(true);
  const [postingRecheckLoading, setPostingRecheckLoading] = useState(false);
  const [autofillLoadingJobIds, setAutofillLoadingJobIds] = useState([]);
  const autofillLaunchesRef = useRef(new Set());
  const isDesktop = useMediaQuery('(min-width: 1280px)', true);
  const isSplitActive = Boolean(isDesktop && currentView === 'jobs');
  const selectedIndex = selectedJob ? shortlistJobs.findIndex((j) => getJobId(j) === getJobId(selectedJob)) : -1;
  const hasPrevJob = selectedIndex > 0;
  const hasNextJob = selectedIndex >= 0 && selectedIndex < shortlistJobs.length - 1;
  const handlePrevJob = useCallback(() => {
    if (hasPrevJob) setSelectedJob(shortlistJobs[selectedIndex - 1]);
  }, [hasPrevJob, selectedIndex, shortlistJobs, setSelectedJob]);
  const handleNextJob = useCallback(() => {
    if (hasNextJob) setSelectedJob(shortlistJobs[selectedIndex + 1]);
  }, [hasNextJob, selectedIndex, shortlistJobs, setSelectedJob]);
  const closeRoleInspector = useCallback(() => {
    const titleId = selectedJob ? `pipeline-role-title-${encodeURIComponent(getJobId(selectedJob))}` : null;
    setSelectedJob(null);
    urlRoleRequestRef.current = null;
    if (titleId) window.requestAnimationFrame(() => document.getElementById(titleId)?.focus());
  }, [selectedJob, setSelectedJob]);

  const { run: runDefaultsRequest, cancel: cancelDefaultsRequest } = useQueryRequest();
  const { run: runBatchRequest } = useQueryRequest();
  const { run: runRecoveryRequest, cancel: cancelRecoveryRequest } = useQueryRequest();
  const { run: runDedupedRequest } = useQueryRequest();
  const { mutate: runAction } = useRequestMutation();

  const marketOptions = countries.length ? countries : COUNTRY_FALLBACKS;
  const marketSelectOptions = marketOptions.map(({ code, name }) => ({ value: code, label: name }));
  const repostMatchingEngine = demo ? 'off' : appSettings?.repost_matching_engine || 'off';
  const savedBrowserEngine = appSettings?.use_jev_browser === false ? 'direct' : appSettings?.default_engine || 'direct';
  const savedAnalysisEngine = appSettings?.default_analysis_engine || 'jev';
  const browserEngine = searchOptions.engineOverride ?? savedBrowserEngine;
  const analysisEngine = searchOptions.analysisOverride ?? savedAnalysisEngine;
  const browserDiscovery = browserEngine !== 'direct';
  const compactSearch = useMediaQuery('(max-width: 60em)');
  const workflowGuide = <SearchWorkflowGuide market={marketOptions.find(item => item.code === searchOptions.country)?.name}
    compact={compactSearch} dryRun={searchOptions.dryRun} browserDiscovery={browserDiscovery} />;
  const codexModel = appSettings?.codex_model || 'gpt-6-luna';
  const defaultTraceAgent = runtimeAgent({
    analysis_engine: analysisEngine,
    browser_cli: { codex: 'Codex CLI', opencode: 'OpenCode CLI', gemini: 'Google Antigravity (AGY)' }[browserEngine],
    browser_model: { codex: codexModel, opencode: appSettings?.opencode_model, gemini: appSettings?.gemini_model || 'gemini-3.8-flash' }[browserEngine],
    analysis_cli: { codex: 'Codex CLI', opencode: 'OpenCode CLI', gemini: 'Google Gemini CLI', jev: 'JEV (Typesafe)' }[analysisEngine],
    analysis_model: {
      codex: codexModel,
      opencode: appSettings?.opencode_model,
      gemini: appSettings?.gemini_analysis_model,
      jev: appSettings?.jev_model || 'jev-latest',
    }[analysisEngine],
  });
  const traceAgent = agentConfig || defaultTraceAgent;

  const shortlistQueryFilters = useMemo(() => ({
    ...shortlistFilters, applicationStatus: shortlistFilters.status, search: shortlistSearchQuery,
  }), [shortlistFilters, shortlistSearchQuery]);
  const shortlistParams = buildShortlistQuery({ ...shortlistQueryFilters, offset: (shortlistPage - 1) * 20 }, { limit: 20 });
  const shortlistQueryKey = shortlistParams.toString();
  const shortlistQuery = useResourceQuery('Could not load roles.', `/api/jobs?${shortlistParams}`);
  const shortlistIsCurrent = loadedJobs.shortlistQueryKey === shortlistQueryKey;
  const fetchShortlistJobs = shortlistQuery.refresh;
  const shortlistLoading = shortlistQuery.loading || workspaceRefreshing.shortlist;
  const shortlistError = shortlistQuery.error;
  useEffect(() => {
    if (!shortlistQuery.data || shortlistQuery.isPlaceholderData) return;
    setLoadedJobs({ shortlist: Array.isArray(shortlistQuery.data.jobs) ? shortlistQuery.data.jobs : [],
      total: Number.isFinite(shortlistQuery.data.total) ? shortlistQuery.data.total : 0,
      shortlistQueryKey });
  }, [shortlistQuery.data, shortlistQuery.dataUpdatedAt, shortlistQuery.isPlaceholderData, shortlistQueryKey, setLoadedJobs]);

  useEffect(() => {
    const timer = window.setTimeout(() => setShortlistSearchQuery(shortlistFilters.search.trim()), 300);
    return () => window.clearTimeout(timer);
  }, [shortlistFilters.search]);

  const applyDiscoveryDefaults = useCallback((defaults = {}) => {
    const settings = defaults.settings || {};
    setAppSettings(settings);
    setSearchOptions((current) => ({
      country: settings.default_country || current.country,
      level: settings.default_level || current.level,
      guidance: settings.default_guidance || '', dryRun: Boolean(settings.dry_run),
      auditDrops: Boolean(settings.audit_rejections),
    }));
  }, [setSearchOptions]);

  useEffect(() => {
    void runDefaultsRequest('Configuration request failed', { url: '/api/configuration/defaults' }, {
      strictJson: true, statusOnly: true,
      onSuccess: (data) => applyDiscoveryDefaults(data),
      onError: (error) => console.error('Failed to load scout defaults:', error),
    });
    return cancelDefaultsRequest;
  }, [runDefaultsRequest, cancelDefaultsRequest, applyDiscoveryDefaults]);

  // Keep the Find jobs history route canonical while accepting legacy links.
  useEffect(() => {
    const serialized = serializeUrlState({
      ...shortlistFilters, search: shortlistSearchQuery,
      view: currentView,
      tab: currentView === 'find' ? myJobsTab : 'pipeline',
      page: shortlistPage,
      jobId: getJobId(selectedJob),
    });
    const newSearch = serialized ? `?${serialized}` : '';
    if (window.location.search !== newSearch) {
      const newUrl = `${window.location.pathname}${newSearch}${window.location.hash}`;
      const shouldReplace = !urlSyncMountedRef.current || restoringUrlRef.current;
      window.history[shouldReplace ? 'replaceState' : 'pushState'](null, '', newUrl);
    }
    urlSyncMountedRef.current = true;
    restoringUrlRef.current = false;
  }, [currentView, myJobsTab, shortlistFilters, shortlistSearchQuery, shortlistPage, selectedJob]);

  // Handle browser back / forward navigation
  useEffect(() => {
    const handlePopState = () => {
      restoringUrlRef.current = true;
      if (currentView === 'settings' && settingsDirty && !window.confirm('You have unsaved settings. Leave without saving?')) {
        window.history.go(1);
        return;
      }
      const parsed = parseUrlState(window.location.search);
      const legacyHistory = ['explore', 'scout'].includes(parsed.view) || (parsed.view === 'jobs' && parsed.tab === 'history');
      setCurrentView(legacyHistory ? 'find' : parsed.view || 'jobs');
      setMyJobsTab(legacyHistory ? 'history' : parsed.view === 'find' ? parsed.tab || 'pipeline' : 'pipeline');
      setShortlistFilters(presetFilters(parsed));
      setShortlistSearchQuery(parsed.search || '');
      setShortlistPage(parsed.page || 1);
      urlRoleRequestRef.current = null;
      setSelectedJob(parsed.jobId ? { job_id: parsed.jobId, _pendingUrlLoad: true } : null);
    };
    window.addEventListener('popstate', handlePopState);
    return () => window.removeEventListener('popstate', handlePopState);
  }, [currentView, settingsDirty, setSelectedJob]);

  // Global shortcut: Ctrl+K / Cmd+K / "/" to open Command Palette
  useEffect(() => {
    const handleKeyDown = (event) => {
      const isInput = ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName) || document.activeElement?.isContentEditable;
      if (!commandPaletteOpen && document.querySelector('[role="dialog"]')) return;
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setCommandPaletteOpen((prev) => !prev);
      } else if (event.key === '/' && !isInput) {
        event.preventDefault();
        setCommandPaletteOpen(true);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [commandPaletteOpen]);

  useEffect(() => () => eventSourceRef.current?.close(), []);

  const loadBatchJobs = useCallback((country, date, label) => {
    setExploreCountry(country);
    setBatchTitle(label || date || 'All saved roles');
    setExploreStep('batch');
    const params = new URLSearchParams({ country, limit: '5000', status: 'ALL' });
    if (date && date !== 'all') params.set('date', date);
    return runBatchRequest('Run request failed', { url: `/api/jobs?${params}` }, {
      strictJson: true, statusOnly: true, setLoading: setBatchLoading,
      onSuccess: (data) => {
        setLoadedJobs({ batch: Array.isArray(data.jobs) ? data.jobs : [] });
      },
      onError: (error) => { console.error('Failed to load saved roles:', error); setLoadedJobs({ batch: [] }); },
    });
  }, [runBatchRequest, setLoadedJobs]);

  useEffect(() => {
    void runRecoveryRequest('Discovery recovery request failed', { url: '/api/skills/runs/latest' }, {
      strictJson: true, statusOnly: true,
      onSuccess: ({ run }) => {
        if (!run) return;
        const events = Array.isArray(run.events) ? run.events : [];
        const logs = events
          .map((event) => String(event?.text || event?.output || '').trim())
          .filter(Boolean)
          .slice(-500);
        const status = String(run.status || 'UNKNOWN').toUpperCase();
        setSearchRunStatus(status);
        setRunCriteria({ country: run.country, dryRun: run.dry_run === true });
        setSearchLogs(status === 'RUNNING' ? [] : logs);
        setSearchProgress(run.progress || null);
        setAgentConfig(runtimeAgent(run));
        if (status === 'RUNNING') {
          setMyJobsTab('activity');
          setActiveRunId(run.run_id);
          setSearchIsRunning(true);
          setCurrentView('find');
          const eventSource = new EventSource(`/api/skills/stream/${encodeURIComponent(run.run_id)}`);
          eventSourceRef.current = eventSource;
          let streamConnected = false;
          let streamDisconnected = false;
          eventSource.onopen = () => {
            if (eventSourceRef.current !== eventSource) return;
            setStreamReconnecting(false);
            if (!streamConnected) {
              setSearchLogs(previous => [...previous, '[RECOVERY] Reconnected to the running discovery; saved events are replaying.'].slice(-500));
            } else if (streamDisconnected) {
              setSearchLogs(previous => [...previous, '[STREAM] Live updates reconnected; missed events are replaying.'].slice(-500));
            }
            streamConnected = true;
            streamDisconnected = false;
          };
          eventSource.onmessage = (event) => {
            if (eventSourceRef.current !== eventSource) return;
            try {
              const payload = JSON.parse(event.data);
              if (payload.progress && (payload.type === 'progress' || payload.type === 'done')) setSearchProgress(payload.progress);
              if (payload.type === 'analysis' && payload.analysis_warning) {
                setSearchCompletedBatch(discoveryBatch(payload, run));
              }
              const text = String(payload.text || payload.output || '').trim();
              if (text) setSearchLogs((previous) => [...previous, text].slice(-500));
              if (payload.type === 'done') {
                const terminalStatus = String(payload.status || 'COMPLETED').toUpperCase();
                setSearchRunStatus(terminalStatus);
                setSearchIsRunning(false);
                setStreamReconnecting(false);
                setActiveRunId(null);
                setSearchCompletedBatch(discoveryBatch({ ...payload, status: terminalStatus }, run));
                eventSource.close();
                if (eventSourceRef.current === eventSource) eventSourceRef.current = null;
              }
            } catch (error) {
              console.warn('Could not read recovered scout event:', error);
            }
          };
          eventSource.onerror = () => {
            if (eventSourceRef.current !== eventSource || streamDisconnected) return;
            streamDisconnected = true;
            setStreamReconnecting(true);
            setSearchLogs(previous => [...previous, '[STREAM] Live updates disconnected. Reconnecting; the run and Stop control remain active.'].slice(-500));
          };
        } else {
          setActiveRunId(null);
          setSearchIsRunning(false);
        }
        const doneEvent = [...events].reverse().find((event) => event?.type === 'done');
        const count = Number(run.saved_jobs ?? doneEvent?.saved_jobs ?? doneEvent?.saved_jobs_count ?? 0);
        const batchKey = run.batch_key || doneEvent?.batch_key;
        if (Number.isFinite(count) && (batchKey || count > 0 || run.analysis_warning || doneEvent || status === 'FAILED' || status === 'PARTIAL')) {
          setSearchCompletedBatch(discoveryBatch({ ...run, status }, doneEvent));
        }
      },
      onError: (error) => console.warn('Could not restore recent discovery run:', error),
    });
    return cancelRecoveryRequest;
  }, [runRecoveryRequest, cancelRecoveryRequest]);

  const handleManualImportComplete = useCallback(async (result) => {
    await fetchCountries();
    await loadBatchJobs(
      result.country_code,
      result.date,
      `${result.country_code} · Manual import · ${result.imported_count} jobs`,
    );
  }, [fetchCountries, loadBatchJobs]);

  const handleManualLinkImportComplete = useCallback(async (result) => {
    setMyJobsTab('pipeline');
    setCurrentView('jobs');
    const isDuplicate = Boolean(result?.duplicate);
    const importedStatus = isDuplicate ? 'ALL' : result?.application_status === 'applied' ? 'applied' : 'shortlisted';
    const country = result?.country_code || 'UK';
    updateShortlistFilters({ ...DEFAULT_FILTERS, country, status: importedStatus });
    setShortlistSearchQuery('');
    fetchShortlistJobs();
    setManualImportFeedback({ status: isDuplicate ? 'duplicate' : importedStatus, job: null, refreshProposal: result?.refresh_proposal || null });
    try {
      if (!result?.job_id) throw new Error('The job was saved, but the response did not include its record ID. Refresh the pipeline to find it.');
      const detail = await runAction((status) => `Shortlist request failed (${status})`, `/api/jobs/${encodeURIComponent(result.job_id)}?country=${encodeURIComponent(country)}`, undefined, {
        strictJson: true, statusOnly: true, throwOnError: true,
      });
      jobDetailsCacheRef.current.set(result.job_id, detail);
      setLoadedJobs((current) => ({ shortlist: [detail, ...current.shortlist.filter((item) => getJobId(item) !== result.job_id)].slice(0, 20) }));
      setSelectedJob(detail);
      setManualImportFeedback({ status: isDuplicate ? 'duplicate' : importedStatus, job: detail, refreshProposal: result?.refresh_proposal || null });
    } catch (error) {
      setManualImportFeedback({ status: isDuplicate ? 'duplicate' : importedStatus, job: null, refreshProposal: result?.refresh_proposal || null, error: `${isDuplicate ? 'The role already exists, but its details could not be opened.' : 'The role was added, but its details could not be opened.'} ${error?.message || ''}`.trim() });
    }
    await Promise.all([fetchActionQueue(), fetchCountries()]);
  }, [fetchActionQueue, fetchCountries, fetchShortlistJobs, runAction, updateShortlistFilters, setSelectedJob, setLoadedJobs]);

  const handleRefreshImportedMetadata = useCallback(async (jobId, proposal) => {
    if (refreshingImportedMetadata) return;
    setRefreshingImportedMetadata(true);
    try {
      const data = await runAction((status) => `Could not refresh role details (${status})`, `/api/jobs/${encodeURIComponent(jobId)}/metadata/refresh`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(proposal),
      }, { strictJson: true, rawDetail: true, throwOnError: true });
      jobDetailsCacheRef.current.set(jobId, data.job);
      patchJob(jobId, () => data.job);
      setManualImportFeedback((current) => current?.job && getJobId(current.job) === jobId
        ? { ...current, job: data.job, refreshProposal: null, metadataRefreshed: true }
        : current);
    } catch (error) {
      setManualImportFeedback((current) => ({ ...current, error: `Details were not changed. ${error?.message || ''}`.trim() }));
    } finally {
      setRefreshingImportedMetadata(false);
    }
  }, [refreshingImportedMetadata, runAction, patchJob]);

  const handleImportedRoleVerificationSaved = useCallback((verifiedJob) => {
    const jobId = getJobId(verifiedJob);
    if (jobId) jobDetailsCacheRef.current.set(jobId, verifiedJob);
    setSelectedJob(verifiedJob);
    patchJob(jobId, () => verifiedJob);
    fetchShortlistJobs();
    fetchActionQueue();
  }, [fetchActionQueue, patchJob, setSelectedJob, fetchShortlistJobs]);

  const inspectJob = useCallback(async (job) => {
    if (!job) return;
    const jobId = getJobId(job);
    setSelectedJob(job);
    if (!jobId || job.description_text) {
      if (jobId && job?.description_text) jobDetailsCacheRef.current.set(jobId, job);
      return;
    }
    const cachedDetails = jobDetailsCacheRef.current.get(jobId);
    if (cachedDetails) {
      setSelectedJob(cachedDetails);
      return;
    }
    try {
      const country = job.country_code || 'ALL';
      const details = await runAction((status) => `Could not load role details (${status}).`, `/api/jobs/${encodeURIComponent(jobId)}?country=${encodeURIComponent(country)}`, undefined, {
        strictJson: true, statusOnly: true, throwOnError: true,
      });
      jobDetailsCacheRef.current.set(jobId, details);
      setSelectedJob((current) => getJobId(current) === jobId ? details : current);
    } catch (error) {
      setActionFeedback({ title: 'Role details could not load', message: error?.message || 'Retry by opening this role again.', color: 'red' });
    }
  }, [runAction, setSelectedJob]);

  const loadDedupedView = useCallback((country, fuzzy = false, hireType = dedupedHireType) => {
    const useFuzzy = fuzzy && repostMatchingEngine !== 'off';
    setDedupedFuzzy(useFuzzy);
    setExploreCountry(country);
    setExploreStep('deduped');
    setLoadedJobs({ deduped: [] });
    setDedupedMeta(null);
    const params = new URLSearchParams({ country, include_dropped: 'true', limit: '5000', fuzzy: String(useFuzzy) });
    if (hireType && hireType !== 'ALL') params.set('hire_type', hireType);
    return runDedupedRequest('Deduplicated view request failed', { url: `/api/deduped?${params}` }, {
      strictJson: true, statusOnly: true, setLoading: setDedupedLoading,
      onSuccess: (data) => {
        setLoadedJobs({ deduped: Array.isArray(data.jobs) ? data.jobs : [] });
        setDedupedMeta(data);
      },
      onError: (error) => console.error('Failed to build deduplicated view:', error),
    });
  }, [dedupedHireType, repostMatchingEngine, runDedupedRequest, setLoadedJobs]);

  const handleStatusChange = async (jobId, newStatus, job = null, confirmedSubmission = false, notes = null, appliedAt = null) => {
    if (!jobId) return false;
    setStatusMutationError('');
    const country = job?.country_code || exploreCountry || 'UK';
    // Apply the change immediately. The status endpoint rewrites the ledger,
    // registry, and dated job files, so waiting for it leaves the star looking
    // dead for over a second. Roll back if the write fails.
    const previous = loadedJobs;
    patchJob(jobId, { application_status: newStatus });
    try {
      await runAction((status) => `Status update failed (${status})`, `/api/jobs/${encodeURIComponent(jobId)}/status?country=${encodeURIComponent(country)}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ application_status: newStatus, confirmed_submission: confirmedSubmission, notes: notes || undefined, applied_at: appliedAt || undefined }),
      }, { strictJson: true, detailFallback: true, throwOnError: true });
      jobDetailsCacheRef.current.delete(jobId);
      fetchCountries();
      fetchShortlistJobs();
      fetchActionQueue();
      const stage = String(newStatus || '').replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase());
      setActionFeedback({ title: 'Pipeline updated', message: `${job?.title || 'Role'}${job?.company ? ` at ${job.company}` : ''} is now ${stage}.`, color: 'blue' });
      return true;
    } catch (error) {
      console.error('Failed to update application status:', error);
      setLoadedJobs((current) => ({ ...previous, total: current.total }));
      setStatusMutationError(error.message || 'Could not update application status.');
      return false;
    }
  };

  const handleRoleDispositionChange = async (job, roleDisposition) => {
    const jobId = getJobId(job);
    if (!jobId || !['ACTIVE', 'EXPIRED', 'INVALID'].includes(roleDisposition)) return false;
    setStatusMutationError('');
    const previous = loadedJobs;
    patchJob(jobId, { role_disposition: roleDisposition }, { shortlistDisposition: shortlistFilters.roleDisposition });
    try {
      await runAction((status) => `Role update failed (${status})`, `/api/jobs/${encodeURIComponent(jobId)}/disposition`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ role_disposition: roleDisposition }),
      }, { strictJson: true, detailFallback: true, throwOnError: true });
      jobDetailsCacheRef.current.delete(jobId);
      fetchShortlistJobs();
      const label = roleDisposition === 'ACTIVE' ? 'active again' : roleDisposition.toLowerCase();
      setActionFeedback({ title: 'Role updated', message: `${job?.title || 'Role'}${job?.company ? ` at ${job.company}` : ''} marked ${label}.`, color: 'blue' });
      return true;
    } catch (error) {
      setLoadedJobs(previous);
      setStatusMutationError(error.message || 'Could not update the role.');
      setActionFeedback({ title: 'Role update was not saved', message: error.message || 'Could not update the role. Retry the change.', color: 'red' });
      return false;
    }
  };

  const handleApplyPreset = useCallback((preset) => {
    setActivePreset(preset.id);
    const filters = presetFilters(preset.filters);
    setShortlistFilters((current) => ({ ...filters, roleDisposition: current.roleDisposition }));
    setShortlistSearchQuery(filters.search);
    setShortlistPage(1);
    setSelectedJobIds([]);
  }, []);

  const handleSavePreset = useCallback(async (presetData) => {
    await runAction('Could not save preset.', '/api/search/presets', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(presetData),
    }, { rawDetail: true, skipSuccessBody: true, throwOnError: true });

    await fetchPresets();
  }, [fetchPresets, runAction]);

  const handleCommandPaletteNavigate = useCallback((view, tab, preset) => {
    const isHistory = view === 'explore' || view === 'scout' || tab === 'history';
    const targetView = ['explore', 'scout'].includes(view) ? 'find' : view === 'shortlist' ? 'jobs' : view;
    if (targetView && currentView === 'settings' && settingsDirty && targetView !== 'settings' && !window.confirm('You have unsaved settings. Leave without saving?')) return false;
    startTransition(() => {
      if (targetView) setCurrentView(targetView);
      if (view || tab) setMyJobsTab(isHistory ? 'history' : tab === 'activity' ? 'activity' : 'pipeline');
      if (preset) handleApplyPreset(preset);
    });
    return true;
  }, [currentView, settingsDirty, handleApplyPreset]);

  const handleBulkStatus = useCallback(async (jobIds, targetStatus) => {
    if (!jobIds || jobIds.length === 0) return;
    setBulkUpdating(true);
    setStatusMutationError('');
    try {
      const data = await runAction((status) => `Bulk update failed (${status})`, '/api/jobs/bulk-status', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          job_ids: jobIds,
          application_status: targetStatus,
          country: shortlistFilters.country === 'ALL' ? undefined : shortlistFilters.country,
        }),
      }, { strictJson: true, rawDetail: true, throwOnError: true });
      setSelectedJobIds([]);
      fetchCountries();
      fetchShortlistJobs();
      fetchActionQueue();
      const performedAt = Date.now();
      const prevStates = data.previous_states || {};
      setActionFeedback({
        title: 'Bulk update completed',
        message: `Updated ${data.updated_count} roles to ${targetStatus === 'shortlisted' ? 'Saved' : 'Archived'}.`,
        color: 'blue',
        undo: async () => {
          if (Date.now() - performedAt > 60000) {
            setActionFeedback({
              title: 'Undo expired',
              message: 'This bulk action was performed over 60 seconds ago and can no longer be undone automatically.',
              color: 'red',
            });
            return;
          }
          const groups = {};
          for (const [id, prev] of Object.entries(prevStates)) {
            const normalizedPrev = prev === 'saved' ? 'shortlisted' : prev;
            if (!groups[normalizedPrev]) groups[normalizedPrev] = [];
            groups[normalizedPrev].push(id);
          }
          let hasConflict = false;
          let conflictMessage = '';
          for (const [prevStatus, ids] of Object.entries(groups)) {
            try {
              await runAction('Conflicting state.', '/api/jobs/bulk-status', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                  job_ids: ids,
                  application_status: prevStatus,
                  country: shortlistFilters.country === 'ALL' ? undefined : shortlistFilters.country,
                  notes: 'Restored prior status via Undo.',
                  expected_current_status: targetStatus,
                }),
              }, { strictJson: true, rawDetail: true, throwOnError: true });
            } catch (error) {
              if (!error.status) throw error;
              hasConflict = true;
              conflictMessage = error.detail;
              break;
            }
          }
          fetchCountries();
          fetchShortlistJobs();
          fetchActionQueue();
          if (hasConflict) {
            setActionFeedback({
              title: 'Undo conflict',
              message: conflictMessage || 'Cannot undo: one or more roles have already moved to a different stage.',
              color: 'red',
            });
          } else {
            setActionFeedback({
              title: 'Undone',
              message: `Undid bulk status change for ${data.updated_count} roles.`,
              color: 'blue',
            });
          }
        },
      });
    } catch (err) {
      setStatusMutationError(err.message || 'Could not complete bulk update');
    } finally {
      setBulkUpdating(false);
    }
  }, [fetchActionQueue, fetchCountries, fetchShortlistJobs, shortlistFilters.country, runAction]);

  const updateApplicationTracking = async (job, updates) => {
    const jobId = getJobId(job);
    if (!jobId) return false;
    try {
      await runAction((status) => `Tracking update failed (${status})`, `/api/applications/${encodeURIComponent(jobId)}/tracking?country=${encodeURIComponent(job?.country_code || 'UK')}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(updates),
      }, { strictJson: true, rawDetail: true, throwOnError: true });
      await fetchActionQueue();
      return true;
    } catch (error) {
      setActionFeedback({ title: 'Follow-up was not saved', message: error.message || 'Could not update the follow-up. Retry the change.', color: 'red' });
      return false;
    }
  };

  const handleCompleteAction = async (item) => {
    const completedAction = String(item?.next_action || '').trim();
    return updateApplicationTracking(item, {
      next_action: null,
      next_action_due_at: null,
      note: completedAction ? `Completed next action: ${completedAction}` : 'Completed next action.',
    });
  };

  const handleSnoozeAction = async (item, days = 7) => {
    const prevDueAt = item?.next_action_due_at || null;
    const ok = await updateApplicationTracking(item, {
      snooze_days: days,
    });
    if (ok) {
      setActionFeedback({
        title: 'Follow-up snoozed',
        message: `Snoozed follow-up for ${item?.title || 'role'} by ${days} days.`,
        color: 'blue',
        undo: async () => {
          await updateApplicationTracking(item, {
            next_action: item?.next_action || 'Follow up',
            next_action_due_at: prevDueAt,
            note: 'Undid snooze; restored prior reminder due date.',
          });
          setActionFeedback({
            title: 'Snooze undone',
            message: 'Restored prior follow-up reminder date.',
            color: 'blue',
          });
        },
      });
    }
    return ok;
  };

  const handleClosePreparation = async (session) => {
    const preparationId = session?.session_id;
    if (!preparationId) return false;
    try {
      await runAction((status) => `Could not close preparation session (${status}).`, `/api/applications/preparation-sessions/${encodeURIComponent(preparationId)}/close`, { method: 'POST' }, { strictJson: true, rawDetail: true, throwOnError: true });
      await preparationSessionsQuery.refresh();
      setActionFeedback({ title: 'Preparation session closed', message: `Completed review for ${session.title || 'this role'}.`, color: 'blue' });
      return true;
    } catch (error) {
      setActionFeedback({ title: 'Session is still open', message: error.message || 'Close the application window and retry.', color: 'red' });
      return false;
    }
  };

  const handleResolveLaunch = async (session) => {
    const jobId = getJobId(session);
    if (!jobId || !window.confirm('First check that no AGY or Codex preparation window is still running for this role. Clear the previous launch lock and allow a new attempt?')) return false;
    try {
      await runAction('Could not resolve the previous launch', `/api/applications/${encodeURIComponent(jobId)}/resolve-launch-ownership`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ confirm_no_running_process: true }),
      }, { strictJson: true, rawDetail: true, throwOnError: true });
      setActionFeedback({ title: 'Launch checked', message: 'The saved launch lock was cleared when no owned agent process was running. Retry preparation if needed.', color: 'blue' });
      return true;
    } catch (error) {
      setActionFeedback({ title: 'Previous agent may still be running', message: error.message || 'Close the AGY or Codex window and check again.', color: 'red' });
      return false;
    }
  };

  const handleTrackingSaved = async () => {
    await fetchActionQueue();
    fetchShortlistJobs();
  };

  const launchAutofillV2 = async (job, { attachResume, engine }) => {
    const jobId = getJobId(job);
    if (!jobId || autofillLaunchesRef.current.has(jobId)) return;
    autofillLaunchesRef.current.add(jobId);
    setAutofillLoadingJobIds([...autofillLaunchesRef.current]);
    try {
      const payload = await runAction(`Could not start ${AUTOFILL_CLI_NAMES[engine]} auto-fill.`, '/api/applications/autofill-v2/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          job_id: jobId,
          engine,
          attach_resume_confirmed: Boolean(attachResume),
          posting_reviewed: true,
        }),
      }, { strictJson: true, throwOnError: true });
      if (payload.tracker_updated) {
        patchJob(jobId, { application_status: 'drafted' }, { includeSelected: false });
      }
      void preparationSessionsQuery.refresh();
      fetchCountries();
      fetchShortlistJobs();
      fetchActionQueue();

      const warnings = Array.isArray(payload.warnings) && payload.warnings.length
        ? `\n\nNotes: ${payload.warnings.join(' ')}`
        : '';
      const cliName = AUTOFILL_CLI_NAMES[payload.engine || engine];
      setActionFeedback({ title: `${cliName} interactive auto-fill started`, message: `${cliName} opened in a separate interactive terminal and is preparing the form for ${payload.title || job?.title || 'this role'} in Chrome. Watch the terminal for progress and respond to any prompts. Review every answer and submit on the employer site, then mark it Applied in Pipeline.${warnings}`, color: 'blue' });
    } catch (error) {
      setActionFeedback({ title: 'Auto-fill could not start', message: error.message || 'Retry or review the role details.', color: 'red' });
    } finally {
      autofillLaunchesRef.current.delete(jobId);
      setAutofillLoadingJobIds([...autofillLaunchesRef.current]);
    }
  };

  const openAutofill = (job, mode) => {
    if (!hasUsableApplicationUrl(job)) {
      setActionFeedback({ title: 'Auto-fill needs an application link', message: 'Add an exact HTTPS requisition URL before preparing this role.', color: 'yellow' });
      return;
    }
    const reasons = [...new Set([...(job?.eligibility?.reasons || []), ...(job?.hard_disqualifiers || [])])];
    const statusWarning = job?.posting_status && job.posting_status !== 'OPEN' ? `Posting status: ${job.posting_status}.` : '';
    const eligibilityWarning = job?.application_eligible !== true || statusWarning
      ? `Suitability checks: ${reasons.length ? reasons.map((reason) => String(reason).replaceAll('_', ' ').toLowerCase()).join('; ') : 'not passed or not verified'}. ${statusWarning} AI preparation will continue; review the employer form carefully before submitting.`
      : '';
    setAttachResumeConfirmed(true);
    setPendingAutofill({ job, mode, error: '', blocked: false, eligibilityWarning });
  };

  const savedAutofillEngine = appSettings?.default_autofill_engine;
  const defaultAutofillEngine = Object.hasOwn(AUTOFILL_CLI_NAMES, savedAutofillEngine) ? savedAutofillEngine : 'gemini';
  const handlePrepareDefault = (job) => openAutofill(job, defaultAutofillEngine);
  const defaultAutofillLabel = `Prepare with ${AUTOFILL_CLI_NAMES[defaultAutofillEngine]}`;
  const alternateAutofillOptions = Object.entries(AUTOFILL_CLI_NAMES)
    .filter(([engine]) => engine !== defaultAutofillEngine)
    .map(([engine, label]) => ({ engine, label: `Prepare with ${label}` }));

  const continueWithPreviousPostingCheck = () => {
    if (!pendingAutofill || pendingAutofill.blocked) return;
    const { job, mode } = pendingAutofill;
    setPendingAutofill(null);
    void launchAutofillV2(job, { attachResume: attachResumeConfirmed, engine: mode });
  };

  const recheckAndContinueAutofill = async () => {
    if (!pendingAutofill) return;
    const job = pendingAutofill.job;
    const jobId = getJobId(job);
    if (!jobId) return;
    setPostingRecheckLoading(true);
    setPendingAutofill((current) => current ? { ...current, error: '', blocked: false } : current);
    try {
      const payload = await runAction((status) => `Posting recheck failed (${status}).`, `/api/jobs/${encodeURIComponent(jobId)}/recheck?country=${encodeURIComponent(job?.country_code || 'UK')}`, { method: 'POST' }, { strictJson: true, rawDetail: true, throwOnError: true });
      if (payload.result === 'OPEN' && payload.posting_status === 'OPEN') {
        const refreshedJob = {
          ...job,
          last_checked_at: payload.last_checked_at,
          posting_status: payload.posting_status,
          application_eligible: payload.application_eligible,
          audit: { ...(job.audit || {}), checked_at: payload.checked_at, result: payload.result, detail: payload.detail },
        };
        patchJob(jobId, refreshedJob, { includeSelected: false });
        setPendingAutofill(null);
        await fetchActionQueue();
        void launchAutofillV2(refreshedJob, { attachResume: attachResumeConfirmed, engine: pendingAutofill.mode });
      } else if (payload.result === 'CHECK_FAILED') {
        setPendingAutofill((current) => current ? { ...current, error: payload.detail || 'The posting could not be verified. You can use the previous eligibility check if you still want to proceed.' } : current);
      } else {
        setPendingAutofill((current) => current ? {
          ...current,
          error: `The latest check reports ${payload.posting_status || payload.result}. You can still continue preparation from the exact requisition link.`,
          blocked: false,
        } : current);
        patchJob(jobId, { posting_status: payload.posting_status, application_eligible: false }, { includeSelected: false });
      }
    } catch (error) {
      setPendingAutofill((current) => current ? { ...current, error: `${error.message || 'The posting could not be rechecked.'} You can use the previous eligibility check if you still want to proceed.` } : current);
    } finally {
      setPostingRecheckLoading(false);
    }
  };

  const withJobDetails = async (jobId, action) => {
    try {
      const job = await runAction('Could not load role', `/api/jobs/${encodeURIComponent(jobId)}`, undefined, {
        strictJson: true, ignoreHttpError: true, throwOnError: true,
      });
      if (job) action(job);
    } catch (error) {
      setActionFeedback({ title: 'Role could not load', message: error.message || 'Retry opening this role.', color: 'red' });
    }
  };

  useEffect(() => {
    const jobId = selectedJob?._pendingUrlLoad ? getJobId(selectedJob) : null;
    if (!jobId || urlRoleRequestRef.current === jobId) return undefined;
    urlRoleRequestRef.current = jobId;
    let active = true;
    void runAction('Could not load role', `/api/jobs/${encodeURIComponent(jobId)}`, undefined, {
      strictJson: true, ignoreHttpError: true, throwOnError: true,
    }).then((job) => {
      if (active) setSelectedJob(job || null);
    }).catch((error) => {
      if (!active) return;
      urlRoleRequestRef.current = null;
      setSelectedJob(null);
      setActionFeedback({ title: 'Role could not load', message: error.message || 'The link may point to a role that no longer exists.', color: 'red' });
    });
    return () => {
      active = false;
      if (urlRoleRequestRef.current === jobId) urlRoleRequestRef.current = null;
    };
  }, [selectedJob, setSelectedJob, runAction]);

  const openTrackingJob = (jobOrId, returnFocusTarget = document.activeElement) => {
    trackingReturnFocusRef.current = {
      target: returnFocusTarget?.tagName !== 'BODY' ? returnFocusTarget : null,
      jobId: typeof jobOrId === 'string' ? jobOrId : getJobId(jobOrId),
    };
    if (typeof jobOrId === 'string') withJobDetails(jobOrId, setTrackingJob);
    else setTrackingJob(jobOrId);
  };

  const closeTrackingModal = () => {
    setTrackingJob(null);
  };

  const restoreTrackingFocus = () => {
    const returnFocus = trackingReturnFocusRef.current;
    trackingReturnFocusRef.current = null;
    window.requestAnimationFrame(() => {
      if (returnFocus?.target?.isConnected) returnFocus.target.focus();
      else if (returnFocus?.jobId) document.getElementById(`pipeline-role-title-${encodeURIComponent(returnFocus.jobId)}`)?.focus();
    });
  };

  const handleExportShortlist = () => {
    const params = buildShortlistQuery(shortlistQueryFilters, { limit: 5000 });
    window.open(`/api/jobs/export?${params}`, '_blank', 'noopener,noreferrer');
  };

  const handleExportDeduped = (format) => {
    const params = new URLSearchParams({ country: exploreCountry, fuzzy: String(dedupedMeta?.fuzzy === true && repostMatchingEngine !== 'off') });
    if (dedupedHireType !== 'ALL') params.set('hire_type', dedupedHireType);
    const endpoint = format === 'report' ? '/api/deduped/report' : '/api/deduped/export';
    window.open(`${endpoint}?${params}`, '_blank', 'noopener,noreferrer');
  };

  const appendTrace = (entry) => {
    if (!entry) return;
    setTraceEvents((previous) => {
      if (entry.dedupeKey && previous.some((item) => item.dedupeKey === entry.dedupeKey)) return previous;
      return [...previous, {
        ...entry,
        id: entry.id || `trace-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        time: entry.time || new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }),
      }].slice(-120);
    });
  };

  const handleLaunchDiscovery = async () => {
    if (searchIsRunning || demo) return;
    focusRunHeading.current = true;
    setRunCriteria({ country: searchOptions.country, dryRun: searchOptions.dryRun });
    setStreamReconnecting(false);
    setMyJobsTab('activity');
    setSearchIsRunning(true);
    setSearchRunStatus('RUNNING');
    setStopRequest(null);
    setSearchLogs([]);
    setTraceEvents([]);
    setAgentConfig(null);
    setSearchCompletedBatch(null);
    setSearchProgress(null);
    appendTrace({ source: 'Backend API', title: 'Starting discovery', detail: `${searchOptions.country} · no result-count cap`, state: 'ACTIVE' });

    try {
      const data = await runAction((status) => `Backend request failed (${status})`, '/api/skills/run', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          skill: browserDiscovery ? 'ai_discovery_agent' : 'discover_uk_jobs',
          ...(searchOptions.engineOverride && { engine: browserEngine, use_jev_browser: browserDiscovery }),
          ...(searchOptions.analysisOverride && { analysis_engine: analysisEngine }),
          country: searchOptions.country,
          max_per_source: appSettings?.max_per_source || 50,
          guidance_prompt: searchOptions.guidance,
          level: searchOptions.level,
          dry_run: searchOptions.dryRun,
          audit_rejections: searchOptions.auditDrops,
        }),
      }, { strictJson: true, rawDetail: true, throwOnError: true });
      if (!data.run_id) throw new Error(data.detail || 'Backend did not return a run ID.');

      setSearchOptions({ engineOverride: null, analysisOverride: null });
      setActiveRunId(data.run_id);
      setSearchRunStatus(data.status || 'RUNNING');
      const agent = runtimeAgent(data) || defaultTraceAgent;
      const { cli, model } = agent;
      setAgentConfig(agent);
      appendTrace({ source: 'Backend API', title: 'Run accepted', detail: `${data.run_id} · ${data.status || 'RUNNING'}`, state: 'DONE' });
      if (data.browser_cli) appendTrace({ source: data.browser_cli, title: 'Additional discovery', detail: data.browser_model || 'CLI default', state: 'QUEUED' });
      if (data.analysis_cli) appendTrace({ source: data.analysis_cli, title: 'Posting analysis', detail: data.analysis_model || 'CLI default', state: 'QUEUED' });
      if (!data.browser_cli && !data.analysis_cli) appendTrace({ source: cli, title: 'Runtime selected', detail: model, state: 'QUEUED' });

      const eventSource = new EventSource(`/api/skills/stream/${data.run_id}`);
      eventSourceRef.current = eventSource;
      let terminal = false;
      let streamDisconnected = false;
      const finish = () => {
        terminal = true;
        eventSource.close();
        if (eventSourceRef.current === eventSource) eventSourceRef.current = null;
        setSearchIsRunning(false);
        setStreamReconnecting(false);
        setActiveRunId(null);
        fetchCountries();
      };

      eventSource.onopen = () => {
        setStreamReconnecting(false);
        if (streamDisconnected) {
          setSearchLogs((previous) => [...previous, '[STREAM] Live updates reconnected; missed events were replayed.'].slice(-500));
          streamDisconnected = false;
        }
        appendTrace({ source: 'Backend SSE', title: 'Live event stream connected', detail: `/api/skills/stream/${data.run_id}`, state: 'ACTIVE' });
      };
      eventSource.onmessage = (event) => {
        try {
          const payload = JSON.parse(event.data);
          if (payload.type === 'progress' && payload.progress) {
            setSearchProgress(payload.progress);
            return;
          }
          if (payload.progress && payload.type === 'done') setSearchProgress(payload.progress);
          if (payload.type === 'analysis' && payload.analysis_warning) {
            setSearchCompletedBatch(discoveryBatch(payload, { country: searchOptions.country, status: 'RUNNING' }));
          }

          const text = String(payload.text || '').trim();
          const hasResultCounts = payload.saved_jobs !== undefined || payload.saved_jobs_count !== undefined || payload.batch_key || payload.summary;
          const terminalStatus = String(payload.status || '').toUpperCase();
          const stopped = terminalStatus === 'STOPPED' || terminalStatus === 'INTERRUPTED';
          const traceEvent = traceFromPayload(payload, cli, model);
          if (traceEvent && (payload.type !== 'done' || hasResultCounts || stopped)) appendTrace(traceEvent);
          if (text && !text.startsWith('{"type":')) {
            setSearchLogs((previous) => {
              if (previous.at(-1) === text && text.includes('[MISSION_CONTROL] Initializing')) return previous;
              return [...previous, text].slice(-500);
            });
          }

          if (payload.type === 'done') {
            if (!hasResultCounts && !stopped) return;
            finish();
            setSearchRunStatus(terminalStatus || (stopped ? 'STOPPED' : 'COMPLETED'));
            if (payload.role_audit_file) {
              const inputs = payload.role_audit_input_roles == null ? 'input roles' : `${payload.role_audit_input_roles} input roles`;
              const events = payload.role_audit_rows == null ? 'decision events' : `${payload.role_audit_rows} decision events for ${inputs}`;
              setSearchLogs((previous) => [...previous, `[ROLE_AUDIT] Saved ${events}: ${payload.role_audit_file}`].slice(-500));
            }
            const count = Number(payload.saved_jobs ?? payload.saved_jobs_count ?? 0);
            setSearchCompletedBatch(discoveryBatch({ ...payload, status: terminalStatus }, { country: searchOptions.country, started_at: new Date().toISOString() }));
            setSearchLogs((previous) => [...previous, stopped
              ? '[RESULT] Search stopped. Any already-saved roles remain available in Search history.'
              : payload.summary || (terminalStatus === 'PARTIAL'
                ? `[RESULT] Discovery partially completed. ${count} eligible roles were retained; review failed stages and source coverage.`
                : terminalStatus === 'FAILED'
                  ? '[RESULT] Discovery failed. Review the run log; any previously saved roles remain available in Pipeline.'
                  : count === 0
                    ? `[RESULT] Discovery completed with no qualifying roles for ${searchOptions.country}. Review the gates or broaden the brief.`
                    : `[RESULT] ${count} eligible roles were saved for ${searchOptions.country}.`)].slice(-500));
          }
        } catch (error) {
          console.error('Could not read scout event:', error);
        }
      };
      eventSource.onerror = () => {
        if (terminal) return;
        if (!streamDisconnected) {
          streamDisconnected = true;
          setStreamReconnecting(true);
          appendTrace({ source: 'Backend SSE', title: 'Reconnecting to live updates', detail: 'The run remains available and Stop stays enabled while the browser retries.', state: 'QUEUED' });
          setSearchLogs((previous) => [...previous, '[STREAM] Live updates disconnected. Reconnecting; the run and Stop control remain active.'].slice(-500));
        }
      };
    } catch (error) {
      setSearchIsRunning(false);
      setSearchRunStatus('FAILED');
      setActiveRunId(null);
      appendTrace({ source: 'Backend API', title: 'Could not start discovery', detail: error.message, state: 'ERROR' });
      setSearchLogs((previous) => [...previous, `[ERROR] ${error.message}`]);
    }
  };

  const handleStopDiscovery = async () => {
    if (!activeRunId || (stopRequest?.id === activeRunId && !stopRequest.error)) return;
    setStopRequest({ id: activeRunId });
    try {
      await runAction((status) => `Stop request failed (${status})`, `/api/skills/stop/${encodeURIComponent(activeRunId)}`, { method: 'POST' }, {
        statusOnly: true, skipSuccessBody: true, throwOnError: true,
      });
      setSearchLogs((previous) => [...previous, '[ACTION] Stop requested. Waiting for the run to close.'].slice(-500));
    } catch (error) {
      setStopRequest({ id: activeRunId, error: error.message });
      setSearchLogs((previous) => [...previous, `[ERROR] ${error.message}`].slice(-500));
    }
  };

  const reviewCompletedBatch = () => {
    if (!searchCompletedBatch) return;
    loadBatchJobs(searchCompletedBatch.country, searchCompletedBatch.date, `${searchCompletedBatch.country} · Latest scout`);
    setMyJobsTab('history');
    setCurrentView('find');
    setExploreStep('batch');
  };

  const switchView = (view) => {
    const targetView = ['explore', 'scout'].includes(view) ? 'find' : view === 'shortlist' ? 'jobs' : view;
    if (currentView === 'settings' && settingsDirty && targetView !== 'settings' && !window.confirm('You have unsaved settings. Leave without saving?')) return;
    startTransition(() => {
      if (view === 'settings' && currentView !== 'settings') setSettingsEntry('candidate');
      if (view === 'explore' || view === 'scout') {
        setMyJobsTab('history');
        setCurrentView('find');
      } else {
        setCurrentView(view === 'shortlist' ? 'jobs' : view);
        if (view === 'find') setMyJobsTab(searchIsRunning ? 'activity' : 'pipeline');
      }
    });
    mobileNav.close();
  };

  const refreshWorkspace = () => {
    setWorkspaceRefreshing({ countries: true, shortlist: true, queue: true });
    const done = (key) => setWorkspaceRefreshing((current) => ({ ...current, [key]: false }));
    void fetchCountries().finally(() => done('countries'));
    void fetchShortlistJobs().finally(() => done('shortlist'));
    void fetchActionQueue().finally(() => done('queue'));
    fetchPresets();
  };

  const navigation = (
    <Stack h="100%" gap={4} className="workspace-rail">
      <div className="workspace-identity">
        <img src="/favicon.svg" alt="" width="37" height="37" />
        <span>Job Search</span>
      </div>
      <Button className="workspace-new-job" variant="filled" justify="center" leftSection={<Plus size={18} />} onClick={() => {
        if (!handleCommandPaletteNavigate('jobs')) return;
        setManualLinkOpened(true);
        mobileNav.close();
      }} disabled={!workspaceInfo.data}>{addJobLabel}</Button>

      {NAV_ITEMS.filter(({ id }) => id !== 'settings').map(({ id, label, icon: Icon }) => (
        <NavLink
          key={id}
          className="app-nav-link"
          label={label}
          aria-label={id === 'find' && searchIsRunning ? 'Find jobs, search in progress' : label}
          leftSection={<Icon size={18} />}
          rightSection={id === 'find' && searchIsRunning ? <span className="rail-search-running" title="Search in progress" /> : undefined}
          active={currentView === id}
          aria-current={currentView === id ? 'page' : undefined}
          component="a"
          href={`?view=${id}`}
          onClick={(event) => { event.preventDefault(); switchView(id); }}
        />
      ))}
      {presets.length > 0 && <details className="workspace-bookmarks" open>
        <summary>Saved views<ChevronDown size={15} aria-hidden="true" /></summary>
        {presets.map((preset) => (
        <NavLink
          key={preset.id}
          className="app-saved-view"
          label={preset.label}
          leftSection={<Bookmark size={15} />}
          active={currentView === 'jobs' && activePreset === preset.id}
          component="button"
          type="button"
          onClick={() => { if (handleCommandPaletteNavigate('jobs', undefined, preset)) mobileNav.close(); }}
        />
      ))}
      </details>}
      <NavLink
        className="app-nav-link workspace-settings-link"
        label="Settings"
        aria-label="Settings"
        leftSection={<Settings2 size={18} />}
        active={currentView === 'settings'}
        aria-current={currentView === 'settings' ? 'page' : undefined}
        component="a"
        href="?view=settings"
        onClick={(event) => { event.preventDefault(); switchView('settings'); }}
      />
    </Stack>
  );

  return (
    <>
      <a className="skip-link" href="#workspace-main">Skip to content</a>
      <AppShell layout="alt"
        padding={0}
        className="workspace-shell"
        header={{ height: 64 }}
        navbar={{ width: { sm: 202, lg: 232 }, breakpoint: 'sm', collapsed: { mobile: true } }}
      >
        <AppShell.Header className="workspace-header">
          <div className="workspace-topbar">
            <Group gap="sm" wrap="nowrap">
              <Burger opened={mobileNavOpened} onClick={mobileNav.toggle} hiddenFrom="sm" size="sm" aria-label={mobileNavOpened ? 'Close navigation' : 'Open navigation'} aria-expanded={mobileNavOpened} aria-controls={mobileNavOpened ? 'mobile-navigation' : undefined} />
              <WorkspaceSetup workspace={workspaceInfo} markets={marketSelectOptions} settingsDirty={currentView === 'settings' && settingsDirty}
                onOpenAutofillSetup={currentView === 'settings' ? undefined : () => {
                  setSettingsEntry('autofill-setup');
                  setCurrentView('settings');
                }} />
            </Group>
            <div className="workspace-utilities">
              <Button
                variant="subtle"
                className="workspace-search"
                size="xs"
                leftSection={<Search size={14} />}
                rightSection={<Kbd size="xs" visibleFrom="md">Ctrl+K</Kbd>}
                onClick={() => setCommandPaletteOpen(true)}
                aria-keyshortcuts="Control+K Meta+K /"
              >
                <Text component="span" size="xs" className="workspace-search-label">Search your workspace</Text>
              </Button>
              <Tooltip label={isDarkMode ? 'Switch to light mode' : 'Switch to dark mode'}>
                <ActionIcon
                  variant="default"
                  size="lg"
                  onClick={toggleColorScheme}
                  aria-label={isDarkMode ? 'Switch to light mode' : 'Switch to dark mode'}
                >
                  {isDarkMode ? <Sun size={17} /> : <Moon size={17} />}
                </ActionIcon>
              </Tooltip>
              <Menu position="bottom-end" withinPortal>
                <Menu.Target>
                  <ActionIcon variant="default" size="lg" aria-label="Workspace tools"><MoreHorizontal size={17} /></ActionIcon>
                </Menu.Target>
                <Menu.Dropdown>
                  <Menu.Label>Color theme</Menu.Label>
                  <Menu.RadioGroup value={paletteId} onChange={changePalette}>
                    {Object.entries(WORKSPACE_PALETTES).map(([id, palette]) => (
                      <Menu.RadioItem key={id} value={id} closeMenuOnClick rightSection={
                        <span className="workspace-palette-swatch" aria-hidden="true"
                          style={{ backgroundColor: palette.accentRamp[palette.preferredMode === 'dark' ? 3 : 6] }} />
                      }>{palette.label}</Menu.RadioItem>
                    ))}
                  </Menu.RadioGroup>
                  <Menu.Divider />
                  <Menu.Item leftSection={<RefreshCw size={16} />} onClick={refreshWorkspace}>Refresh saved data</Menu.Item>
                  <Menu.Divider />
                  <Menu.Item leftSection={<Keyboard size={16} />} onClick={() => setShortcutsHelpOpen(true)}>Keyboard shortcuts</Menu.Item>
                </Menu.Dropdown>
              </Menu>
            </div>
          </div>
        </AppShell.Header>

        <AppShell.Navbar className="app-nav" p={0} visibleFrom="sm" aria-label="Workspace navigation">
          {navigation}
        </AppShell.Navbar>
        <Drawer opened={mobileNavOpened && !desktopNav} onClose={mobileNav.close} position="left" size="min(19rem, 90vw)" title="Workspace" classNames={{ content: 'navigation-drawer', body: 'navigation-drawer-body' }}>
          <nav id="mobile-navigation" aria-label="Workspace navigation">{navigation}</nav>
        </Drawer>

        <AppShell.Main className="app-main" id="workspace-main" tabIndex={-1}>
          <Container fluid className="workspace-view">
            <div className="workspace-content" ref={contentRef}>
            <Suspense fallback={<Alert role="status" aria-live="polite" color="gray">Loading this workspace view…</Alert>}>
            {actionFeedback && (
              <Alert
                mb="md"
                color={actionFeedback.color || 'blue'}
                title={actionFeedback.title}
                withCloseButton={!actionFeedback.persistent}
                onClose={() => setActionFeedback(null)}
                role="status"
                aria-live="polite"
              >
                <Group justify="space-between" align="center" wrap="wrap">
                  <Text size="sm" style={{ whiteSpace: 'pre-line' }}>{actionFeedback.message}</Text>
                  {actionFeedback.undo && (
                    <Button
                      size="xs"
                      variant="light"
                      color="blue"
                      onClick={async () => {
                        const undoFn = actionFeedback.undo;
                        setActionFeedback(null);
                        await undoFn();
                      }}
                    >
                      Undo
                    </Button>
                  )}
                </Group>
              </Alert>
            )}
            {currentView === 'today' && (
              <TodayView
                demo={demo}
                queueError={actionQueueQuery.error}
                onRetryQueue={fetchActionQueue}
                onNavigateView={switchView}
                onInspectJob={(jobId) => withJobDetails(jobId, setSelectedJob)}
                onTrackJob={(jobId, returnFocusTarget) => openTrackingJob(jobId, returnFocusTarget)}
                onStartAutofill={(jobId) => withJobDetails(jobId, handlePrepareDefault)}
                onSnoozeFollowUp={handleSnoozeAction}
                followUpQueue={actionQueue}
                followUpQueueLoading={actionQueueLoading}
                onEditFollowUp={(job, returnFocusTarget) => openTrackingJob(job, returnFocusTarget)}
                onCompleteFollowUp={handleCompleteAction}
                onSnoozeQueueItem={handleSnoozeAction}
                preparationSessions={preparationSessions}
                onClosePreparation={handleClosePreparation}
                onResolveLaunch={handleResolveLaunch}
                onApplyPreset={(presetKey) => {
                  const p = PRESETS.find((item) => item.id === presetKey);
                  if (p) handleApplyPreset(p);
                  switchView('jobs');
                }}
              />
            )}
            {currentView === 'find' && (
              <section className="find-workspace" aria-label="Find jobs">
                <Tabs value={myJobsTab} onChange={value => value && setMyJobsTab(value)} keepMounted={false}>
                  <FindJobsHeader isRunning={searchIsRunning} />
                  <Tabs.Panel value="pipeline" className="find-panel">
                    <Suspense fallback={<p className="find-loading" role="status">Loading search setup…</p>}>
                      <div className="find-setup-layout">
                        {compactSearch && workflowGuide}
                        <SearchSetup countries={marketOptions} options={{ ...searchOptions, savedBrowserEngine, savedAnalysisEngine }}
                          onChange={setSearchOptions} isRunning={searchIsRunning} demo={demo}
                          onLaunch={handleLaunchDiscovery} onBrowseHistory={() => setMyJobsTab('history')} />
                        {!compactSearch && workflowGuide}
                      </div>
                    </Suspense>
                  </Tabs.Panel>
                  <Tabs.Panel value="activity" className="find-panel">
                    <Suspense fallback={<p className="find-loading" role="status">Loading run status…</p>}>
                      <ScoutView
                        focusRunHeading={focusRunHeading}
                        countryName={marketOptions.find(item => item.code === runCriteria.country)?.name || runCriteria.country}
                        dryRun={runCriteria.dryRun} reconnecting={streamReconnecting}
                        onSetup={() => setMyJobsTab('pipeline')}
                        isRunning={searchIsRunning}
                        runStatus={searchRunStatus}
                        onStop={handleStopDiscovery}
                        canStop={Boolean(activeRunId)}
                        stopRequest={activeRunId && stopRequest?.id === activeRunId ? stopRequest : null}
                        logs={searchLogs}
                        progress={searchProgress}
                        completedBatch={searchCompletedBatch}
                        onReview={reviewCompletedBatch}
                        traceEvents={traceEvents}
                        traceAgent={traceAgent}
                      />
                    </Suspense>
                  </Tabs.Panel>
                  <Tabs.Panel value="history" className="find-panel">
                    <Suspense fallback={<p className="find-loading" role="status">Loading search history…</p>}>
                      <ExploreView
                        countries={countries.length ? countries : COUNTRY_FALLBACKS}
                        loadingCountries={countriesLoading}
                        step={exploreStep}
                        setStep={setExploreStep}
                        country={exploreCountry}
                        setCountry={setExploreCountry}
                        setCurrentView={switchView}
                        setSearchCountry={(country) => setSearchOptions({ country })}
                        batchTitle={batchTitle}
                        batchJobs={batchJobs}
                        batchLoading={batchLoading}
                        loadBatchJobs={loadBatchJobs}
                        dedupedJobs={dedupedJobs}
                        dedupedLoading={dedupedLoading}
                        dedupedMeta={dedupedMeta}
                        dedupedFuzzy={dedupedFuzzy}
                        repostMatchingEngine={repostMatchingEngine}
                        dedupedHireType={dedupedHireType}
                        setDedupedHireType={setDedupedHireType}
                        loadDedupedView={loadDedupedView}
                        onExportDeduped={handleExportDeduped}
                        onInspect={inspectJob}
                        onStatusChange={handleStatusChange}
                        onRoleDispositionChange={handleRoleDispositionChange}
                        onManualImport={handleManualImportComplete}
                      />
                    </Suspense>
                  </Tabs.Panel>
                </Tabs>
              </section>
            )}
            {currentView === 'jobs' && (
              <Stack gap="md">
                    <ShortlistView
                      addJobLabel={addJobLabel}
                      countries={countries.length ? countries : COUNTRY_FALLBACKS}
                      jobs={shortlistIsCurrent ? shortlistJobs : []}
                      total={shortlistIsCurrent ? shortlistTotal : 0}
                      stageCounts={shortlistQuery.isPlaceholderData ? null : shortlistQuery.data?.stage_counts}
                      jobsUpdatedAt={shortlistQuery.dataUpdatedAt}
                      loading={shortlistLoading || (!shortlistIsCurrent && !shortlistError)}
                      error={shortlistError}
                      onRetry={fetchShortlistJobs}
                      importFeedback={manualImportFeedback}
                      onRefreshImportedMetadata={handleRefreshImportedMetadata}
                      refreshingImportedMetadata={refreshingImportedMetadata}
                      onDismissImportFeedback={() => setManualImportFeedback(null)}
                      statusMutationError={statusMutationError}
                      clearStatusMutationError={() => setStatusMutationError('')}
                      page={shortlistPage}
                      setPage={setShortlistPage}
                      filters={shortlistFilters}
                      onFilterChange={updateShortlistFilters}
                      selectedJobIds={selectedJobIds}
                      setSelectedJobIds={setSelectedJobIds}
                      onBulkStatus={handleBulkStatus}
                      bulkUpdating={bulkUpdating}
                      onApplyPreset={handleApplyPreset}
                      activePreset={activePreset}
                      presets={presets}
                      onSavePreset={handleSavePreset}
                      onRefreshPresets={fetchPresets}
                      onExport={handleExportShortlist}
                      onInspect={inspectJob}
                      onStatusChange={handleStatusChange}
                      onRoleDispositionChange={handleRoleDispositionChange}
                      onOutreach={demo ? undefined : setOutreachJob}
                      onPrepareAlternate={demo ? undefined : openAutofill}
                      onPrepareDefault={demo ? undefined : handlePrepareDefault}
                      onPrepareApplication={demo ? undefined : handlePrepareDefault}
                      defaultAutofillLabel={defaultAutofillLabel}
                      alternateAutofillOptions={alternateAutofillOptions}
                      autofillLoadingJobIds={autofillLoadingJobIds}
                      onTrackApplication={openTrackingJob}
                      onMarkSubmitted={(job) => handleStatusChange(getJobId(job), 'applied', job, true)}
                      onAddByLink={workspaceInfo.data ? () => setManualLinkOpened(true) : undefined}
                      onOpenHelpSheet={() => setShortcutsHelpOpen(true)}
                      splitPane={isSplitActive}
                      isDesktop={isDesktop}
                      selectedJob={selectedJob}
                      onCloseInspector={closeRoleInspector}
                      onVerificationSaved={demo ? undefined : handleImportedRoleVerificationSaved}
                      preparationSessions={preparationSessions}
                      onClosePreparation={handleClosePreparation}
                      onResolveLaunch={handleResolveLaunch}
                      followUpSummary={{ overdue: actionQueue.overdue_count, dueToday: actionQueue.due_today_count, loading: actionQueueLoading }}
                      onGoToday={() => switchView('today')}
                    />
                    {demo ? manualLinkOpened && <ManualJobImportModal
                      opened={manualLinkOpened}
                      onClose={() => setManualLinkOpened(false)}
                      countries={marketOptions}
                      defaultCountry={shortlistFilters.country === 'ALL' ? searchOptions.country : shortlistFilters.country}
                      onImported={async (result) => {
                        await handleManualImportComplete(result);
                        setMyJobsTab('history');
                        setCurrentView('find');
                        fetchShortlistJobs();
                      }}
                    /> : <ManualJobLinkModal
                      opened={manualLinkOpened}
                      onClose={() => setManualLinkOpened(false)}
                      countries={countries.length ? countries : COUNTRY_FALLBACKS}
                      defaultCountry={shortlistFilters.country === 'ALL' ? searchOptions.country : shortlistFilters.country}
                      onImported={handleManualLinkImportComplete}
                    />}
              </Stack>
            )}
            {currentView === 'settings' && (
              <ConfigView
                demo={demo}
                initialSection={settingsEntry}
                markets={marketSelectOptions}
                onDirtyChange={setSettingsDirty}
                onSaved={(data) => {
                  setSearchOptions({ engineOverride: null, analysisOverride: null });
                  if (data.defaults?.settings?.repost_matching_engine !== appSettings?.repost_matching_engine) {
                    setDedupedFuzzy(false);
                    setDedupedMeta(null);
                    setExploreStep('country');
                  }
                  applyDiscoveryDefaults(data.defaults);
                }}
                onOpenSourceHealth={() => setSourceHealthOpened(true)}
                onOpenOutcomeFunnel={() => setOutcomeFunnelOpened(true)}
                onOpenPreferenceFeedback={() => setPreferenceFeedbackOpened(true)}
              />
            )}
            </Suspense>
            </div>
          </Container>
        </AppShell.Main>
      </AppShell>

      <CommandPaletteModal
        presets={presets}
        opened={commandPaletteOpen}
        onClose={() => setCommandPaletteOpen(false)}
        onSelectJob={inspectJob}
        onNavigate={handleCommandPaletteNavigate}
      />
      <KeyboardShortcutsModal
        opened={shortcutsHelpOpen}
        onClose={() => setShortcutsHelpOpen(false)}
      />
      <SourceHealthModal
        opened={sourceHealthOpened}
        onClose={() => setSourceHealthOpened(false)}
      />
      <OutcomeFunnelModal
        opened={outcomeFunnelOpened}
        markets={marketSelectOptions}
        onClose={() => setOutcomeFunnelOpened(false)}
      />
      <PreferenceFeedbackModal opened={preferenceFeedbackOpened} onClose={() => setPreferenceFeedbackOpened(false)} jobs={shortlistJobs} />
      {!isSplitActive && (
        <JobInspectorDrawer
          key={getJobId(selectedJob) || 'empty-role-file'}
          job={selectedJob}
          onClose={closeRoleInspector}
          onUpdateStatus={handleStatusChange}
          onPrepare={demo ? undefined : handlePrepareDefault}
          onRoleDispositionChange={handleRoleDispositionChange}
          onOutreach={demo ? undefined : setOutreachJob}
          onVerificationSaved={demo ? undefined : handleImportedRoleVerificationSaved}
          preparationSessions={preparationSessions}
          onClosePreparation={handleClosePreparation}
          onResolveLaunch={handleResolveLaunch}
          layoutMode="drawer"
          onPrevJob={handlePrevJob}
          onNextJob={handleNextJob}
          hasPrevJob={hasPrevJob}
          hasNextJob={hasNextJob}
          jobIndex={selectedIndex >= 0 ? selectedIndex : undefined}
          totalJobs={shortlistJobs.length}
        />
      )}
      <OutreachComposer job={outreachJob} onClose={() => setOutreachJob(null)} />
      <ApplicationTrackerModal opened={Boolean(trackingJob)} job={trackingJob} onClose={closeTrackingModal} onFocusReturn={restoreTrackingFocus} onSaved={handleTrackingSaved} />
      <Modal
        opened={Boolean(pendingAutofill)}
        onClose={() => !postingRecheckLoading && setPendingAutofill(null)}
        centered
        size="md"
        title={`Prepare application with ${AUTOFILL_CLI_NAMES[pendingAutofill?.mode] || 'AI'}`}
      >
        <Stack gap="md">
          <div>
            <Text fw={700}>{pendingAutofill?.job?.title || 'This role'}</Text>
            <Text size="sm" c="dimmed">
              {pendingAutofill?.job?.company || ''} &bull; {(() => {
                try {
                  return new URL(pendingAutofill?.job?.exact_apply_url || pendingAutofill?.job?.apply_url || '').hostname;
                } catch {
                  return 'Employer ATS';
                }
              })()}
            </Text>
          </div>
          <Text size="xs" c="dimmed">
            {AUTOFILL_CLI_NAMES[pendingAutofill?.mode]} opens an interactive terminal and fills the employer form in Chrome. Review the answers in Chrome before you submit.
          </Text>
          {pendingAutofill?.eligibilityWarning && (
            <Alert color="yellow" title="Suitability warning">
              <Text size="xs">{pendingAutofill.eligibilityWarning}</Text>
            </Alert>
          )}
          <Checkbox
            label="Use my configured resume and upload it when supported"
            description="Selected by default. Turn this off to skip resume upload for this role."
            checked={attachResumeConfirmed}
            onChange={(e) => setAttachResumeConfirmed(e.currentTarget.checked)}
          />
          {pendingAutofill?.job && !postingCheckIsFresh(pendingAutofill.job) && (
            <Alert color="yellow" title="Posting check is stale">
              <Text size="xs">
                {pendingAutofill.job.last_checked_at || pendingAutofill.job.audit?.checked_at
                  ? `Last verified ${new Date(pendingAutofill.job.last_checked_at || pendingAutofill.job.audit.checked_at).toLocaleDateString()}.`
                  : 'No recorded live check for this posting.'}
                {' '}You can recheck reachability first, or continue directly.
              </Text>
            </Alert>
          )}
          {pendingAutofill?.error && <Alert color={pendingAutofill.blocked ? 'red' : 'yellow'} title={pendingAutofill.blocked ? 'Preparation blocked' : 'Recheck notice'}>{pendingAutofill.error}</Alert>}
          <Group justify="flex-end" wrap="wrap">
            <Button variant="default" onClick={() => setPendingAutofill(null)} disabled={postingRecheckLoading}>Cancel</Button>
            {pendingAutofill?.job && !postingCheckIsFresh(pendingAutofill.job) && !pendingAutofill?.blocked && (
              <Button variant="subtle" onClick={recheckAndContinueAutofill} loading={postingRecheckLoading}>Recheck reachability</Button>
            )}
            <Button color="blue" onClick={continueWithPreviousPostingCheck} disabled={pendingAutofill?.blocked}>
              Launch {AUTOFILL_CLI_NAMES[pendingAutofill?.mode] || 'AI'}
            </Button>
          </Group>
        </Stack>
      </Modal>
    </>
  );
}

function runtimeAgent(run) {
  const cli = run.browser_cli || run.analysis_cli || run.agent_cli;
  if (!cli) return run.analysis_engine ? { cli: 'Direct ATS Engine', model: 'No CLI selected' } : null;
  const model = (run.browser_cli ? run.browser_model : run.analysis_model) || run.model || 'CLI default';
  const analysis = run.browser_cli && run.analysis_cli
    ? `Posting analysis · ${run.analysis_cli} · ${run.analysis_model || 'CLI default'}`
    : null;
  return { cli, model, analysis };
}

function traceFromPayload(payload, cli, model) {
  if (!payload || payload.type === 'progress' || payload.type === 'agent') return null;
  const text = String(payload.text || '').trim();
  const status = payload.error || payload.state === 'ERROR'
    ? 'ERROR'
    : ['ACTIVE', 'DONE'].includes(String(payload.state || '').toUpperCase())
      ? String(payload.state).toUpperCase()
      : 'INFO';
  const makeEvent = (source, title, detail = '', state = status) => ({ source, title, detail, state });

  if (payload.source === 'agent_runtime') return makeEvent(payload.agent_cli || cli, 'Agent process launched', payload.model || model, 'ACTIVE');
  if (payload.type === 'tool') {
    const action = String(payload.action || '').toLowerCase();
    const server = String(payload.server || '');
    const isBrowser = Boolean(server) || action === 'browser' || action === 'mcp';
    if (isBrowser) {
      const isJev = server.toLowerCase().includes('jev') || (!server && action === 'browser');
      const serverName = server === 'chrome_devtools' ? 'Chrome DevTools MCP' : server || 'MCP';
      let host = '';
      try { if (payload.url) host = new URL(payload.url).hostname; } catch { /* Ignore malformed tool URLs. */ }
      const detail = status === 'ERROR' ? 'Tool call failed' : host ? `Host: ${host}` : 'Tool call';
      return makeEvent(isJev ? 'JEV Browser MCP' : serverName, payload.sub_tool || payload.tool_name || 'Browser tool', detail);
    }
    return makeEvent(cli, payload.tool_name || (action ? `${action} tool` : 'Agent tool'), action ? `${action} operation` : 'Agent tool call');
  }
  if (payload.type === 'system') {
    if (text.includes('[AGENT_LAUNCH]')) return makeEvent(payload.agent_cli || cli, 'Agent process launched', payload.model || model, 'ACTIVE');
    if (text.includes('[AGY_SESSION]')) return makeEvent(cli, 'Gemini session ready', model, 'ACTIVE');
    if (text.includes('[CODEX_THREAD]')) return makeEvent(cli, 'Codex thread ready', model, 'ACTIVE');
    if (text.includes('[STAGE 1 COMPLETE]')) return makeEvent('Backend · Python', 'ATS discovery finished', 'Handing off to agent stage', 'DONE');
    if (text.includes('[STAGE 1]')) return makeEvent('Backend · Python', 'ATS discovery started', 'Deterministic source collection', 'ACTIVE');
    if (text.includes('[MISSION_CONTROL]')) return makeEvent('Backend', 'Discovery initialized', '', 'DONE');
    if (text.includes('[PERSISTENCE_VERIFIED]')) return makeEvent('Backend', 'Results saved', payload.saved_count == null ? '' : `${payload.saved_count} postings · ${payload.saved_jobs_count} eligible`, 'DONE');
    if (text.includes('[COMBINED_RERANK]')) return makeEvent('Backend', 'Roles merged and reranked', '', 'DONE');
    if (text.includes('Stage 2: Disabled')) return makeEvent('Backend', 'Additional discovery disabled', '', 'DONE');
    if (text.includes('Stage 2:')) return makeEvent('Backend', 'Additional discovery queued', `${cli} · ${model}`, 'QUEUED');
  }
  if (payload.type === 'result') return makeEvent(cli, 'Agent stage finished', payload.status || 'Completed', 'DONE');
  if (payload.type === 'error' || text.includes('[PROCESS_ERROR]')) return makeEvent('Backend', 'Run reported an error', 'See the execution stream for details', 'ERROR');
  if (payload.type === 'done') {
    const outcome = String(payload.status || '').toUpperCase();
    const titles = { COMPLETED: 'Discovery completed', PARTIAL: 'Discovery completed with gaps', FAILED: 'Discovery failed', STOPPED: 'Run stopped', INTERRUPTED: 'Run interrupted' };
    const state = outcome === 'FAILED' ? 'ERROR' : outcome === 'COMPLETED' ? 'DONE' : 'INFO';
    return makeEvent('Backend', titles[outcome] || 'Discovery finished', '', state);
  }
  return null;
}
