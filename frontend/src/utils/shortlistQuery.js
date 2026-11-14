/** Build one consistent query contract for the pipeline and its export. */
export function buildShortlistQuery(filters = {}, { limit } = {}) {
  const params = new URLSearchParams({
    country: filters.country || 'ALL',
    is_shortlist_view: 'true',
    status: 'ALL',
    application_status: filters.applicationStatus || filters.status || 'ALL',
  });
  if (filters.roleDisposition) params.set('role_disposition', filters.roleDisposition);
  if (filters.level && filters.level !== 'ALL') params.set('level', filters.level);
  if (Number(filters.minimumScore) > 0) params.set('min_score', String(filters.minimumScore));
  if (filters.search?.trim()) params.set('search', filters.search.trim());
  if (filters.company?.trim()) params.set('company', filters.company.trim());
  if (filters.hireType && filters.hireType !== 'ALL') params.set('hire_type', filters.hireType);
  if (filters.signal && filters.signal !== 'ALL') params.set('signal', filters.signal);
  if (filters.sortBy) params.set('sort_by', filters.sortBy);
  if (filters.dateType && (filters.dateFrom || filters.dateTo)) params.set('date_type', filters.dateType);
  if (filters.dateFrom) params.set('date_from', filters.dateFrom);
  if (filters.dateTo) params.set('date_to', filters.dateTo);
  if (Number.isFinite(Number(limit)) && Number.isInteger(Number(limit)) && Number(limit) > 0) {
    params.set('limit', String(limit));
  }
  if (Number.isFinite(Number(filters.offset)) && Number.isInteger(Number(filters.offset)) && Number(filters.offset) >= 0) {
    params.set('offset', String(filters.offset));
  }
  return params;
}

/** Query contract for GET /api/jobs/companies: same filters, no pagination/sort. */
export function buildCompaniesQuery(filters = {}) {
  const params = buildShortlistQuery(filters);
  params.delete('limit');
  params.delete('offset');
  params.delete('sort_by');
  params.delete('company');
  return params;
}

/** Client-side company grouping key: trimmed, single-spaced, casefolded. */
export function normalizeCompanyKey(name) {
  const text = String(name || '').trim().replace(/\s+/g, ' ');
  if (!text) return 'unknown';
  return text.toLocaleLowerCase();
}
