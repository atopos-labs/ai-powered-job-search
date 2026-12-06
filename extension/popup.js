const $ = (id) => document.getElementById(id);
const DEFAULT_API_BASE = 'http://127.0.0.1:8050';
const PRIVACY_DISCLOSURE_VERSION = 2;
const WORKSPACE_COLORS = {
  '--app-canvas': '--canvas',
  '--app-raised': '--surface',
  '--app-text': '--ink',
  '--app-muted': '--muted',
  '--app-divider': '--line',
  '--app-input-line': '--field-line',
  '--app-primary': '--accent',
  '--app-on-primary': '--on-accent',
  '--app-accent-wash': '--tint',
};
const ACTIVE_STATES = new Set(['ACCEPTED', 'RESOLVING', 'IMPORTING', 'STARTING']);
const PREPARATION_POLL_INTERVAL = 2000;
const MARKETS = [
  ['UK', 'United Kingdom'], ['CA', 'Canada'], ['DE', 'Germany'], ['NL', 'Netherlands'],
  ['IE', 'Ireland'], ['AU', 'Australia'], ['REMOTE', 'Global remote'],
];

let tab = null;
let context = null;
let operationTimer = null;
let previewResult = null;
let operationInProgress = false;
let retryAvailable = false;
let pendingStatus = null;
let checkingStatus = false;
let connecting = false;
let disconnecting = false;
let resolvingLaunch = false;
let cancellingFill = false;
let currentOperation = null;
let supportedTab = false;
let readingJob = false;
let savingApplied = false;
let appliedReview = false;
let appliedSaved = false;
let browserModeEngines = { managed: ['gemini', 'codex', 'opencode'], current_tab: ['gemini'] };
let chromeProfileKey = null;

function tellWorker(message) {
  return new Promise((resolve, reject) => {
    chrome.runtime.sendMessage(message, (response) => {
      if (chrome.runtime.lastError) return reject(new Error(chrome.runtime.lastError.message));
      if (!response?.ok) {
        const error = new Error(response?.error || 'The request failed.');
        error.status = response?.status;
        error.code = response?.code;
        return reject(error);
      }
      resolve(response.result);
    });
  });
}

function feedback(message = '', kind = '') {
  $('feedback').textContent = message;
  $('feedback').dataset.kind = kind;
}

function setLocalLink(id, value) {
  const link = $(id);
  try {
    const url = new URL(value);
    const isLoopback = ['localhost', '[::1]'].includes(url.hostname) || /^127(?:\.\d+){3}$/.test(url.hostname);
    if (!['http:', 'https:'].includes(url.protocol) || !isLoopback || url.username || url.password) {
      throw new Error('Invalid local app URL');
    }
    link.href = url.href;
    link.hidden = false;
  } catch {
    link.removeAttribute('href');
    link.hidden = true;
  }
}

function isSupportedTab(current) {
  try {
    const { protocol, hostname, pathname } = new URL(current.url);
    return Number.isInteger(current.id) && ['https:', 'http:'].includes(protocol)
      && hostname !== 'chromewebstore.google.com'
      && !(['localhost', '127.0.0.1'].includes(hostname) && pathname === '/extension/connect')
      && !(hostname === 'chrome.google.com' && pathname.startsWith('/webstore'));
  } catch { return false; }
}

function showConnection(label, message, { canConnect = false, canReconnect = false, waiting = false } = {}) {
  setConnection(label, 'disconnected');
  $('connection-section').hidden = false;
  $('prepare-section').hidden = true;
  $('unsupported-section').hidden = true;
  $('reconnect-button').hidden = !canReconnect;
  $('connect-button').hidden = !canConnect;
  $('connect-button').textContent = waiting ? 'Open approval page' : 'Connect';
  $('connection-help').textContent = message;
}
function setConnection(label, state) {
  const node = $('connection-indicator');
  node.textContent = label;
  node.className = `connection ${state || ''}`;
}

function showPendingConnection() {
  showConnection('Awaiting approval', 'Select Allow on the Job Search approval page, then reopen this popup.', {
    canConnect: true, canReconnect: true, waiting: true,
  });
}

