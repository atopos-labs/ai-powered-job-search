import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { QueryClientProvider } from '@tanstack/react-query';
import { MantineProvider } from '@mantine/core';
import { createServer } from 'vite';
import { apiQueryKey, createQueryClient } from './queryClient.js';
import { requestJson } from '../utils/apiRequest.js';

test('isolated paging and preset CRUD', async (t) => {
  const process = spawn(globalThis.process.execPath, [fileURLToPath(new URL('../../scripts/smoke_server.mjs', import.meta.url))], {
    stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true,
  });
  t.after(() => process.kill());
  const base = await new Promise((resolve, reject) => {
    process.once('error', reject);
    process.stdout.once('data', (chunk) => resolve(chunk.toString().match(/http:\/\/127\.0\.0\.1:\d+/)[0]));
    process.stderr.once('data', (chunk) => reject(new Error(chunk.toString())));
  });
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (url, options) => originalFetch(String(url).startsWith('/') ? `${base}${url}` : url, options);
  t.after(() => { globalThis.fetch = originalFetch; });
  const vite = await createServer({ server: { middlewareMode: true, hmr: false }, appType: 'custom', logLevel: 'silent' });
  t.after(() => vite.close());
  const hooks = await vite.ssrLoadModule('/src/hooks/useRequests.js');
  const client = createQueryClient();
  t.after(() => client.clear());
  let mutation, presets;
  function Harness() {
    mutation = hooks.useRequestMutation();
    presets = hooks.useResourceQuery('Could not load presets', '/api/search/presets', { enabled: false });
    return null;
  }
  renderToStaticMarkup(React.createElement(QueryClientProvider, { client }, React.createElement(Harness)));
  const get = (url) => client.fetchQuery({ queryKey: apiQueryKey(url), queryFn: () => requestJson('Failed', { url }) });
  const options = (method, body) => ({ method, headers: { 'Content-Type': 'application/json' }, ...(body ? { body: JSON.stringify(body) } : {}) });

  const shell = await globalThis.fetch(`${base}/`);
  assert.equal(shell.status, 200);
  assert((await shell.text()).includes('<div id="root"></div>'));

  const first = await get('/api/jobs?country=ALL&is_shortlist_view=true&status=ALL&limit=20&offset=0');
  const second = await get('/api/jobs?country=ALL&is_shortlist_view=true&status=ALL&limit=20&offset=20');
  assert.equal(first.jobs.length, 20); assert.equal(first.total, 40);
  assert.equal(second.jobs[0].job_id, 'smoke-21');
  await presets.refresh();
  assert.deepEqual(client.getQueryData(apiQueryKey('/api/search/presets')), { presets: [] });
  const preset = await mutation.mutate('Could not save preset.', '/api/search/presets', options('POST', { label: 'Smoke preset', filters: { country: 'UK' } }), { onSuccess: () => presets.refresh() });
  await presets.refresh();
  assert.equal(client.getQueryData(apiQueryKey('/api/search/presets')).presets[0].label, 'Smoke preset');
  await mutation.mutate('Could not update preset.', `/api/search/presets/${preset.id}`, options('PATCH', { label: 'Edited smoke preset' }));
  await presets.refresh();
  assert.equal(client.getQueryData(apiQueryKey('/api/search/presets')).presets[0].label, 'Edited smoke preset');

  await mutation.mutate('Could not delete preset.', `/api/search/presets/${preset.id}`, { method: 'DELETE' });
  await presets.refresh();
  assert.deepEqual(client.getQueryData(apiQueryKey('/api/search/presets')).presets, []);
  await mutation.mutate('Status failed', '/api/jobs/smoke-1/status', options('PATCH', { application_status: 'drafted' }));
  assert.equal((await get('/api/jobs/smoke-1')).application_status, 'drafted');
  await mutation.mutate('Validity failed', '/api/jobs/smoke-1/disposition', options('PATCH', { role_disposition: 'EXPIRED' }));
  assert.equal((await get('/api/jobs?role_disposition=ACTIVE')).total, 39);
  await assert.rejects(mutation.mutate('Status failed', '/api/jobs/smoke-2/status', options('PATCH', { application_status: 'drafted' }),
    { rawDetail: true, throwOnError: true }), /Intentional fixture write failure/);
  assert.equal((await get('/api/jobs/smoke-2')).application_status, 'shortlisted');
  // Also render the real application tree to catch hook initialization errors.
  const storage = { getItem: () => null };
  const originalStorage = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
  const originalWindow = globalThis.window;
  globalThis.window = { location: { search: '', pathname: '/', hash: '' }, localStorage: storage, matchMedia: () => ({ matches: false }) };
  Object.defineProperty(globalThis, 'localStorage', { value: storage, configurable: true });
  try {
    const { default: App } = await vite.ssrLoadModule('/src/App.jsx');
    const html = renderToStaticMarkup(React.createElement(QueryClientProvider, { client }, React.createElement(App)));
    assert(html.includes('My jobs'));
    const { default: ExploreView } = await vite.ssrLoadModule('/src/views/ExploreView.jsx');
    const renderComparison = (props) => renderToStaticMarkup(React.createElement(MantineProvider, null,
      React.createElement(ExploreView, { step: 'deduped', countries: [], dedupedJobs: [], ...props })));
    assert.match(renderComparison({ repostMatchingEngine: 'off' }), /Exact comparison/);
    assert.match(renderComparison({
      repostMatchingEngine: 'codex',
      dedupedMeta: { fuzzy: true, repost_warning: 'Codex matching unavailable. Exact results shown.' },
    }), /Codex matching unavailable. Exact results shown./);
  } finally {
    if (originalWindow === undefined) delete globalThis.window; else globalThis.window = originalWindow;
    if (originalStorage) Object.defineProperty(globalThis, 'localStorage', originalStorage); else delete globalThis.localStorage;
  }
});
