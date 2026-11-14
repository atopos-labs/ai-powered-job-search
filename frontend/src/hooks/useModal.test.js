import assert from 'node:assert/strict';
import { test } from 'node:test';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';
import { QueryClientProvider } from '@tanstack/react-query';
import { createQueryClient } from '../api/queryClient.js';

// Vite loads the actual JSX hook module; React initializes its refs/callbacks.
// State setters are injected so request lifetimes can be checked without a DOM.
const server = await createServer({ server: { middlewareMode: true, hmr: false }, appType: 'custom', logLevel: 'silent' });
let hooks;
try {
  hooks = await server.ssrLoadModule('/src/hooks/useRequests.js');
} finally {
  await server.close();
}

const clients = [];
function initialize(useHook) {
  let result;
  function Harness() { result = useHook(); return null; }
  const client = createQueryClient();
  clients.push(client);
  renderToStaticMarkup(React.createElement(QueryClientProvider, { client }, React.createElement(Harness)));
  return result;
}

test('shared request lifetimes and mutation contracts', async (t) => {
  const originalFetch = globalThis.fetch;
  t.after(() => { globalThis.fetch = originalFetch; clients.forEach((client) => client.clear()); });

  await t.test('superseded requests cannot publish stale data or clear the latest loading state', async () => {
    const pending = [];
    globalThis.fetch = (url, { signal }) => new Promise((resolve) => pending.push({ url, signal, resolve }));
    const { run } = initialize(hooks.useQueryRequest);
    const loading = [], results = [], errors = [];
    const options = { setLoading: (value) => loading.push(value), setError: (value) => errors.push(value), onSuccess: (data) => results.push(data) };
    const first = run('Failed', { url: '/api/jobs?offset=0' }, options);
    const second = run('Failed', { url: '/api/jobs?offset=20' }, options);
    assert.equal(pending[0].signal.aborted, true);
    assert.equal(pending[1].signal.aborted, false);
    pending[0].resolve(new Response('{"page":1}'));
    assert.equal(await first, null);
    assert.deepEqual(loading, [true, true]);
    assert.deepEqual(results, []);
    pending[1].resolve(new Response('{"page":2}'));
    assert.deepEqual(await second, { page: 2 });
    assert.deepEqual(results, [{ page: 2 }]);
    assert.deepEqual(loading, [true, true, false]);
    assert.deepEqual(errors, ['', '']);
  });

  await t.test('cancel suppresses late success and late failure even if fetch ignores its signal', async () => {
    for (const fail of [false, true]) {
      let finish, signal;
      globalThis.fetch = (_url, options) => {
        signal = options.signal;
        return new Promise((resolve, reject) => { finish = fail ? () => reject(new Error('Late failure')) : () => resolve(new Response('{}')); });
      };
      const { run, cancel } = initialize(hooks.useQueryRequest);
      const calls = [];
      const request = run('Failed', { url: '/api/jobs' }, { onSuccess: () => calls.push('success'), onError: () => calls.push('error') });
      cancel(); finish();
      assert.equal(signal.aborted, true);
      assert.equal(await request, null);
      assert.deepEqual(calls, []);
    }
  });

  await t.test('independent request hooks do not cancel other resources', async () => {
    const signals = [];
    globalThis.fetch = async (_url, { signal }) => { signals.push(signal); return new Response('{}'); };
    const countries = initialize(hooks.useQueryRequest);
    const queue = initialize(hooks.useQueryRequest);
    await Promise.all([countries.run('Failed', { url: '/api/countries' }), queue.run('Failed', { url: '/api/applications/action-queue' })]);
    assert.deepEqual(signals.map((signal) => signal.aborted), [false, false]);
  });

  await t.test('initial-only loading does not re-enable the spinner on refresh', async () => {
    globalThis.fetch = async () => new Response('{}');
    const { run } = initialize(hooks.useQueryRequest);
    const loading = [];
    await run('Failed', { url: '/api/countries' }, { startLoading: false, setLoading: (value) => loading.push(value) });
    assert.deepEqual(loading, [false]);
  });

  await t.test('multi-page requests use one cancellation signal and publish only their aggregate', async () => {
    const { run, cancel } = initialize(hooks.useQueryRequest);
    let finish, signal;
    const published = [];
    const request = run('Failed', null, {
      request: (requestSignal) => { signal = requestSignal; return new Promise((resolve) => { finish = resolve; }); },
      onSuccess: (data) => published.push(data),
    });
    cancel(); finish([{ job_id: 'one' }, { job_id: 'two' }]);
    assert.equal(signal.aborted, true);
    assert.equal(await request, null);
    assert.deepEqual(published, []);
  });

  await t.test('mutations retain returned null/error state or propagate the original error for rollback', async () => {
    const failure = new Error('Disk full');
    globalThis.fetch = async () => { throw failure; };
    const { mutate } = initialize(hooks.useRequestMutation);
    const busy = [], errors = [];
    const options = { setBusy: (value) => busy.push(value), setError: (value) => errors.push(value) };
    assert.equal(await mutate('Failed', '/api/configuration', { method: 'PUT' }, options), null);
    assert.deepEqual(busy, [true, false]);
    assert.deepEqual(errors, ['', 'Disk full']);
    busy.length = 0; errors.length = 0;
    await assert.rejects(mutate('Failed', '/api/jobs/1/status', { method: 'PATCH' }, { ...options, throwOnError: true }), (error) => error === failure);
    assert.deepEqual(busy, [true, false]);
    assert.deepEqual(errors, ['']);
  });
});