function applyWorkspaceAppearance(appearance) {
  if (!['light', 'dark'].includes(appearance?.scheme)) return false;
  const colors = { ...appearance.colors };
  colors['--app-on-primary'] ||= appearance.scheme === 'dark' ? '#193c33' : '#ffffff';
  if (!Object.keys(WORKSPACE_COLORS).every(name => /^#(?:[a-f\d]{3}|[a-f\d]{6})$/i.test(colors[name]))) return false;
  const root = document.documentElement;
  root.dataset.workspaceScheme = appearance.scheme;
  for (const [source, target] of Object.entries(WORKSPACE_COLORS)) {
    root.style.setProperty(target, colors[source]);
  }
  return true;
}

async function syncWorkspaceAppearance(approvalOrigin, cached) {
  if (!approvalOrigin) return;
  const url = new URL(approvalOrigin);
  if (cached?.origin === url.origin) applyWorkspaceAppearance(cached);
  const matches = await chrome.tabs.query({ url: `${url.protocol}//${url.hostname}/*` });
  for (const appTab of matches) {
    if (!Number.isInteger(appTab.id) || !appTab.url?.startsWith(`${url.origin}/`)) continue;
    const [frame] = await chrome.scripting.executeScript({
      target: { tabId: appTab.id },
      args: [url.origin, Object.keys(WORKSPACE_COLORS)],
      func: (origin, names) => {
        const root = document.documentElement;
        if (location.origin !== origin || !root.hasAttribute('data-job-search-workspace')) return null;
        const style = getComputedStyle(root);
        return {
          scheme: root.dataset.mantineColorScheme,
          colors: Object.fromEntries(names.map(name => [name, style.getPropertyValue(name).trim()])),
        };
      },
    });
    const appearance = { origin: url.origin, ...frame.result };
    if (!applyWorkspaceAppearance(appearance)) continue;
    await chrome.storage.local.set({ workspaceAppearance: appearance });
    return;
  }
}

async function loadPopup() {
  const { privacyDisclosureVersion } = await chrome.storage.local.get('privacyDisclosureVersion');
  if (privacyDisclosureVersion !== PRIVACY_DISCLOSURE_VERSION) {
    $('privacy-section').hidden = false;
    setConnection('Setup required', 'disconnected');
    return;
  }
  $('privacy-section').hidden = true;
  const saved = await chrome.storage.local.get(['apiBase', 'token', 'pipelineOrigin', 'workspaceAppearance', 'pendingConnection',
    'lastClientRequestId', 'lastOperationId', 'lastSourceUrl', 'market', 'browserMode', 'chromeProfileKey']);
  const appAddress = saved.apiBase || DEFAULT_API_BASE;
  $('api-base').value = appAddress;
  $('feedback').before($('disconnect-button'));
  $('disconnect-button').hidden = !saved.token;
  if (saved.pendingConnection) {
    try {
      const { status } = await tellWorker({ type: 'finishConnection' });
      if (status === 'approved') return loadPopup();
      if (status === 'pending') {
        showPendingConnection();
        return;
      }
    } catch (error) {
      showConnection('Connection unavailable', 'Make sure Job Search is running, then check the connection again.', { canReconnect: true });
      feedback(error.message, 'error');
      return;
    }
  }
  if (!saved.token) {
    showConnection('Not connected', 'Approve this browser in Job Search.', { canConnect: true });
    return;
  }
  try {
    context = await tellWorker({ type: 'context' });
    void syncWorkspaceAppearance(saved.pipelineOrigin, saved.workspaceAppearance).catch(() => {});
    chromeProfileKey = saved.chromeProfileKey || crypto.randomUUID();
    if (!saved.chromeProfileKey) await chrome.storage.local.set({ chromeProfileKey });
    const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
    tab = tabs[0] || null;
    supportedTab = isSupportedTab(tab);
    if (supportedTab) {
      $('page-title').textContent = tab.title || 'Current job posting';
      $('page-host').textContent = new URL(tab.url).hostname;
      $('options-panel').append($('disconnect-button'));
    }
    $('connection-section').hidden = true;
    $('prepare-section').hidden = !supportedTab;
    $('unsupported-section').hidden = supportedTab;
    populateContext(saved.market || context.default_country);
    browserModeEngines = context.browser_mode_engines || browserModeEngines;
    $('engine').value = context.default_engine;
    const defaultMode = (browserModeEngines.current_tab || []).includes($('engine').value) ? 'current_tab' : 'managed';
    $('browser-mode').value = (context.browser_modes || ['managed']).includes(saved.browserMode) ? saved.browserMode : defaultMode;
    updateBrowserMode();
    $('resume-filename').textContent = context.resume_filename || '';
    if (supportedTab && (saved.lastOperationId || saved.lastClientRequestId) && saved.lastSourceUrl === tab.url) {
      await refreshOperation(saved.lastOperationId, saved.lastClientRequestId);
    }
    setConnection('Connected', 'connected');
  } catch (error) {
    const needsApproval = error.status === 401;
    if (error.code === 'extension_identity_rejected') {
      showConnection('Update required', 'Open a version of Job Search that supports this copy of Companion, then check again.', { canReconnect: true });
      return;
    }
    showConnection(needsApproval ? 'Approval required' : 'Connection unavailable',
      needsApproval ? 'Select Connect to approve this browser again.'
        : 'Make sure Job Search is running, then check the connection again.',
      { canConnect: needsApproval, canReconnect: !needsApproval });
    feedback(error.message, 'error');
  }
}

$('accept-privacy').addEventListener('click', async () => {
  const button = $('accept-privacy');
  button.disabled = true;
  try {
    await chrome.storage.local.set({ privacyDisclosureVersion: PRIVACY_DISCLOSURE_VERSION });
    feedback();
    await loadPopup();
  } catch (error) {
    feedback(error.message, 'error');
  } finally {
    button.disabled = false;
  }
});

function populateContext(selectedMarket) {
  const select = $('market');
  select.replaceChildren(...MARKETS.map(([value, label]) => {
    const option = document.createElement('option');
    option.value = value;
    option.textContent = label;
    return option;
  }));
  select.value = MARKETS.some(([value]) => value === selectedMarket) ? selectedMarket : 'UK';
}

async function captureVisibleText() {
  if (!supportedTab) throw new Error('Open the job posting in the active tab, then reopen the extension.');
  const current = await chrome.tabs.get(tab.id);
  if (current.url !== tab.url) throw new Error('This tab navigated to a different page. Reopen the extension for the current posting.');
  const injection = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: () => {
    const root = document.querySelector('main,[role="main"],article') || document.body;
    const excluded = 'script,style,noscript,template,nav,footer,button,input,textarea,select,form,iframe,svg,details:not([open]),[hidden],[inert],[aria-hidden="true"],[role="textbox"],[role="combobox"],[role="listbox"]';
    function skip(element) {
      if (element.matches(excluded) || element.isContentEditable) return true;
      const style = getComputedStyle(element);
      return style.display === 'none' || ['hidden', 'collapse'].includes(style.visibility)
        || style.contentVisibility === 'hidden' || style.opacity === '0';
    }
    for (let ancestor = root; ancestor; ancestor = ancestor.parentElement) {
      if (skip(ancestor)) return '';
    }
    const chunks = [];
    let length = 0;
    let visited = 0;
    const pending = [root];
    while (pending.length && length < 20000 && visited < 12000) {
      const node = pending.pop();
      visited += 1;
      if (node !== root && node.nextSibling) pending.push(node.nextSibling);
      if (node.nodeType === Node.ELEMENT_NODE) {
        if (node.firstChild && !skip(node)) pending.push(node.firstChild);
      } else if (node.nodeType === Node.TEXT_NODE) {
        const text = node.data.slice(0, 20000 - length).replace(/\s+/g, ' ').trim();
        if (text) {
          chunks.push(text);
          length += text.length + 1;
        }
      }
    }
    return chunks.join('\n').slice(0, 20000);
  } });
  const text = injection?.[0]?.result || '';
  if (text.trim().length < 20) throw new Error('Could not find enough visible job-posting text on this page.');
  return text;
}

