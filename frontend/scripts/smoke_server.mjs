// Isolated UI smoke server: every mutation stays in memory, never in pipeline data.
import http from 'node:http';
import { readFile } from 'node:fs/promises';
import { dirname, extname, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

const dist = resolve(dirname(fileURLToPath(import.meta.url)), '../dist');
const jobs = Array.from({ length: 40 }, (_, i) => ({ job_id: `smoke-${i + 1}`, country_code: 'UK',
  company: 'Smoke Employer', title: `Backend Engineer ${i + 1}`, application_status: 'shortlisted',
  role_disposition: 'ACTIVE', level: 'SENIOR', fit: { score: 80 }, fit_score: 80, application_eligible: true,
  posting_status: 'OPEN', exact_apply_url: `https://example.test/jobs/${i + 1}`, source: {},
  sponsorship: { status: 'ROLE_CONFIRMED' }, eligibility: { overall: 'PASS' },
  description_text: 'Isolated UI fixture. No candidate or application data is stored.' }));
const localDate = (offset = 0) => {
  const date = new Date();
  date.setDate(date.getDate() + offset);
  date.setHours(12, 0, 0, 0);
  return date.toISOString().slice(0, 10);
};
const state = {
  presets: [], requests: [], runMode: 'complete', stopRequested: false,
  followups: [{ job_id: 'smoke-1', title: 'Backend Engineer 1', company: 'Smoke Employer', country_code: 'UK',
    next_action: 'Review the application and prepare a follow-up.', next_action_due_at: localDate(-1), apply_url: jobs[0].exact_apply_url }],
  sessions: [{ session_id: 'session-smoke-1', job_id: 'smoke-1', title: 'Backend Engineer 1', company: 'Smoke Employer',
    state: 'READY_FOR_REVIEW', engine: 'gemini', updated_at: new Date().toISOString() }],
};
const json = (res, data, status = 200) => { res.writeHead(status, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(data)); };
const progress = { overall: { pct: 62, eta_seconds: 5 }, stages: [
  { key: 'collect', label: 'Collect roles', status: 'complete', done: 20, total: 20 },
  { key: 'gate', label: 'Eligibility gates', status: 'complete', done: 16, total: 16 },
  { key: 'audit', label: 'Exact-link checks', status: 'running', done: 8, total: 16 },
  { key: 'agent', label: 'AI discovery', status: 'queued', done: 0, total: 10 },
  { key: 'finalize', label: 'Save eligible roles', status: 'queued', done: 0, total: 1 },
] };
const wait = (ms) => new Promise((resolveWait) => setTimeout(resolveWait, ms));
async function streamDiscovery(req, res) {
  res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache', Connection: 'keep-alive' });
  const send = (id, payload) => res.write(`id: ${id}\ndata: ${JSON.stringify(payload)}\n\n`);
  send(1, { type: 'progress', progress });
  if (['stop', 'recovery'].includes(state.runMode)) {
    const deadline = Date.now() + 10000;
    while (!state.stopRequested && !res.destroyed && Date.now() < deadline) await wait(50);
  } else {
    await wait(700);
  }
  if (res.destroyed) return;
  const stopped = state.stopRequested || state.runMode === 'interrupt';
  const partial = state.runMode === 'partial';
  const status = stopped ? (state.stopRequested ? 'STOPPED' : 'INTERRUPTED') : partial ? 'PARTIAL' : 'COMPLETED';
  send(2, {
    type: 'done', status, country: 'UK', saved_jobs_count: partial ? 1 : stopped ? 2 : 3,
    batch_key: '2026-10-16', progress,
    summary: partial ? 'One source failed; eligible roles from completed sources were retained.' : undefined,
    source_coverage: partial ? '12 of 15 sources checked' : undefined,
    failed_stages: partial ? ['AI browser discovery'] : [],
  });
  res.end();
}
const server = http.createServer(async (req, res) => {
  try {
    const url = new URL(req.url, 'http://localhost');
    const path = url.pathname;
    if (path === '/smoke/state') return json(res, state);
    if (path === '/smoke/shutdown') { state.stopRequested = true; json(res, { stopped: true }); server.close(); return; }
    if (path === '/' && url.searchParams.has('smokeMode')) {
      state.runMode = url.searchParams.get('smokeMode');
      state.stopRequested = false;
    }
    if (path.startsWith('/api/')) {
      const chunks = [];
      for await (const chunk of req) chunks.push(chunk);
      const raw = Buffer.concat(chunks).toString();
      const body = raw ? JSON.parse(raw) : {};
      state.requests.push({ method: req.method, path: req.url, body });
      if (path === '/api/countries') return json(res, { countries: [{ code: 'UK', name: 'United Kingdom', total_jobs: 40, dates: [] }] });
      if (path === '/api/configuration/defaults') return json(res, { settings: {}, candidate_summary: '' });
      if (path === '/api/skills/runs/latest') return json(res, { run: state.runMode === 'recovery'
        ? { run_id: 'fixture-recovery', status: 'RUNNING', country: 'UK', progress, events: [] }
        : null });
      if (path === '/api/skills/run' && req.method === 'POST') {
        state.stopRequested = false;
        return json(res, { run_id: 'fixture-run', status: 'RUNNING', agent_cli: 'Fixture runner', model: 'No LLM' });
      }
      if (path.startsWith('/api/skills/stream/')) return streamDiscovery(req, res);
      if (path.startsWith('/api/skills/stop/')) { state.stopRequested = true; return json(res, { ok: true }); }
      if (path === '/api/applications/action-queue') {
        const today = localDate();
        return json(res, { items: state.followups,
          overdue_count: state.followups.filter((item) => item.next_action_due_at < today).length,
          due_today_count: state.followups.filter((item) => item.next_action_due_at === today).length,
          upcoming_count: state.followups.filter((item) => item.next_action_due_at > today).length });
      }
      if (path === '/api/applications/preparation-sessions') return json(res, state.sessions);
      const sessionClose = path.match(/^\/api\/applications\/preparation-sessions\/([^/]+)\/close$/);
      if (sessionClose && req.method === 'POST') {
        state.sessions = state.sessions.filter((session) => session.session_id !== decodeURIComponent(sessionClose[1]));
        return json(res, { ok: true });
      }
      const trackingRoute = path.match(/^\/api\/applications\/([^/]+)\/tracking$/);
      if (trackingRoute && req.method === 'PATCH') {
        const item = state.followups.find((followup) => followup.job_id === decodeURIComponent(trackingRoute[1]));
        if (item) {
          if (body.snooze_days) item.next_action_due_at = localDate(Number(body.snooze_days));
          if (Object.hasOwn(body, 'next_action')) item.next_action = body.next_action;
          if (Object.hasOwn(body, 'next_action_due_at')) item.next_action_due_at = body.next_action_due_at;
          if (!item.next_action) state.followups = state.followups.filter((followup) => followup !== item);
        }
        return json(res, { ok: true });
      }
      if (path === '/api/workspace/today') {
        const today = localDate();
        return json(res, { summary: { overdue_count: state.followups.filter((item) => item.next_action_due_at < today).length,
          due_today_count: state.followups.filter((item) => item.next_action_due_at === today).length,
          needs_verification_count: 0, ready_to_prepare_count: 0 }, needs_verification: { items: [] }, ready_to_prepare: { items: [] } });
      }
      if (path === '/api/jobs' || path === '/api/jobs/companies') {
        const offset = Number(url.searchParams.get('offset') || 0), limit = Number(url.searchParams.get('limit') || 20);
        const disposition = url.searchParams.get('role_disposition') || 'ALL';
        const status = url.searchParams.get('application_status') || 'ALL';
        const population = jobs.filter((job) => (disposition === 'ALL' || job.role_disposition === disposition)
          && (!url.searchParams.get('company') || job.company.toLowerCase() === url.searchParams.get('company').toLowerCase()));
        const stageCounts = Object.fromEntries(['not_applied', 'shortlisted', 'drafted', 'applied', 'interviewing', 'offer', 'rejected', 'withdrawn', 'archived'].map((stage) =>
          [stage, population.filter((job) => job.application_status === stage).length]));
        const filtered = population.filter((job) => status === 'ALL' || (status === 'CLOSED'
          ? ['rejected', 'withdrawn', 'archived'].includes(job.application_status) : job.application_status === status));
        if (path === '/api/jobs/companies') {
          const companies = [...new Set(filtered.map((job) => job.company))].map((company) => {
            const roles = filtered.filter((job) => job.company === company);
            return { company, normalized: company.toLowerCase(), count: roles.length, top_fit: 80, countries: ['UK'] };
          });
          return json(res, { companies, total_companies: companies.length, total_roles: filtered.length });
        }
        return json(res, { jobs: filtered.slice(offset, offset + limit), total: filtered.length,
          stage_counts: { ALL: population.length, ...stageCounts } });
      }
      const jobRoute = path.match(/^\/api\/jobs\/([^/]+)(?:\/(status|disposition))?$/);
      if (jobRoute) {
        const job = jobs.find((item) => item.job_id === decodeURIComponent(jobRoute[1]));
        if (!job) return json(res, { detail: 'Fixture role not found' }, 404);
        if (req.method === 'PATCH') {
          if (job.job_id === 'smoke-2') return json(res, { detail: 'Intentional fixture write failure' }, 503);
          Object.assign(job, body);
        }
        return json(res, job);
      }
      if (path === '/api/stats') return json(res, { country: url.searchParams.get('country'),
        active_pipeline_count: jobs.filter((job) => job.role_disposition === 'ACTIVE').length,
        status_counts: Object.fromEntries(['shortlisted', 'drafted', 'applied'].map((status) =>
          [status, jobs.filter((job) => job.application_status === status).length])) });
      if (path === '/api/search/presets') {
        if (req.method === 'POST') { const preset = { ...body, id: `preset-${state.presets.length + 1}` }; state.presets.push(preset); return json(res, preset); }
        return json(res, { presets: state.presets });
      }
      if (path.startsWith('/api/search/presets/')) {
        const id = decodeURIComponent(path.split('/').at(-1));
        if (req.method === 'DELETE') state.presets = state.presets.filter((preset) => preset.id !== id);
        if (req.method === 'PATCH') Object.assign(state.presets.find((preset) => preset.id === id), body);
        return json(res, { ok: true });
      }
      return json(res, {});
    }
    const candidate = resolve(dist, '.' + path);
    if (candidate !== dist && !candidate.startsWith(dist + sep)) return json(res, {}, 404);
    let file = candidate === dist ? resolve(dist, 'index.html') : candidate;
    try { await readFile(file); } catch { file = resolve(dist, 'index.html'); }
    const body = await readFile(file);
    const contentType = { '.js': 'text/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml' }[extname(file)] || 'application/octet-stream';
    res.writeHead(200, { 'Content-Type': contentType }); res.end(body);
  } catch (error) { json(res, { detail: error.message }, 500); }
});
server.listen(0, '127.0.0.1', () => console.log(`Smoke URL: http://127.0.0.1:${server.address().port}`));
