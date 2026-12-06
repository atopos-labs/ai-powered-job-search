const DEFAULT_API_BASE = 'http://127.0.0.1:8050';
const PRIVACY_DISCLOSURE_VERSION = 2;
const connectionMessages = new Set(['saveApiBase', 'beginConnection', 'finishConnection', 'disconnect']);
const resetPairing = {
  token: null, pairingId: null, pipelineOrigin: null,
  lastClientRequestId: null, lastOperationId: null, lastSourceUrl: null,
  pendingConnection: null, workspaceAppearance: null,
};
let connectionWork = Promise.resolve();

function normalizeApiBase(value) {
  let url;
  try { url = new URL(value || DEFAULT_API_BASE); } catch { throw new Error('Enter a valid local backend address.'); }
  if (url.protocol !== 'http:' || !['127.0.0.1', 'localhost'].includes(url.hostname) || url.username || url.password) {
    throw new Error('The backend address must use HTTP on localhost or 127.0.0.1.');
  }
  return url.origin;
}

async function callApi(message) {
  const stored = await chrome.storage.local.get(['apiBase', 'token', 'pendingConnection', 'privacyDisclosureVersion']);
  if (stored.privacyDisclosureVersion !== PRIVACY_DISCLOSURE_VERSION) {
    const error = new Error('Open Job Search Companion and review its data-use disclosure.');
    error.code = 'privacy_consent_required';
    throw error;
  }
  const savedBase = normalizeApiBase(stored.apiBase);
  const apiBase = normalizeApiBase(message.apiBase || savedBase);
  if (message.type === 'saveApiBase') {
    const pairingCleared = apiBase !== savedBase;
    await chrome.storage.local.set(pairingCleared ? { ...resetPairing, apiBase } : { apiBase });
    return { apiBase, pairingCleared };
  }

  if (message.type === 'disconnect') {
    if (apiBase !== savedBase) throw new Error('Disconnect using the saved Job Search address.');
    if (stored.token) {
      try {
        await requestLocal(savedBase, '/api/extension/connection', {
          method: 'DELETE',
          headers: { Authorization: `Bearer ${stored.token}`, 'X-Mission-Control-Extension-Id': chrome.runtime.id },
          signal: AbortSignal.timeout(15000),
        });
      } catch (error) {
        if (error.code !== 'pairing_required') throw error;
      }
    }
    await chrome.storage.local.set(resetPairing);
    return { disconnected: true };
  }

  if (message.type === 'beginConnection' || message.type === 'finishConnection') {
    if (apiBase !== savedBase) throw new Error('Save the local app address before connecting.');
    const pending = stored.pendingConnection?.apiBase === savedBase ? stored.pendingConnection : null;
    if (message.type === 'beginConnection') {
      if (pending) return { approvalUrl: `${pending.approvalOrigin}/extension/connect#${pending.id}` };
      const body = await connectionRequest(savedBase, '/api/extension/connection-requests');
      if (!/^[a-f0-9]{32}$/.test(body.request_id) || !/^[A-Za-z0-9_-]{43}$/.test(body.token)) {
        throw new Error('Job Search returned an incomplete connection request. Try connecting again.');
      }
      if (typeof body.approval_origin !== 'string' || !body.approval_origin) throw new Error('Job Search did not return an approval address.');
      const approvalOrigin = normalizeApiBase(body.approval_origin);
      await chrome.storage.local.set({ pendingConnection: { id: body.request_id, token: body.token, apiBase: savedBase, approvalOrigin } });
      return { approvalUrl: `${approvalOrigin}/extension/connect#${body.request_id}` };
    }
    if (!pending) return { status: 'ended' };
    const { status, app_origin } = await connectionRequest(savedBase, `/api/extension/connection-requests/${pending.id}/status`, pending.token);
    if (status === 'approved') {
      if (app_origin !== pending.approvalOrigin) throw new Error('The approval address changed. Save the local app address and reconnect.');
      await chrome.storage.local.set({
        ...resetPairing, apiBase: savedBase, token: pending.token, pairingId: pending.id, pipelineOrigin: pending.approvalOrigin,
      });
    } else if (status === 'ended') {
      await chrome.storage.local.set({ pendingConnection: null });
    } else if (status !== 'pending') {
      throw new Error('Could not check the connection. Try again.');
    }
    return { status };
  }

  if (!stored.token || apiBase !== savedBase) {
    const error = new Error('Select Connect in Job Search Companion first.');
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
  if (message.type === 'cancel' && message.operationId) {
    paths.cancel = `/api/extension/operations/${encodeURIComponent(message.operationId)}/cancel`;
  }
  const path = Object.hasOwn(paths, message.type) ? paths[message.type] : null;
  if (!path) throw new Error('Unsupported extension request.');
  const options = {
    method: ['preview', 'start', 'resolveLaunch', 'cancel', 'appliedPreview', 'markApplied'].includes(message.type) ? 'POST' : 'GET',
    headers: { Authorization: `Bearer ${stored.token}`, 'X-Mission-Control-Extension-Id': chrome.runtime.id },
    signal: AbortSignal.timeout(['preview', 'appliedPreview', 'markApplied'].includes(message.type) ? 60000 : 15000),
  };
  if (options.method === 'POST') {
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(message.body || {});
  }
  return requestLocal(apiBase, path, options);
}

function connectionRequest(apiBase, path, token) {
  const headers = { 'X-Mission-Control-Extension-Id': chrome.runtime.id };
  if (token) headers.Authorization = `Bearer ${token}`;
  return requestLocal(apiBase, path, { method: 'POST', headers, signal: AbortSignal.timeout(15000) });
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
  const result = connectionMessages.has(message.type) ? connectionWork.then(() => callApi(message)) : callApi(message);
  if (connectionMessages.has(message.type)) connectionWork = result.catch(() => {});
  result.then(
    (result) => sendResponse({ ok: true, result }),
    (error) => sendResponse({ ok: false, error: error?.message || 'The local request failed.', status: error?.status, code: error?.code }),
  );
  return true;
});