async function readDetails(capturedText = undefined) {
  if (!supportedTab) return;
  const current = await chrome.tabs.get(tab.id);
  if (current.url !== tab.url) throw new Error('This tab changed. Reopen Job Search on the current posting.');
  const result = await tellWorker({
    type: 'preview',
    body: {
      country_code: $('market').value,
      url: tab.url,
      page_title: tab.title || '',
      ...(capturedText ? { captured_text: capturedText } : {}),
    },
  });
  showDetails(result);
}

function showDetails(result) {
  currentOperation = null;
  previewResult = result;
  $('company').value = result.company || '';
  $('title').value = result.title || tab.title || '';
  $('location').value = result.location || '';
  $('requisition-id').value = result.requisition_id || '';
  $('description').value = result.description || '';
  try { $('target-host').textContent = `Apply on ${new URL(result.apply_url).hostname}`; }
  catch { $('target-host').textContent = 'Application site could not be verified.'; }
  const notes = [result.review_required ? result.extraction_message || 'Check the details before continuing.' : '', result.company_inferred ? 'Check the company name.' : ''].filter(Boolean);
  $('review-note').textContent = notes.join(' ');
  $('review-note').hidden = !notes.length;
  $('details-section').hidden = false;
  $('capture-details').hidden = !result.review_required || appliedReview;
  $('job-editor').open = !($('company').value.trim() && $('title').value.trim() && $('description').value.trim());
  retryAvailable = false;
  $('retry-button').hidden = true;
  $('operation-section').hidden = true;
  $('pipeline-link').hidden = true;
  $('attach-resume').checked = false;
  $('review-heading').textContent = appliedReview ? 'Review submitted application' : 'Prepare application';
  updateReviewSummary();
}

