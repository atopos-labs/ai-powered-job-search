const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');

const workerSource = readFileSync(path.join(__dirname, '..', 'extension', 'service-worker.js'), 'utf8');
const popupSource = readFileSync(path.join(__dirname, '..', 'extension', 'popup.js'), 'utf8');
const extensionId = 'ckkbfnhlhiklpnepebgmgblcoeknkgnh';

function workerHarness(reply = () => new Response('{}'), initialStorage = {}) {
  const stored = { token: 'disposable-fixture-token', ...initialStorage };
  const requests = [];
  let listener;
  vm.runInNewContext(workerSource, {
    URL, AbortSignal,
    chrome: {
      runtime: { id: extensionId, onMessage: { addListener: (callback) => { listener = callback; } } },
      storage: { local: {
        get: async () => ({ ...stored }),
        set: async (value) => Object.assign(stored, value),
      } },
    },
    fetch: async (url, options) => {
      requests.push({ url, options });
      return reply(url, options);
    },
  });
  return {
    stored, requests,
    send: (message) => new Promise((resolve) => listener(message, { id: extensionId }, resolve)),
    foreign: (message) => listener(message, { id: 'other-extension' }, () => assert.fail('Foreign sender received a response')),
  };
}

test('pairing and subsequent GET both carry extension identity; GET retains bearer auth', async () => {
  const worker = workerHarness(() => new Response(JSON.stringify({ token: 'paired-fixture-token', pairing_id: 'fixture' })));
  assert.equal((await worker.send({ type: 'pair', code: ' 12345678 ' })).ok, true);
  assert.equal((await worker.send({ type: 'context' })).ok, true);
  assert.equal(worker.requests[0].options.headers['X-Mission-Control-Extension-Id'], extensionId);
  assert.equal(JSON.parse(worker.requests[0].options.body).code, '12345678');
  assert.equal(worker.requests[1].options.method, 'GET');
  assert.equal(worker.requests[1].options.headers['X-Mission-Control-Extension-Id'], extensionId);
  assert.equal(worker.requests[1].options.headers.Authorization, 'Bearer paired-fixture-token');
});

test('blank and malformed pairing codes are rejected before a network request', async () => {
  const worker = workerHarness();
  for (const code of ['', '1234', '1234567a']) {
    const result = await worker.send({ type: 'pair', code });
    assert.equal(result.ok, false);
    assert.match(result.error, /8-digit pairing code/);
  }
  assert.equal(worker.requests.length, 0);
});

test('status, preview, preparation and launch resolution retain identity and token', async () => {
  const worker = workerHarness();
  for (const message of [
    { type: 'preview', body: { url: 'https://employer.example/job' } },
    { type: 'start', body: { client_request_id: 'fixture-request' } },
    { type: 'status', operationId: 'fixture-operation' },
    { type: 'status', clientRequestId: 'fixture-request' },
    { type: 'resolveLaunch', operationId: 'fixture-operation', body: { confirm_no_running_process: true } },
    { type: 'appliedPreview', body: { url: 'https://employer.example/job/confirmation' } },
    { type: 'markApplied', body: { url: 'https://employer.example/job', confirmed_submission: true } },
  ]) {
    assert.equal((await worker.send(message)).ok, true);
    const request = worker.requests.at(-1);
    assert.equal(request.options.headers['X-Mission-Control-Extension-Id'], extensionId);
    assert.equal(request.options.headers.Authorization, 'Bearer disposable-fixture-token');
    if (['appliedPreview', 'markApplied'].includes(message.type)) {
      assert.equal(request.options.method, 'POST');
      assert.deepEqual(JSON.parse(request.options.body), message.body);
      assert.match(request.url, /\/api\/extension\/applied(?:-preview)?$/);
    }
  }
});

test('HTTP authentication errors retain status and code for the popup connection label', async () => {
  const worker = workerHarness(() => new Response(JSON.stringify({ detail: {
    code: 'extension_identity_rejected', message: 'Reload the extension.',
  } }), { status: 403 }));
  const result = await worker.send({ type: 'context' });
  assert.equal(result.ok, false);
  assert.equal(result.status, 403);
  assert.equal(result.code, 'extension_identity_rejected');
  assert.equal(result.error, 'Reload the extension.');
});

test('validation details are readable rather than a generic HTTP 422 message', async () => {
  const worker = workerHarness(() => new Response(JSON.stringify({ detail: [{
    loc: ['body', 'country_code'], msg: 'Field required',
  }] }), { status: 422 }));
  const result = await worker.send({ type: 'preview' });
  assert.equal(result.status, 422);
  assert.equal(result.error, 'country_code: Field required');
});

test('remote API addresses and foreign extension messages never reach fetch', async () => {
  const worker = workerHarness();
  assert.equal((await worker.send({ type: 'context', apiBase: 'https://remote.example' })).ok, false);
  assert.equal(worker.foreign({ type: 'context' }), false);
  assert.equal(worker.requests.length, 0);
});

test('popup restores its stable browser profile identity across openings', () => {
  assert.match(popupSource, /chrome\.storage\.local\.get\(\[[^\]]*'chromeProfileKey'/);
  assert.match(popupSource, /if \(!saved\.chromeProfileKey\) await chrome\.storage\.local\.set\(\{ chromeProfileKey \}\)/);
});
