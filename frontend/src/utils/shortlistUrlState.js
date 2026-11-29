import { SIGNAL_OPTIONS } from './jobSignals.js';

export const ALLOWED_VIEWS = ['jobs', 'today', 'find', 'settings', 'explore', 'scout'];
export const ALLOWED_TABS = ['pipeline', 'activity', 'history'];
export const ALLOWED_STATUSES = [
  'ALL',
  'not_applied',
  'shortlisted',
  'drafted',
  'applied',
  'interviewing',
  'offer',
  'CLOSED',
  'rejected',
  'withdrawn',
  'archived',
  'needs_verification',
];
export const ALLOWED_LEVELS = ['ALL', 'SDE_I', 'SDE_II', 'SENIOR', 'STAFF', 'PRINCIPAL'];
export const ALLOWED_HIRE_TYPES = ['ALL', 'B2B_CONTRACT', 'EOR', 'DIRECT_EMPLOYMENT', 'AI_EVAL_CONTRACT', 'UNKNOWN'];
export const ALLOWED_SORTS = ['best_fit', 'recently_added', 'recently_applied', 'next_action', 'company', 'signal_strength', 'signal_review'];
export const ALLOWED_DATE_TYPES = ['added', 'applied'];
export const ALLOWED_ROLE_DISPOSITIONS = ['ACTIVE', 'EXPIRED', 'INVALID', 'ALL'];

export const DEFAULT_FILTERS = {
  country: 'ALL', status: 'ALL', roleDisposition: 'ACTIVE', level: 'ALL',
  minimumScore: 0, search: '', hireType: 'ALL', signal: 'ALL', sortBy: 'best_fit',
  dateType: 'added', dateFrom: '', dateTo: '',
};

const snakeCase = (key) => key.replace(/[A-Z]/g, (letter) => `_${letter.toLowerCase()}`);

export function presetFilters(filters = {}) {
  return Object.fromEntries(Object.entries(DEFAULT_FILTERS).map(([key, fallback]) =>
    [key, filters?.[snakeCase(key)] ?? filters?.[key] ?? fallback]));
}

export function savePresetFilters(filters) {
  // Role validity is a workspace filter; the preset API does not store it.
  return Object.fromEntries(Object.entries(filters).filter(([key]) => key !== 'roleDisposition')
    .map(([key, value]) => [snakeCase(key), value]));
}

export function getFirstDayOfMonth() {
  const d = new Date();
  const year = d.getFullYear();
  const month = String(d.getMonth() + 1).padStart(2, '0');
  return `${year}-${month}-01`;
}

export const PRESETS = [
  { id: 'uk_saved', label: 'UK Saved', filters: presetFilters({ country: 'UK', status: 'shortlisted' }) },
  { id: 'needs_verification', label: 'Needs verification', filters: presetFilters({ status: 'needs_verification' }) },
  {
    id: 'applied_this_month', label: 'Applied this month',
    filters: presetFilters({ status: 'applied', sortBy: 'recently_applied', dateType: 'applied', dateFrom: getFirstDayOfMonth() }),
  },
];

const dateValue = (value) => /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : undefined;
const URL_FIELDS = {
  view: ['view', ALLOWED_VIEWS],
  tab: ['tab', ALLOWED_TABS],
  country: ['country', (value) => /^[A-Za-z_-]{2,10}$/.test(value) ? value.toUpperCase() : undefined],
  status: ['status', ALLOWED_STATUSES],
  roleDisposition: ['role_disposition', ALLOWED_ROLE_DISPOSITIONS],
  level: ['level', ALLOWED_LEVELS],
  minimumScore: ['min_score', (value) => Number(value) >= 0 && Number(value) <= 100 ? Number(value) : undefined],
  search: ['q', (value) => value],
  hireType: ['hire', ALLOWED_HIRE_TYPES],
  sortBy: ['sort', ALLOWED_SORTS],
  signal: ['signal', SIGNAL_OPTIONS.map((option) => option.value)],
  page: ['page', (value) => Number.isFinite(Number(value)) && Math.floor(Number(value)) > 0 ? Math.floor(Number(value)) : undefined],
  dateType: ['date_type', ALLOWED_DATE_TYPES],
  dateFrom: ['date_from', dateValue],
  dateTo: ['date_to', dateValue],
  jobId: ['job_id', (value) => value.length <= 200 && !/[\s/?#]/.test(value) ? value : undefined],
};

export function parseUrlState(searchString) {
  const params = new URLSearchParams(searchString || '');
  const state = {};
  for (const [key, [param, rule]] of Object.entries(URL_FIELDS)) {
    const raw = params.get(param);
    if (!raw) continue;
    const value = Array.isArray(rule) ? (rule.includes(raw) ? raw : undefined) : rule(raw);
    if (value !== undefined) state[key] = value;
  }
  if (['explore', 'scout'].includes(state.view) || (state.view === 'jobs' && state.tab === 'history')) {
    state.view = 'find';
    state.tab = 'history';
  }
  return state;
}

export function serializeUrlState(state) {
  const params = new URLSearchParams();
  const legacyHistory = ['explore', 'scout'].includes(state.view) || (state.view === 'jobs' && state.tab === 'history');
  const view = legacyHistory ? 'find' : state.view;
  const tab = legacyHistory ? 'history' : state.tab;

  if (view && view !== 'jobs') params.set('view', view);
  if (tab && tab !== 'pipeline') params.set('tab', tab);
  if (state.country && state.country !== 'ALL') params.set('country', state.country);
  if (state.status && state.status !== 'ALL') params.set('status', state.status);
  if (state.roleDisposition && state.roleDisposition !== 'ACTIVE') params.set('role_disposition', state.roleDisposition);
  if (state.level && state.level !== 'ALL') params.set('level', state.level);
  if (state.minimumScore && Number(state.minimumScore) > 0) params.set('min_score', String(state.minimumScore));
  if (state.search && state.search.trim()) params.set('q', state.search.trim());
  if (state.hireType && state.hireType !== 'ALL') params.set('hire', state.hireType);
  if (state.sortBy && state.sortBy !== 'best_fit') params.set('sort', state.sortBy);
  if (state.signal && state.signal !== 'ALL') params.set('signal', state.signal);
  if (state.page && Number(state.page) > 1) params.set('page', String(state.page));
  if (state.dateFrom || state.dateTo) {
    if (state.dateType && state.dateType !== 'added') params.set('date_type', state.dateType);
    if (state.dateFrom) params.set('date_from', state.dateFrom);
    if (state.dateTo) params.set('date_to', state.dateTo);
  }
  if (state.jobId) params.set('job_id', state.jobId);

  return params.toString();
}