function updateReviewSummary() {
  $('review-title').textContent = $('title').value.trim() || 'Add the role title';
  $('review-company').textContent = [$('company').value.trim(), $('location').value.trim()].filter(Boolean).join(' · ');
}

function updatePrepareEnabled() {
  const busy = readingJob || operationInProgress || savingApplied || checkingStatus || cancellingFill || disconnecting;
  const alreadyApplied = appliedSaved || currentOperation?.available_action === 'track';
  const complete = $('company').value.trim() && $('title').value.trim() && $('description').value.trim();
  const settingUp = Boolean(previewResult && !$('details-section').hidden);
  $('review-incomplete').hidden = !settingUp || Boolean(complete && (previewResult.apply_url || appliedReview));
  $('review-incomplete').textContent = complete
    ? 'Use page text or reopen the employer’s posting to find the application site.'
    : 'Add the company, role title, and job description to continue.';
  $('resume-option').hidden = !settingUp || appliedReview || !context?.resume_available || !context?.resume_confirmation_ref;
  $('applied-controls').classList.toggle('confirming', appliedReview);
  $('applied-controls').classList.toggle('saved', alreadyApplied);
  $('applied-help').hidden = alreadyApplied;
  $('applied-help').textContent = appliedReview ? 'Save this only after you’ve submitted it.' : 'Already submitted on the employer’s site?';
  $('read-details').setAttribute('aria-busy', String(readingJob));
  $('mark-applied').setAttribute('aria-busy', String(savingApplied));
  $('read-details').disabled = busy || !supportedTab;
  const launchFinished = currentOperation?.state === 'LAUNCHED' || currentOperation?.available_action === 'track';
  $('read-details').hidden = Boolean(previewResult) || operationInProgress || retryAvailable || appliedSaved || launchFinished;
  $('prepare-button').hidden = retryAvailable || operationInProgress || appliedReview || appliedSaved || launchFinished;
  $('mark-applied').disabled = busy || alreadyApplied || Boolean(appliedReview && !complete);
  $('mark-applied').textContent = savingApplied ? 'Saving…' : alreadyApplied ? 'Applied ✓' : appliedReview ? 'Confirm & mark as applied' : 'Mark as applied';
  $('mark-applied').className = `button ${appliedReview ? 'primary' : 'secondary'}`;
  $('capture-details').disabled = busy;
  $('retry-button').disabled = busy || Boolean(previewResult && !complete);
  $('cancel-review').disabled = busy;
  $('disconnect-button').disabled = busy;
  $('confirm-no-agent').disabled = resolvingLaunch;
  $('resolve-button').disabled = resolvingLaunch || !$('confirm-no-agent').checked;
  const canCheckAgent = currentOperation?.state === 'LAUNCHED' && currentOperation.available_action === 'check';
  $('check-status').hidden = alreadyApplied || (!pendingStatus && !canCheckAgent);
  $('check-status').disabled = checkingStatus;
  $('check-status').setAttribute('aria-busy', String(checkingStatus));
  const canCancelFill = currentOperation && (ACTIVE_STATES.has(currentOperation.state) || currentOperation.state === 'LAUNCHED');
  $('back-from-fill').hidden = !canCancelFill || $('operation-section').hidden || alreadyApplied;
  $('back-from-fill').disabled = cancellingFill || checkingStatus || savingApplied || Boolean(currentOperation?.cancel_requested);
  for (const id of ['market', 'engine', 'browser-mode', 'attach-resume', 'company', 'title', 'location', 'requisition-id', 'description']) {
    $(id).disabled = busy;
  }
  $('prepare-button').disabled = !(
    !busy
    && !retryAvailable
    && previewResult?.apply_url
    && complete
    && tab?.url
    && (browserModeEngines[$('browser-mode').value] || []).includes($('engine').value)
  );
}

