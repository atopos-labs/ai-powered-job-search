const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');

const workerSource = readFileSync(path.join(__dirname, '..', 'extension', 'service-worker.js'), 'utf8');
const popupSource = readFileSync(path.join(__dirname, '..', 'extension', 'popup.js'), 'utf8');
const extensionId = 'ckkbfnhlhiklpnepebgmgblcoeknkgnh';
const connectionId = 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa';
const connectionToken = 'A'.repeat(43);

function workerHarness(reply = () => new Response('{}'), initialStorage = {}) {
  const stored = { token: 'disposable-fixture-token', privacyDisclosureVersion: 2, ...initialStorage };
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

test('an existing pairing cannot send requests before the current disclosure is accepted', async () => {
  const worker = workerHarness(undefined, { privacyDisclosureVersion: undefined });
  for (const message of [{ type: 'context' }, { type: 'beginConnection' }, { type: 'preview' }]) {
    const result = await worker.send(message);
    assert.equal(result.code, 'privacy_consent_required');
  }
  assert.equal(worker.requests.length, 0);
  worker.stored.privacyDisclosureVersion = 2;
  assert.equal((await worker.send({ type: 'context' })).ok, true);
});

test('disconnect revokes the authenticated pairing before clearing browser state', async () => {
  const worker = workerHarness(() => new Response('{"revoked":true}'), { workspaceAppearance: { scheme: 'dark' } });
  assert.equal((await worker.send({ type: 'disconnect' })).ok, true);
  assert.equal(worker.requests[0].url, 'http://127.0.0.1:8050/api/extension/connection');
  assert.equal(worker.requests[0].options.method, 'DELETE');
  assert.equal(worker.requests[0].options.headers.Authorization, 'Bearer disposable-fixture-token');
  assert.equal(worker.stored.token, null);
  assert.equal(worker.stored.workspaceAppearance, null);
});

test('disconnect keeps the credential on a transport failure and clears an already-revoked one', async () => {
  let offline = true;
  const worker = workerHarness(() => {
    if (offline) throw new Error('offline');
    return new Response('{"detail":{"code":"pairing_required"}}', { status: 401 });
  });
  assert.equal((await worker.send({ type: 'disconnect' })).ok, false);
  assert.equal(worker.stored.token, 'disposable-fixture-token');
  offline = false;
  assert.equal((await worker.send({ type: 'disconnect' })).ok, true);
  assert.equal(worker.stored.token, null);
});

test('connection stays pending until approved and subsequent GET carries the approved token', async () => {
  let status = 'pending';
  const worker = workerHarness((url) => new Response(JSON.stringify(url.endsWith('/status')
    ? { status, app_origin: 'http://localhost:5173' }
    : { request_id: connectionId, token: connectionToken, approval_origin: 'http://localhost:5173' })),
  { token: null });
  const begun = await worker.send({ type: 'beginConnection' });
  assert.equal(begun.result.approvalUrl, 'http://localhost:5173/extension/connect#' + connectionId);
  assert.equal(Object.hasOwn(begun.result, 'token'), false);
  assert.equal(worker.stored.token, null);
  assert.equal((await worker.send({ type: 'finishConnection' })).result.status, 'pending');
  assert.equal(worker.stored.token, null);
  status = 'approved';
  assert.equal((await worker.send({ type: 'finishConnection' })).result.status, 'approved');
  assert.equal((await worker.send({ type: 'context' })).ok, true);
  assert.equal(worker.stored.pipelineOrigin, 'http://localhost:5173');
  assert.equal(worker.stored.pendingConnection, null);
  assert.equal(worker.requests[0].options.headers['X-Mission-Control-Extension-Id'], extensionId);
  assert.equal(worker.requests[0].options.headers.Authorization, undefined);
  assert.equal(worker.requests[1].options.method, 'POST');
  assert.equal(worker.requests[1].options.headers['X-Mission-Control-Extension-Id'], extensionId);
  assert.equal(worker.requests[1].options.headers.Authorization, 'Bearer ' + connectionToken);
  assert.equal(worker.requests[3].options.method, 'GET');
  assert.equal(worker.requests[3].options.headers.Authorization, 'Bearer ' + connectionToken);
});

test('connecting on an unsaved backend and finishing without a request stay offline', async () => {
  const worker = workerHarness();
  const result = await worker.send({ type: 'beginConnection', apiBase: 'http://127.0.0.1:8051' });
  assert.equal(result.ok, false);
  assert.match(result.error, /Save the local app address/);
  assert.equal((await worker.send({ type: 'finishConnection' })).result.status, 'ended');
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
    { type: 'cancel', operationId: 'fixture-operation' },
    { type: 'appliedPreview', body: { url: 'https://employer.example/job/confirmation' } },
    { type: 'markApplied', body: { url: 'https://employer.example/job', confirmed_submission: true } },
  ]) {
    assert.equal((await worker.send(message)).ok, true);
    const request = worker.requests.at(-1);
    assert.equal(request.options.headers['X-Mission-Control-Extension-Id'], extensionId);
    assert.equal(request.options.headers.Authorization, 'Bearer disposable-fixture-token');
    if (message.type === 'cancel') {
      assert.equal(request.options.method, 'POST');
      assert.match(request.url, /\/api\/extension\/operations\/fixture-operation\/cancel$/);
    }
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

test('an unsaved local origin cannot receive a token and saving it clears pairing and recovery data', async () => {
  const worker = workerHarness(() => assert.fail('No network request should be made'), {
    apiBase: 'http://localhost:8050', pairingId: 'fixture', pipelineOrigin: 'http://localhost:5173',
    lastOperationId: 'operation', lastClientRequestId: 'request', lastSourceUrl: 'https://example.com/job',
  });
  const alternateBase = 'http://127.0.0.1:8051';
  const mismatch = await worker.send({ type: 'context', apiBase: alternateBase });
  assert.equal(mismatch.status, 401);
  assert.equal(mismatch.code, 'pairing_required');
  assert.equal(worker.stored.token, 'disposable-fixture-token');
  assert.equal((await worker.send({ type: 'saveApiBase', apiBase: 'http://localhost:8050/' })).result.pairingCleared, false);
  assert.equal(worker.stored.lastOperationId, 'operation');
  assert.equal((await worker.send({ type: 'saveApiBase', apiBase: alternateBase })).result.pairingCleared, true);
  assert.equal(worker.stored.apiBase, alternateBase);
  for (const key of ['token', 'pairingId', 'pipelineOrigin', 'lastOperationId', 'lastClientRequestId', 'lastSourceUrl']) {
    assert.equal(worker.stored[key], null);
  }
  assert.equal((await worker.send({ type: 'context' })).status, 401);
  assert.equal(worker.requests.length, 0);
});

test('failed or declined requests preserve the existing connection', async () => {
  let reply = new Response('<html>Wrong local server</html>');
  const worker = workerHarness(() => {
    return reply;
  }, { apiBase: 'http://localhost:8050', lastOperationId: 'old-operation' });
  assert.equal((await worker.send({ type: 'beginConnection' })).ok, false);
  reply = new Response(JSON.stringify({ request_id: connectionId, token: connectionToken, approval_origin: 'http://localhost:8050' }));
  assert.equal((await worker.send({ type: 'beginConnection' })).ok, true);
  reply = new Response(JSON.stringify({ status: 'ended' }));
  assert.equal((await worker.send({ type: 'finishConnection' })).result.status, 'ended');
  assert.equal(worker.stored.pendingConnection, null);
  assert.equal(worker.stored.apiBase, 'http://localhost:8050');
  assert.equal(worker.stored.token, 'disposable-fixture-token');
  assert.equal(worker.stored.lastOperationId, 'old-operation');
  for (const { options } of worker.requests) {
    assert.equal(options.redirect, 'error');
    assert.equal(options.credentials, 'omit');
    assert.equal(options.cache, 'no-store');
  }
});

test('authenticated calls reject redirects and report transport failures with the local address', async () => {
  const worker = workerHarness((_url, options) => {
    assert.equal(options.redirect, 'error');
    assert.equal(options.credentials, 'omit');
    assert.equal(options.cache, 'no-store');
    throw new TypeError('Failed to fetch');
  });
  const result = await worker.send({ type: 'context' });
  assert.equal(result.ok, false);
  assert.match(result.error, /Could not connect to Job Search at http:\/\/127\.0\.0\.1:8050/);
});

test('popup restores its stable browser profile identity across openings', () => {
  assert.match(popupSource, /chrome\.storage\.local\.get\(\[[^\]]*'chromeProfileKey'/);
  assert.match(popupSource, /if \(!saved\.chromeProfileKey\) await chrome\.storage\.local\.set\(\{ chromeProfileKey \}\)/);
});
