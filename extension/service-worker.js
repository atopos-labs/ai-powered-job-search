const DEFAULT_API_BASE = 'http://127.0.0.1:8050';

function normalizeApiBase(value) {
  let url;
  try { url = new URL(value || DEFAULT_API_BASE); } catch { throw new Error('Enter a valid local backend address.'); }
  if (url.protocol !== 'http:' || !['127.0.0.1', 'localhost'].includes(url.hostname) || url.username || url.password) {
    throw new Error('The backend address must use HTTP on localhost or 127.0.0.1.');
  }
  return url.origin;
}

async function callApi(message) {
  const stored = await chrome.storage.local.get(['apiBase', 'token', 'pairingId', 'pipelineOrigin']);
  const apiBase = normalizeApiBase(message.apiBase || stored.apiBase || DEFAULT_API_BASE);
  if (message.type === 'saveApiBase') {
    await chrome.storage.local.set({ apiBase });
    return { apiBase };
  }

  if (message.type === 'pair') {
    const code = String(message.code || '').trim();
    if (!/^\d{8}$/.test(code)) throw new Error('Enter the 8-digit pairing code generated in Job Search Workspace Settings.');
    const response = await fetch(`${apiBase}/api/extension/pair`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Mission-Control-Extension-Id': chrome.runtime.id },
      body: JSON.stringify({ code }),
      signal: AbortSignal.timeout(15000),
    });
    const body = await parseResponse(response);
    await chrome.storage.local.set({ apiBase, token: body.token, pairingId: body.pairing_id, pipelineOrigin: body.app_origin });
    return { paired: true };
  }

  if (!stored.token) throw new Error('Pair the extension in Job Search Workspace Settings first.');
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
  const path = paths[message.type];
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
  const response = await fetch(`${apiBase}${path}`, options);
  return parseResponse(response);
}

async function parseResponse(response) {
  let body;
  try { body = await response.json(); } catch { body = {}; }
  if (!response.ok) {
    const detail = body?.detail;
    const message = typeof detail === 'string' ? detail
      : Array.isArray(detail) ? detail.map((item) => `${(item.loc || []).slice(1).join('.') || 'Request'}: ${item.msg}`).join('; ')
        : detail?.message || `Local app returned HTTP ${response.status}.`;
    const error = new Error(message);
    error.status = response.status;
    error.code = detail?.code;
    throw error;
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