function updateBrowserMode() {
  const engine = $('engine').value;
  const cliName = { gemini: 'Antigravity', codex: 'Codex', opencode: 'OpenCode' }[engine];
  const supportsCurrentTab = (browserModeEngines.current_tab || []).includes(engine);
  if (!(browserModeEngines[$('browser-mode').value] || []).includes(engine)) {
    $('browser-mode').value = (browserModeEngines.managed || []).includes($('engine').value) ? 'managed' : 'current_tab';
  }
  const currentTabMode = $('browser-mode').value === 'current_tab';
  $('browser-mode').querySelector('option[value="current_tab"]').disabled = !supportsCurrentTab;
  $('current-tab-setup').hidden = !currentTabMode;
  $('browser-mode-help').textContent = currentTabMode
    ? 'Uses this tab and your existing login.'
    : supportsCurrentTab
      ? 'Opens a separate Chrome window. You may need to sign in.'
      : `${cliName} opens a separate Chrome window.`;
  $('options-summary').textContent = `${cliName} · ${currentTabMode ? 'This tab' : 'New window'}`;
  $('prepare-button').textContent = currentTabMode ? 'Fill this tab' : 'Open browser and fill';
  updatePrepareEnabled();
}

function drawOperation(operation) {
  window.clearTimeout(operationTimer);
  currentOperation = operation;
  operationInProgress = ACTIVE_STATES.has(operation.state) || operation.state === 'OUTCOME_UNKNOWN';
  const mustReviewAgain = operation.available_action === 'review' || operation.state === 'INTERRUPTED'
    || operation.error_code === 'launch_resolved';
  if (mustReviewAgain) clearReview();
  const canRefill = operation.available_action === 'refill';
  retryAvailable = canRefill || mustReviewAgain || (operation.state === 'FAILED' && operation.available_action === 'retry');
  if (retryAvailable && operation.engine) {
    $('engine').value = operation.engine;
    if (operation.browser_mode) $('browser-mode').value = operation.browser_mode;
    updateBrowserMode();
  }
  $('operation-section').hidden = false;
  $('operation-state').className = `state-dot ${operation.state === 'FAILED' ? 'failed' : ''}`;
  const states = {
    ACCEPTED: 'Request accepted', RESOLVING: 'Checking posting', IMPORTING: 'Saving role',
    STARTING: 'Starting agent', LAUNCHED: 'Agent launched', FAILED: 'Could not prepare',
    INTERRUPTED: 'Backend restarted', OUTCOME_UNKNOWN: 'Check launch status',
    CANCELLED: 'Fill cancelled',
  };
  const readyForReview = operation.preparation_state === 'READY_FOR_REVIEW';
  const needsUser = operation.preparation_state === 'NEEDS_USER';
  const reviewCounts = operation.review_counts;
  const hasCounts = Number.isInteger(reviewCounts?.verified) && Number.isInteger(reviewCounts?.unresolved);
  $('operation-heading').textContent = operation.cancel_requested ? 'Cancelling fill…'
    : readyForReview ? 'Ready for review' : needsUser ? 'Action needed'
      : canRefill ? 'Agent closed' : states[operation.state] || 'Preparation status';
  let message = operation.message || '';
  if (!operation.cancel_requested && (readyForReview || needsUser)) {
    message = readyForReview
      ? 'Review your answers and submit yourself on the employer’s site.'
      : canRefill ? 'The agent stopped at a step that needs your attention. Check the employer’s page.'
        : 'Open the preparation window to see what needs your attention.';
    if (hasCounts) message += ` ${reviewCounts.verified} verified · ${reviewCounts.unresolved} unresolved.`;
  } else if (operation.state === 'LAUNCHED' && !operation.available_action) {
    message = 'Follow the agent’s instructions, then check your answers on the employer’s site.';
  }
  $('operation-message').textContent = message;
  const hideReview = operationInProgress || operation.state === 'LAUNCHED' || operation.available_action === 'track';
  if (operation.state === 'CANCELLED') $('attach-resume').checked = false;
  $('details-section').hidden = !previewResult || hideReview;
  if (hideReview) {
    $('capture-details').hidden = true;
  }
  const warnings = $('operation-warnings');
  warnings.replaceChildren(...(operation.warnings || []).map((warning) => {
    const item = document.createElement('li');
    item.textContent = warning;
    return item;
  }));
  warnings.hidden = !(operation.warnings || []).length;
  setLocalLink('pipeline-link', operation.pipeline_url);
  $('retry-button').hidden = !retryAvailable;
  $('retry-button').textContent = canRefill ? 'Fill again' : previewResult ? 'Confirm & retry' : 'Review job again';
  const canResolve = operation.state === 'OUTCOME_UNKNOWN';
  $('resolve-confirmation').hidden = !canResolve;
  $('resolve-button').hidden = !canResolve;
  if (!canResolve) $('confirm-no-agent').checked = false;
  if (ACTIVE_STATES.has(operation.state)) {
    operationTimer = window.setTimeout(() => refreshOperation(operation.operation_id, operation.client_request_id), 1200);
  } else {
    schedulePreparationRefresh(operation);
  }
  updatePrepareEnabled();
}

