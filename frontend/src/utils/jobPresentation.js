export const JOB_ACTION_COLORS = {
  prepare: 'blue',
  track: '#744da9',
  review: '#9c5700',
  verify: '#a62b75',
};

export const APPLICATION_STATUS_META = {
  not_applied: { value: 'not_applied', label: 'New', color: 'gray' },
  shortlisted: { value: 'shortlisted', label: 'Saved', color: 'yellow' },
  drafted: { value: 'drafted', label: 'Drafting', color: 'cyan' },
  applied: { value: 'applied', label: 'Applied', color: 'blue' },
  submitted: { value: 'submitted', label: 'Applied', color: 'blue' },
  interviewing: { value: 'interviewing', label: 'Interviewing', color: 'cyan' },
  offer: { value: 'offer', label: 'Offer', color: 'blue' },
  rejected: { value: 'rejected', label: 'Rejected', color: 'orange' },
  withdrawn: { value: 'withdrawn', label: 'Withdrawn', color: 'gray' },
  archived: { value: 'archived', label: 'Archived', color: 'gray' },
};

export function getApplicationStatusMeta(status) {
  const normalized = String(status || 'not_applied').toLowerCase();
  return APPLICATION_STATUS_META[normalized === 'not_interested' ? 'archived' : normalized]
    || { value: normalized, label: normalized.replaceAll('_', ' '), color: 'gray' };
}

export function formatJobPay(job) {
  const amount = job?.salary || job?.expected_tc;
  if (!amount || /^not posted\b/i.test(amount)) return '';
  if (job.is_salary_posted === true) return amount;
  if (job.is_salary_posted === false || !job.salary) return `Estimated pay · ${amount}`;
  return `Unverified pay · ${amount}`;
}

export function getJobDisplayDate(job) {
  const candidates = [
    [job?.pipeline_date, job?.pipeline_date_label || 'Recorded'],
    [job?.first_seen_at, 'Discovered'],
    [job?.last_checked_at, 'Checked'],
    [job?.audit?.checked_at, 'Checked'],
  ];
  const candidate = candidates.find(([value]) => typeof value === 'string' && value.trim() && !Number.isNaN(Date.parse(value)));
  return candidate ? { value: candidate[0], label: candidate[1] } : null;
}

export const APPLICATION_STATUSES = Object.values(APPLICATION_STATUS_META)
  .filter(({ value }) => value !== 'submitted')
  .map(({ value, label }) => ({ value, label }));

export const APPLICATION_EVENT_STATUSES = APPLICATION_STATUSES.map(({ value, label }) => ({
  value: value === 'applied' ? 'SUBMITTED' : value.toUpperCase(),
  label,
}));

export const ARCHIVE_SORT_OPTIONS = [
  { value: 'fit', label: 'Best fit' },
  { value: 'salary_high', label: 'Salary · high to low' },
  { value: 'salary_low', label: 'Salary · low to high' },
  { value: 'seniority_high', label: 'Seniority / experience · highest first' },
  { value: 'seniority_low', label: 'Seniority / experience · lowest first' },
  { value: 'visa_strong', label: 'Visa / remote eligibility · strongest first' },
  { value: 'visa_weak', label: 'Visa / remote eligibility · weakest first' },
  { value: 'newest', label: 'Newest posting first' },
  { value: 'company', label: 'Company · A to Z' },
];

const SENIORITY_RANK = {
  SDE_I: 1,
  MID_OR_JUNIOR: 1,
  SDE_II: 2,
  MID: 2,
  SENIOR: 3,
  STAFF: 4,
  LEAD: 4,
  PRINCIPAL: 5,
};

const SENIORITY_LABELS = {
  SDE_I: 'SDE 1',
  SDE1: 'SDE 1',
  MID_OR_JUNIOR: 'SDE 1',
  SDE_II: 'SDE 2',
  SDE2: 'SDE 2',
  MID: 'SDE 2',
  SENIOR: 'Senior Engineer',
  STAFF: 'Lead / Staff',
  LEAD: 'Lead / Staff',
  PRINCIPAL: 'Principal',
};

export function getSeniorityLabel(level) {
  const normalized = String(level || '').toUpperCase();
  if (!normalized || normalized === 'UNKNOWN') return 'Unknown';
  return SENIORITY_LABELS[normalized] || normalized.replaceAll('_', ' ');
}

