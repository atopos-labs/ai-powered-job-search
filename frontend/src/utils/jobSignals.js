import { sponsorshipEvidenceConflicts } from './jobPresentation.js';

export const SIGNAL_OPTIONS = [
  { value: 'ALL', label: 'All signals' },
  { value: 'ROLE_CONFIRMED', label: 'Role visa confirmed' },
  { value: 'VISA_CONFLICT', label: 'Visa evidence conflicts' },
  { value: 'EMPLOYER_CAPABLE', label: 'Sponsor-capable only' },
  { value: 'HISTORICAL_PRECEDENT', label: 'Past sponsor history' },
  { value: 'NO_SPONSORSHIP', label: 'No sponsorship' },
  { value: 'UNKNOWN', label: 'Visa unverified' },
  { value: 'B2B_CONFIRMED', label: 'B2B confirmed' },
  { value: 'EOR_CONFIRMED', label: 'EOR confirmed' },
  { value: 'DIRECT_EMPLOYMENT_CONFIRMED', label: 'Direct employment confirmed' },
  { value: 'PLATFORM_CONTRACT_CONFIRMED', label: 'Platform contract confirmed' },
  { value: 'ENGAGEMENT_UNKNOWN', label: 'Engagement unverified' },
];

export function getJobSignal(job) {
  if (job?.signal) return job.signal;
  if (job?.track === 'GLOBAL_REMOTE' || job?.country_code === 'REMOTE') {
    const status = job?.engagement?.status;
    return status && SIGNAL_OPTIONS.some((option) => option.value === status) ? status : 'ENGAGEMENT_UNKNOWN';
  }
  return sponsorshipEvidenceConflicts(job) ? 'VISA_CONFLICT' : job?.sponsorship?.status || job?.sponsorship_status || 'UNKNOWN';
}

export function jobSignalLabel(job) {
  const signal = getJobSignal(job);
  return SIGNAL_OPTIONS.find((option) => option.value === signal)?.label || signal.replaceAll('_', ' ').toLowerCase();
}
