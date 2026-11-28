import { IMPLICIT_SPONSORSHIP_LABELS, sponsorshipEvidenceConflicts } from './jobPresentation.js';

export const SIGNAL_OPTIONS = [
  { value: 'ALL', label: 'All signals' },
  { value: 'ROLE_CONFIRMED', label: 'Role visa confirmed' },
  { value: 'VISA_CONFLICT', label: 'Visa evidence conflicts' },
  { value: 'EMPLOYER_CAPABLE', label: IMPLICIT_SPONSORSHIP_LABELS.EMPLOYER_CAPABLE },
  { value: 'SPONSOR_AFFILIATE', label: IMPLICIT_SPONSORSHIP_LABELS.SPONSOR_AFFILIATE },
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
  if (sponsorshipEvidenceConflicts(job)) return 'VISA_CONFLICT';
  const status = job?.sponsorship?.status || job?.sponsorship_status || 'UNKNOWN';
  return status === 'UNKNOWN' && job?.sponsorship?.sponsor_affiliate ? 'SPONSOR_AFFILIATE' : status;
}

export function jobSignalLabel(job) {
  const signal = getJobSignal(job);
  return SIGNAL_OPTIONS.find((option) => option.value === signal)?.label || signal.replaceAll('_', ' ').toLowerCase();
}
