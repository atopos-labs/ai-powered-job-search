const DEFAULT_API_BASE = 'http://127.0.0.1:8050';
const resetPairing = {
  token: null, pairingId: null, pipelineOrigin: null,
  lastClientRequestId: null, lastOperationId: null, lastSourceUrl: null,
};

function normalizeApiBase(value) {
  let url;
  try { url = new URL(value || DEFAULT_API_BASE); } catch { throw new Error('Enter a valid local backend address.'); }
  if (url.protocol !== 'http:' || !['127.0.0.1', 'localhost'].includes(url.hostname) || url.username || url.password) {
    throw new Error('The backend address must use HTTP on localhost or 127.0.0.1.');
  }
  return url.origin;
}

async function callApi(message) {
  const stored = await chrome.storage.local.get(['apiBase', 'token']);
  const savedBase = normalizeApiBase(stored.apiBase);
  const apiBase = normalizeApiBase(message.apiBase || savedBase);
  if (message.type === 'saveApiBase') {
    const pairingCleared = apiBase !== savedBase;
    await chrome.storage.local.set(pairingCleared ? { ...resetPairing, apiBase } : { apiBase });
    return { apiBase, pairingCleared };
  }

  if (message.type === 'pair') {
    const code = String(message.code || '').trim();
    if (!/^\d{8}$/.test(code)) throw new Error('Enter the 8-digit pairing code generated in Job Search Settings.');
    const body = await requestLocal(apiBase, '/api/extension/pair', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Mission-Control-Extension-Id': chrome.runtime.id },
      body: JSON.stringify({ code }),
      signal: AbortSignal.timeout(15000),
    });
    if (typeof body.token !== 'string' || !body.token || typeof body.pairing_id !== 'string' || !body.pairing_id) {
      throw new Error('The local app returned an incomplete pairing response. Generate a new pairing code and try again.');
    }
    await chrome.storage.local.set({
      ...resetPairing, apiBase, token: body.token, pairingId: body.pairing_id, pipelineOrigin: body.app_origin || null,
    });
    return { paired: true };
  }

  if (!stored.token || apiBase !== savedBase) {
    const error = new Error('Pair the extension with this backend in Job Search Settings first.');
    error.status = 401;
    error.code = 'pairing_required';
    throw error;
  }
  const paths = {
    context: '/api/extension/context',
    preview: '/api/extension/preview',
    start: '/api/extension/preparations',
    appliedPreview: '/api/extension/applied-preview',
    markApplied: '/api/extension/applied',
  };
  if (message.type === 'status') {
    if (message.operationId) paths.status = `/api/extension/operations/${encodeURIComponent(message.operationId)}`;
    else if (message.clientRequestId) paths.status = `/api/extension/operations/by-client/${encodeURIComponent(message.clientRequestId)}`;
  }
  if (message.type === 'resolveLaunch' && message.operationId) {
    paths.resolveLaunch = `/api/extension/operations/${encodeURIComponent(message.operationId)}/resolve-launch`;
  }
  const path = Object.hasOwn(paths, message.type) ? paths[message.type] : null;
  if (!path) throw new Error('Unsupported extension request.');
  const options = {
    method: ['preview', 'start', 'resolveLaunch', 'appliedPreview', 'markApplied'].includes(message.type) ? 'POST' : 'GET',
    headers: { Authorization: `Bearer ${stored.token}`, 'X-Mission-Control-Extension-Id': chrome.runtime.id },
    signal: AbortSignal.timeout(['preview', 'appliedPreview', 'markApplied'].includes(message.type) ? 60000 : 15000),
  };
  if (options.method === 'POST') {
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(message.body || {});
  }
  return requestLocal(apiBase, path, options);
}

async function requestLocal(apiBase, path, options) {
  let response;
  try {
    response = await fetch(`${apiBase}${path}`, {
      ...options, redirect: 'error', credentials: 'omit', cache: 'no-store',
    });
  } catch (cause) {
    if (options.signal.aborted) throw new Error('The local Job Search app took too long to respond.');
    throw new Error(`Could not connect to Job Search at ${apiBase}. Check that the backend is running at this address.`, { cause });
  }
  return parseResponse(response);
}

async function parseResponse(response) {
  let body;
  try { body = await response.json(); } catch { body = null; }
  if (!response.ok) {
    const detail = body?.detail;
    const message = typeof detail === 'string' ? detail
      : Array.isArray(detail) && detail.length ? detail.map((item) => `${(Array.isArray(item?.loc) ? item.loc.slice(1).join('.') : '') || 'Request'}: ${item?.msg || 'Invalid value'}`).join('; ')
        : detail?.message || `Local app returned HTTP ${response.status}.`;
    const error = new Error(message);
    error.status = response.status;
    error.code = detail?.code;
    throw error;
  }
  if (!body || typeof body !== 'object' || Array.isArray(body)) {
    throw new Error('The backend returned an unexpected response. Check the address for the local Job Search app.');
  }
  return body;
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (sender.id !== chrome.runtime.id || !message || typeof message.type !== 'string') return false;
  callApi(message).then(
    (result) => sendResponse({ ok: true, result }),
    (error) => sendResponse({ ok: false, error: error?.message || 'The local request failed.', status: error?.status, code: error?.code }),
  );
  return true;
});