function schedulePreparationRefresh(operation) {
  if (operation.state !== 'LAUNCHED' || operation.available_action !== 'check' || operation.cancel_requested
      || !['INSPECTING', 'NEEDS_USER'].includes(operation.preparation_state)) return;
  operationTimer = window.setTimeout(async () => {
    const isCurrent = () => currentOperation === operation && !appliedSaved && !appliedReview && !$('prepare-section').hidden;
    const canRefresh = () => isCurrent() && !pendingStatus && !checkingStatus && !cancellingFill && !savingApplied;
    if (!isCurrent()) return;
    if (canRefresh()) {
      try {
        const refreshed = await tellWorker({ type: 'status', operationId: operation.operation_id, clientRequestId: operation.client_request_id });
        if (canRefresh() && refreshed?.operation_id === operation.operation_id && refreshed.state
            && JSON.stringify(refreshed) !== JSON.stringify(operation)) {
          drawOperation(refreshed);
          return;
        }
      } catch {
        // Keep the last known state. The explicit status check still surfaces errors.
      }
    }
    if (isCurrent()) schedulePreparationRefresh(operation);
  }, PREPARATION_POLL_INTERVAL);
}

async function refreshOperation(operationId, clientRequestId) {
  if (checkingStatus || cancellingFill || (!operationId && !clientRequestId)) return;
  checkingStatus = true;
  pendingStatus = { operationId, clientRequestId };
  updatePrepareEnabled();
  try {
    const operation = await tellWorker({ type: 'status', operationId, clientRequestId });
    if (!operation?.operation_id || !operation.state) throw new Error('Job Search returned an incomplete launch status.');
    await chrome.storage.local.set({
      lastOperationId: operation.operation_id,
      ...(operation.client_request_id || clientRequestId ? { lastClientRequestId: operation.client_request_id || clientRequestId } : {}),
    });
    pendingStatus = null;
    feedback();
    drawOperation(operation);
    return operation;
  } catch (error) {
    if (error.status === 404) {
      pendingStatus = null;
      currentOperation = null;
      operationInProgress = false;
      $('operation-section').hidden = true;
      $('details-section').hidden = !previewResult;
      await chrome.storage.local.remove(['lastOperationId', 'lastClientRequestId', 'lastSourceUrl']);
      feedback('Job Search has no record of this launch. Review the job before trying again.', 'error');
    } else {
      operationInProgress = true;
      $('operation-section').hidden = false;
      $('operation-heading').textContent = 'Launch status unavailable';
      $('operation-message').textContent = 'Check the connection and launch status before starting another agent.';
      $('operation-warnings').hidden = true;
      feedback(error.message, 'error');
    }
  } finally {
    checkingStatus = false;
    updatePrepareEnabled();
  }
}

async function startPreparation() {
  if (operationInProgress || savingApplied || !previewResult?.apply_url || readingJob || appliedReview) return;
  if (!$('company').value.trim() || !$('title').value.trim() || !$('description').value.trim()) return;
  operationInProgress = true;
  retryAvailable = false;
  updatePrepareEnabled();
  feedback('');
  const clientRequestId = crypto.randomUUID();
  let sent = false;
  $('retry-button').hidden = true;
  $('operation-section').hidden = false;
  $('operation-heading').textContent = 'Preparing application…';
  $('operation-message').textContent = '';
  $('operation-warnings').hidden = true;
  try {
    const current = await chrome.tabs.get(tab.id);
    if (current.url !== tab.url) throw new Error('This tab navigated to a different page. Reopen the extension for the current posting.');
    const payload = {
      client_request_id: clientRequestId,
      country_code: $('market').value,
      url: tab.url,
      reviewed_apply_url: previewResult.apply_url,
      company: $('company').value.trim(),
      title: $('title').value.trim(),
      description: $('description').value.trim(),
      location: $('location').value.trim() || null,
      requisition_id: $('requisition-id').value.trim() || null,
      engine: $('engine').value,
      attach_resume_confirmed: $('attach-resume').checked,
      resume_confirmation_ref: $('attach-resume').checked ? context.resume_confirmation_ref : null,
      // The explicit fill action confirms the reviewed job details.
      metadata_reviewed: true,
      browser_mode: $('browser-mode').value,
      chrome_profile_key: $('browser-mode').value === 'current_tab' ? chromeProfileKey : null,
      chrome_tab_id: $('browser-mode').value === 'current_tab' ? tab.id : null,
      chrome_window_id: $('browser-mode').value === 'current_tab' ? tab.windowId : null,
      page_title: tab.title || '',
    };
    await chrome.storage.local.remove(['lastOperationId']);
    await chrome.storage.local.set({
      lastClientRequestId: clientRequestId,
      lastSourceUrl: tab.url,
      market: payload.country_code,
    });
    sent = true;
    const accepted = await tellWorker({ type: 'start', body: payload });
    await refreshOperation(accepted.operation_id, clientRequestId);
  } catch (error) {
    if (sent) {
      await refreshOperation(undefined, clientRequestId);
      if (!currentOperation && !pendingStatus) feedback(error.message, 'error');
    } else {
      operationInProgress = false;
      $('operation-section').hidden = !currentOperation;
      if (currentOperation) drawOperation(currentOperation);
      updatePrepareEnabled();
      feedback(error.message, 'error');
    }
  }
}