const SPONSORSHIP_RANK = {
  ROLE_CONFIRMED: 0,
  EMPLOYER_CAPABLE: 1,
  HISTORICAL_PRECEDENT: 2,
  UNKNOWN: 3,
  NO_SPONSORSHIP: 4,
};

const REMOTE_ELIGIBILITY_RANK = {
  RESIDENCE_CONFIRMED: 0,
  INDIA_CONFIRMED: 0,
  GLOBAL_CONFIRMED: 0,
  GLOBAL_POLICY_CONFIRMED: 1,
  APAC_ELIGIBLE: 2,
  UNKNOWN: 3,
  REGION_RESTRICTED: 4,
};

function numeric(value) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return null;
  return value;
}

function fitSortValue(job) {
  return numeric(job?.fit_score) ?? numeric(job?.fit?.score);
}

function senioritySortValue(job) {
  return SENIORITY_RANK[String(job?.level || '').toUpperCase()] ?? null;
}

function eligibilitySortValue(job) {
  const isRemote = job?.track === 'GLOBAL_REMOTE' || String(job?.country_code || '').toUpperCase() === 'REMOTE';
  if (isRemote) {
    const geoStatus = String(job?.geo_eligibility?.status || '').toUpperCase();
    if (REMOTE_ELIGIBILITY_RANK[geoStatus] !== undefined) return REMOTE_ELIGIBILITY_RANK[geoStatus];
    return (job?.remote_details?.residence_eligible ?? job?.remote_details?.india_eligible) === true ? 0 : null;
  }

  const status = String(job?.sponsorship?.status || job?.sponsorship_status || '').toUpperCase();
  return SPONSORSHIP_RANK[status] ?? null;
}

function postingTimestamp(job) {
  const value = job?.posted_at || job?.last_checked_at || job?.audit?.checked_at;
  if (!value) return null;
  const timestamp = Date.parse(value);
  return Number.isFinite(timestamp) ? timestamp : null;
}

function compareValues(a, b, direction = 1) {
  if (a == null && b == null) return 0;
  if (a == null) return 1;
  if (b == null) return -1;
  if (typeof a === 'string' || typeof b === 'string') {
    return String(a).localeCompare(String(b), undefined, { sensitivity: 'base' }) * direction;
  }
  return (a - b) * direction;
}

export function sortArchiveJobs(jobs, sortBy = 'fit') {
  const specs = {
    fit: { value: fitSortValue, direction: -1 },
    salary_high: { value: (job) => numeric(job?.salary_sort_value), direction: -1 },
    salary_low: { value: (job) => numeric(job?.salary_sort_value), direction: 1 },
    seniority_high: { value: senioritySortValue, direction: -1 },
    seniority_low: { value: senioritySortValue, direction: 1 },
    visa_strong: { value: eligibilitySortValue, direction: 1 },
    visa_weak: { value: eligibilitySortValue, direction: -1 },
    newest: { value: postingTimestamp, direction: -1 },
    company: { value: (job) => job?.company || '', direction: 1 },
  };
  const spec = specs[sortBy] || specs.fit;
  return (Array.isArray(jobs) ? jobs : [])
    .map((job, index) => ({ job, index, value: spec.value(job) }))
    .sort((a, b) => compareValues(a.value, b.value, spec.direction) || a.index - b.index)
    .map(({ job }) => job);
}

export function getJobId(job) {
  return job?.id || job?.job_id || job?.canonical_key || job?.exact_apply_url;
}

export function getJobUrl(job) {
  return job?.url || job?.exact_apply_url || job?.apply_url || '';
}

export function hasUsableApplicationUrl(job) {
  try {
    const parsed = new URL(String(job?.exact_apply_url || ''));
    return parsed.protocol === 'https:' && Boolean(parsed.hostname);
  } catch {
    return false;
  }
}

export const POSTING_FRESHNESS_DAYS = 7;

export function postingCheckIsFresh(job) {
  if (job?.audit?.result === 'CHECK_FAILED' && !job?.last_checked_at) return false;
  const checkedAt = job?.last_checked_at || job?.audit?.checked_at;
  if (!checkedAt) return false;
  const checkedDate = new Date(`${String(checkedAt).slice(0, 10)}T00:00:00`);
  if (Number.isNaN(checkedDate.getTime())) return false;
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const ageDays = Math.floor((today.getTime() - checkedDate.getTime()) / 86400000);
  return ageDays >= 0 && ageDays <= POSTING_FRESHNESS_DAYS;
}

