import assert from 'node:assert/strict';
import { test } from 'node:test';
import { requestJson } from './apiRequest.js';

test('request contracts preserve payloads, errors, parsing, and cancellation', async (t) => {
  const originalFetch = globalThis.fetch;
  t.after(() => { globalThis.fetch = originalFetch; });
  const respond = (body, status = 200) => {
    globalThis.fetch = async () => new Response(body, { status });
  };

  await t.test('passes URL, JSON payload, headers and abort signal through', async () => {
    const controller = new AbortController();
    const options = { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: '{"x":1}', signal: controller.signal };
    globalThis.fetch = async (url, actualOptions) => {
      assert.equal(url, '/api/configuration');
      assert.equal(actualOptions, options);
      return new Response('{"configuration":{"x":1}}');
    };
    assert.deepEqual(await requestJson('Save failed', { url: '/api/configuration', options }), { configuration: { x: 1 } });
  });

  await t.test('keeps structured detail messages and raw detail contracts distinct', async () => {
    respond('{"detail":{"message":"Role is closed"}}', 409);
    await assert.rejects(requestJson('Failed', { url: '/api/jobs/1' }), { message: 'Role is closed', status: 409 });
    await assert.rejects(requestJson('Failed', { url: '/api/jobs/1' }, { rawDetail: true }), { message: '[object Object]' });
    respond('{"detail":{"code":"conflict"}}', 409);
    await assert.rejects(requestJson('Failed', { url: '/api/jobs/1' }), { message: 'Failed' });
    await assert.rejects(requestJson('Failed', { url: '/api/jobs/1' }, { detailFallback: true }), { message: '[object Object]' });
    respond('{"detail":"Invalid profile"}', 400);
    await assert.rejects(requestJson('Save failed', { url: '/api/configuration' }), { message: 'Invalid profile' });
  });

  await t.test('uses each caller\'s exact status fallback', async () => {
    respond('{}', 503);
    await assert.rejects(requestJson((status) => `Posting recheck failed (${status}).`, { url: '/api/jobs/1/recheck' }), { message: 'Posting recheck failed (503).' });
  });

  await t.test('status-only failures ignore API details and malformed error JSON', async () => {
    for (const body of ['{"detail":"different copy"}', 'not JSON']) {
      respond(body, 500);
      await assert.rejects(requestJson((status) => `Countries request failed (${status})`, { url: '/api/countries' }, { statusOnly: true, strictJson: true }), { message: 'Countries request failed (500)' });
    }
  });

  await t.test('silent HTTP failures do not read the body', async () => {
    globalThis.fetch = async () => ({ ok: false, status: 500, json: () => { throw new Error('Body must not be read'); } });
    assert.equal(await requestJson('Failed', { url: '/api/search/presets' }, { ignoreHttpError: true }), null);
  });

  await t.test('strict and tolerant JSON parsing remain separate', async () => {
    respond('not JSON');
    assert.deepEqual(await requestJson('Failed', { url: '/api/jobs' }), {});
    await assert.rejects(requestJson('Failed', { url: '/api/jobs' }, { strictJson: true }), SyntaxError);
    respond('not JSON', 500);
    await assert.rejects(requestJson('Could not save preset.', { url: '/api/search/presets' }), { message: 'Could not save preset.' });
  });

  await t.test('fixed errors parse JSON before checking HTTP status', async () => {
    respond('not JSON', 500);
    await assert.rejects(requestJson('Could not load pipeline roles.', { url: '/api/jobs' }, { strictJson: true, useDetail: false }), SyntaxError);
    respond('{"detail":"ignored"}', 500);
    await assert.rejects(requestJson('Could not load pipeline roles.', { url: '/api/jobs' }, { strictJson: true, useDetail: false }), { message: 'Could not load pipeline roles.' });
  });

  await t.test('successful DELETE and POST bodies can remain unread', async () => {
    globalThis.fetch = async () => ({ ok: true, status: 204, json: () => { throw new Error('Body must not be read'); } });
    assert.equal(await requestJson('Failed', { url: '/api/search/presets/1' }, { skipSuccessBody: true }), undefined);
  });

  await t.test('abort errors propagate to the request hook without being rewritten', async () => {
    const aborted = new DOMException('Cancelled', 'AbortError');
    globalThis.fetch = async () => { throw aborted; };
    await assert.rejects(requestJson('Failed', { url: '/api/jobs' }), (error) => error === aborted);
  });
});
