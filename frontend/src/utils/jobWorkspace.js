import { getJobId } from './jobPresentation.js';

/** Update every loaded copy of a role; validity changes also update list membership. */
export function patchLoadedJobs(state, jobId, change, { shortlistDisposition, includeSelected = true } = {}) {
  if (!jobId) return state;
  const update = (job) => getJobId(job) !== jobId ? job
    : typeof change === 'function' ? change(job) : { ...job, ...change };
  const active = (job) => (job.role_disposition || 'ACTIVE') === 'ACTIVE';
  const inPipeline = (job) => shortlistDisposition === 'ALL'
    || (job.role_disposition || 'ACTIVE') === shortlistDisposition;
  const filterValidity = shortlistDisposition !== undefined;
  const updateList = (jobs, keep) => filterValidity ? jobs.map(update).filter(keep) : jobs.map(update);
  const shortlist = updateList(state.shortlist, inPipeline);
  const removed = filterValidity && state.shortlist.some((job) => getJobId(job) === jobId)
    && !shortlist.some((job) => getJobId(job) === jobId);
  return {
    batch: updateList(state.batch, active), deduped: updateList(state.deduped, active), shortlist,
    total: Math.max(0, state.total - Number(removed)),
    selected: includeSelected && state.selected ? update(state.selected) : state.selected,
  };
}