async function changeConnection(action) {
  if (connecting) return;
  connecting = true;
  feedback();
  for (const id of ['reconnect-button', 'connect-button', 'save-api-base', 'api-base']) $(id).disabled = true;
  try {
    await action();
  } catch (error) {
    feedback(error.message, 'error');
  } finally {
    connecting = false;
    for (const id of ['reconnect-button', 'connect-button', 'save-api-base', 'api-base']) $(id).disabled = false;
  }
}

$('save-api-base').addEventListener('click', () => changeConnection(async () => {
  const result = await tellWorker({ type: 'saveApiBase', apiBase: $('api-base').value.trim() });
  if (result.pairingCleared) context = null;
  await loadPopup();
  if (!$('feedback').textContent) feedback('Local address saved.');
}));
$('reconnect-button').addEventListener('click', () => changeConnection(loadPopup));
$('connect-button').addEventListener('click', () => changeConnection(async () => {
  const { approvalUrl } = await tellWorker({ type: 'beginConnection', apiBase: $('api-base').value.trim() });
  showPendingConnection();
  await chrome.tabs.create({ url: approvalUrl, active: true });
  window.close();
}));

async function readJob(usePageText = false) {
  if (readingJob || operationInProgress || savingApplied || !supportedTab) return;
  feedback('');
  readingJob = true;
  appliedReview = false;
  $('read-details').textContent = 'Reading job…';
  updatePrepareEnabled();
  try {
    await readDetails(usePageText ? await captureVisibleText() : undefined);
  } catch (error) {
    $('capture-details').hidden = false;
    feedback(error.message, 'error');
  } finally {
    readingJob = false;
    $('read-details').textContent = 'Read job';
    updatePrepareEnabled();
  }
  if (!$('details-section').hidden) $('review-heading').focus();
}
$('read-details').addEventListener('click', () => readJob());
$('capture-details').addEventListener('click', () => readJob(true));

$('mark-applied').addEventListener('click', async () => {
  if (savingApplied || readingJob || operationInProgress || appliedSaved || !supportedTab) return;
  savingApplied = true;
  feedback('');
  updatePrepareEnabled();
  try {
    const current = await chrome.tabs.get(tab.id);
    if (current.url !== tab.url) throw new Error('This tab changed. Reopen the extension on the application page.');
    const body = {country_code: $('market').value, url: tab.url};
    if (!appliedReview) {
      const result = await tellWorker({type: 'appliedPreview', body});
      if (!result.job_id) {
        appliedReview = true;
        showDetails(result);
        $('review-heading').focus();
        return;
      }
    }
    const result = await tellWorker({type: 'markApplied', body: {
      ...body, confirmed_submission: true,
      ...(appliedReview ? {
        reviewed_apply_url: previewResult.apply_url,
        company: $('company').value.trim(), title: $('title').value.trim(),
        description: $('description').value.trim(), location: $('location').value.trim() || null,
        requisition_id: $('requisition-id').value.trim() || null,
      } : {}),
    }});
    appliedSaved = true;
    appliedReview = false;
    window.clearTimeout(operationTimer);
    $('details-section').hidden = true;
    $('operation-section').hidden = true;
    $('read-details').hidden = true;
    $('capture-details').hidden = true;
    $('retry-button').hidden = true;
    setLocalLink('pipeline-link', result.pipeline_url);
    feedback(`${result.title} at ${result.company} ${result.already_applied ? 'was already marked as applied' : 'was saved as applied'}.${result.next_action_due_at ? ` Follow up on ${result.next_action_due_at}.` : ''}`, 'success');
  } catch (error) {
    feedback(`${error.message} Try marking it as applied again.`, 'error');
  } finally {
    savingApplied = false;
    updatePrepareEnabled();
  }
});