export function formatJobLocation(job, fallback = 'Location unverified') {
  const location = job?.location;
  if (typeof location === 'string' && location.trim()) {
    const value = location.trim();
    if (!value.startsWith('{')) return value;
    try {
      const parsed = JSON.parse(value.replaceAll("'", '"'));
      return formatJobLocation({ location: parsed }, fallback);
    } catch {
      const fields = ['addressLocality', 'addressRegion', 'addressCountry'];
      const parts = fields
        .map((field) => value.match(new RegExp(`["']${field}["']\\s*:\\s*["']([^"']+)`))?.[1])
        .filter(Boolean);
      return [...new Map(parts.map((part) => [part.toLowerCase(), part])).values()].join(', ') || fallback;
    }
  }

  if (Array.isArray(location)) {
    return location.map((part) => String(part).trim()).filter(Boolean).join(' · ') || fallback;
  }
  if (!location || typeof location !== 'object') return fallback;

  const address = location.postalAddress || location;
  const parts = [
    address.addressLocality || address.city || address.name,
    address.addressRegion || address.state || address.region,
    address.addressCountry || address.countryName || address.country,
  ].filter((part) => typeof part === 'string' && part.trim());
  return [...new Map(parts.map((part) => [part.trim().toLowerCase(), part.trim()])).values()].join(', ') || fallback;
}

export function sponsorshipEvidenceConflicts(job) {
  return (job?.sponsorship?.status || job?.sponsorship_status) === 'ROLE_CONFIRMED'
    && (job?.hard_disqualifiers || job?.eligibility?.hard_disqualifiers || []).includes('EXPLICIT_NO_SPONSORSHIP');
}

export const IMPLICIT_SPONSORSHIP_LABELS = {
  EMPLOYER_CAPABLE: 'Implicit visa sponsor · employer',
  SPONSOR_AFFILIATE: 'Implicit visa sponsor · group company',
};

export function sponsorshipSignal(job) {
  const status = job?.sponsorship?.status || job?.sponsorship_status || 'UNKNOWN';
  if (status !== 'UNKNOWN') return status;
  if (job?.sponsorship?.sponsor_affiliate) return 'SPONSOR_AFFILIATE';
  const marker = job?.sponsorship?.implicit_sponsor;
  if (marker?.kind === 'historical') return 'HISTORICAL_PRECEDENT';
  if (marker?.scope === 'employer') return 'EMPLOYER_CAPABLE';
  if (marker?.scope === 'group') return 'SPONSOR_AFFILIATE';
  return status;
}

export function sponsorshipLabel(job) {
  if (sponsorshipEvidenceConflicts(job)) return 'Sponsorship evidence conflicts';
  const remote = job?.track === 'GLOBAL_REMOTE' || job?.country_code === 'REMOTE';
  if (remote) {
    const engagement = (job?.engagement?.status || 'UNKNOWN').replaceAll('_', ' ').toLowerCase();
    return engagement === 'unknown' ? 'Engagement unverified' : engagement;
  }

  const status = sponsorshipSignal(job);
  if (status === 'EMPLOYER_CAPABLE' && job?.sponsorship?.implicit_sponsor?.kind === 'research_host') {
    return 'Recognised research host · Germany';
  }
  return {
    ROLE_CONFIRMED: 'Role sponsorship confirmed',
    SPONSOR_AFFILIATE: job?.sponsorship?.implicit_sponsor ? 'Implicit visa sponsor · brand or group' : IMPLICIT_SPONSORSHIP_LABELS.SPONSOR_AFFILIATE,
    EMPLOYER_CAPABLE: IMPLICIT_SPONSORSHIP_LABELS.EMPLOYER_CAPABLE,
    HISTORICAL_PRECEDENT: 'Historical sponsor precedent',
    NO_SPONSORSHIP: 'No sponsorship indicated',
    UNKNOWN: 'Sponsorship unverified',
  }[status] || status.replaceAll('_', ' ').toLowerCase();
}

export function sponsorshipColor(job) {
  if (sponsorshipEvidenceConflicts(job)) return 'yellow';
  if (job?.track === 'GLOBAL_REMOTE' || job?.country_code === 'REMOTE') return 'gray';
  const status = sponsorshipSignal(job);
  return {
    SPONSOR_AFFILIATE: 'yellow',
    ROLE_CONFIRMED: 'gray',
    EMPLOYER_CAPABLE: 'cyan',
    HISTORICAL_PRECEDENT: 'yellow',
    NO_SPONSORSHIP: 'orange',
  }[status] || 'gray';
}