$('prepare-button').addEventListener('click', startPreparation);
$('retry-button').addEventListener('click', async () => {
  if (currentOperation?.available_action === 'refill') {
    await readJob();
    return;
  }
  $('retry-button').hidden = true;
  if (!previewResult) {
    retryAvailable = false;
    updatePrepareEnabled();
    await readJob();
    return;
  }
  void startPreparation();
});
$('check-status').addEventListener('click', () => {
  if (pendingStatus) void refreshOperation(pendingStatus.operationId, pendingStatus.clientRequestId);
  else if (currentOperation) void refreshOperation(currentOperation.operation_id, currentOperation.client_request_id);
});
$('back-from-fill').addEventListener('click', async () => {
  if ($('back-from-fill').disabled || !currentOperation?.operation_id) return;
  window.clearTimeout(operationTimer);
  cancellingFill = true;
  updatePrepareEnabled();
  let operation;
  try {
    operation = await tellWorker({ type: 'cancel', operationId: currentOperation.operation_id });
  } catch (error) {
    drawOperation(currentOperation);
    feedback(error.message, 'error');
  } finally {
    cancellingFill = false;
    updatePrepareEnabled();
  }
  if (operation) {
    feedback();
    drawOperation(operation);
    if (operation.state === 'CANCELLED') {
      if (previewResult) $('review-heading').focus();
      else await readJob();
    }
  }
});
$('confirm-no-agent').addEventListener('change', updatePrepareEnabled);
$('resolve-button').addEventListener('click', async () => {
  if (resolvingLaunch || !$('confirm-no-agent').checked || !currentOperation?.operation_id) return;
  resolvingLaunch = true;
  updatePrepareEnabled();
  try {
    const operation = await tellWorker({ type: 'resolveLaunch', operationId: currentOperation.operation_id, body: { confirm_no_running_process: true } });
    feedback();
    $('confirm-no-agent').checked = false;
    drawOperation(operation);
  } catch (error) {
    feedback(error.message, 'error');
  } finally {
    resolvingLaunch = false;
    updatePrepareEnabled();
  }
});
for (const field of ['company', 'title', 'location', 'description']) $(field).addEventListener('input', () => {
  updateReviewSummary();
  updatePrepareEnabled();
});
function clearReview() {
  $('details-section').hidden = true;
  $('capture-details').hidden = true;
  $('attach-resume').checked = false;
  previewResult = null;
  appliedReview = false;
}
$('cancel-review').addEventListener('click', () => {
  clearReview();
  feedback();
  if (retryAvailable && currentOperation?.available_action !== 'refill') $('retry-button').textContent = 'Review job again';
  updatePrepareEnabled();
  $(retryAvailable ? 'retry-button' : 'read-details').focus();
});
$('market').addEventListener('change', () => {
  clearReview();
  if (retryAvailable && currentOperation?.available_action !== 'refill') $('retry-button').textContent = 'Review job again';
  updatePrepareEnabled();
  void chrome.storage.local.set({ market: $('market').value }).catch((error) => feedback(error.message, 'error'));
});
$('engine').addEventListener('change', updateBrowserMode);
$('browser-mode').addEventListener('change', () => {
  updateBrowserMode();
  void chrome.storage.local.set({ browserMode: $('browser-mode').value }).catch((error) => feedback(error.message, 'error'));
});
$('disconnect-button').addEventListener('click', async () => {
  if (disconnecting) return;
  disconnecting = true;
  updatePrepareEnabled();
  feedback('Disconnecting Companion…');
  try {
    await tellWorker({ type: 'disconnect' });
    window.location.reload();
  } catch (error) {
    feedback(error.status === 404 || error.status === 405
      ? 'This version of Job Search needs you to revoke the pairing in Settings → Advanced → Chrome extension connections.'
      : error.message, 'error');
    disconnecting = false;
    updatePrepareEnabled();
  }
});

$('pipeline-link').addEventListener('click', async (event) => {
  event.preventDefault();
  try {
    await chrome.tabs.create({ url: $('pipeline-link').href, active: true });
    window.close();
  } catch (error) {
    feedback(`Could not open Job Search. ${error.message}`, 'error');
  }
});

void loadPopup().catch((error) => {
  showConnection('Connection unavailable', 'Check the connection again.', { canReconnect: true });
  feedback(error.message, 'error');
});
