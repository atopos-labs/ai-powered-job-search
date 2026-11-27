const $ = (id) => document.getElementById(id);
const DEFAULT_API_BASE = 'http://127.0.0.1:8050';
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
let readingJob = false;
let savingApplied = false;
let appliedReview = false;
let appliedSaved = false;
let browserModeEngines = { managed: ['gemini', 'codex'], current_tab: ['gemini'] };
let chromeProfileKey = null;

function tellWorker(message) {
  return new Promise((resolve, reject) => {
    chrome.runtime.sendMessage(message, (response) => {
      if (chrome.runtime.lastError) return reject(new Error(chrome.runtime.lastError.message));
      if (!response?.ok) {
        const error = new Error(response?.error || 'The request failed.');
        error.status = response?.status;
        return reject(error);
      }
      resolve(response.result);
    });
  });
}

function feedback(message = '') { $('feedback').textContent = message; }
function setConnection(label, state) {
  const node = $('connection-indicator');
  node.textContent = label;
  node.className = `connection ${state || ''}`;
}

async function loadPopup() {
  const saved = await chrome.storage.local.get(['apiBase', 'token', 'pipelineOrigin', 'lastClientRequestId', 'lastOperationId', 'lastSourceUrl', 'market', 'browserMode', 'chromeProfileKey']);
  $('api-base').value = saved.apiBase || DEFAULT_API_BASE;
  chromeProfileKey = saved.chromeProfileKey || crypto.randomUUID();
  if (!saved.chromeProfileKey) await chrome.storage.local.set({ chromeProfileKey });
  const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
  tab = tabs[0] || null;
  if (tab) {
    $('page-title').textContent = tab.title || 'Current job posting';
    try { $('page-host').textContent = new URL(tab.url || '').hostname; } catch { $('page-host').textContent = ''; }
  }
  $('connection-section').hidden = false;
  $('settings-link').href = `${saved.pipelineOrigin || 'http://localhost:5173'}/?view=settings`;
  $('settings-link').hidden = false;
  if (!saved.token) {
    setConnection('Not paired', 'disconnected');
    return;
  }
  try {
    context = await tellWorker({ type: 'context' });
    setConnection('Connected', 'connected');
    $('connection-section').hidden = true;
    $('prepare-section').hidden = false;
    $('disconnect-button').hidden = false;
    populateContext(saved.market || context.default_country);
    browserModeEngines = context.browser_mode_engines || browserModeEngines;
    $('engine').value = context.default_engine;
    const defaultMode = (browserModeEngines.current_tab || []).includes($('engine').value) ? 'current_tab' : 'managed';
    $('browser-mode').value = (context.browser_modes || ['managed']).includes(saved.browserMode) ? saved.browserMode : defaultMode;
    updateBrowserMode();
    if (context.resume_available) {
      $('resume-filename').textContent = context.resume_filename;
      $('resume-option').hidden = false;
    }
    if ((saved.lastOperationId || saved.lastClientRequestId) && (!saved.lastSourceUrl || saved.lastSourceUrl === tab?.url)) {
      await refreshOperation(saved.lastOperationId, saved.lastClientRequestId);
    }
  } catch (error) {
    const label = error.status === 401 ? 'Pairing required'
      : error.status === 403 ? 'Connection blocked'
        : error.status ? 'Backend error' : 'Backend unavailable';
    setConnection(label, 'disconnected');
    $('connection-section').hidden = false;
    $('prepare-section').hidden = true;
    feedback(error.message);
  }
}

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
  if (!tab?.id) throw new Error('Open the job posting in the active tab, then reopen the extension.');
  const current = await chrome.tabs.get(tab.id);
  if (current.url !== tab.url) throw new Error('This tab navigated to a different page. Reopen the extension for the current posting.');
  const injection = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: () => {
    const root = document.querySelector('main,[role="main"],article') || document.body;
    const clone = root.cloneNode(true);
    clone.querySelectorAll('script,style,noscript,nav,header,footer,button,input,textarea,select,option,form,[hidden],[aria-hidden="true"]').forEach((node) => node.remove());
    const staging = document.createElement('div');
    staging.style.cssText = `position:fixed;left:-100000px;top:0;width:${Math.max(root.clientWidth, 320)}px;pointer-events:none;z-index:-2147483647`;
    staging.append(clone);
    document.body.append(staging);
    const text = String(clone.innerText || clone.textContent || '').replace(/\n{3,}/g, '\n\n').slice(0, 20000);
    staging.remove();
    return text;
  } });
  const text = injection?.[0]?.result || '';
  if (text.trim().length < 20) throw new Error('Could not find enough visible job-posting text on this page.');
  return text;
}

async function readDetails(capturedText = undefined) {
  if (!tab?.url || !/^https?:\/\//i.test(tab.url)) {
    throw new Error('Open a normal HTTP or HTTPS job posting in the active tab.');
  }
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
  previewResult = result;
  $('company').value = result.company || '';
  $('title').value = result.title || tab.title || '';
  $('location').value = result.location || '';
  $('requisition-id').value = result.requisition_id || '';
  $('description').value = result.description || '';
  try { $('target-host').textContent = `Application target: ${new URL(result.apply_url).hostname}`; }
  catch { $('target-host').textContent = 'Application target could not be verified.'; }
  const notes = [result.review_required ? result.extraction_message : '', result.company_inferred ? 'Check the company name.' : ''].filter(Boolean);
  $('review-note').textContent = notes.join(' ');
  $('review-note').hidden = !notes.length;
  $('details-section').hidden = false;
  $('capture-details').hidden = !result.review_required;
  $('job-editor').open = !($('company').value.trim() && $('title').value.trim() && $('description').value.trim());
  retryAvailable = false;
  $('retry-button').hidden = true;
  $('operation-section').hidden = true;
  $('pipeline-link').hidden = true;
  updateReviewSummary();
}

function updateReviewSummary() {
  $('review-title').textContent = $('title').value.trim() || 'Add the role title';
  $('review-company').textContent = [$('company').value.trim(), $('location').value.trim()].filter(Boolean).join(' · ');
}

function updatePrepareEnabled() {
  const busy = readingJob || operationInProgress || savingApplied;
  const complete = $('company').value.trim() && $('title').value.trim() && $('description').value.trim();
  $('read-details').setAttribute('aria-busy', String(readingJob));
  $('mark-applied').setAttribute('aria-busy', String(savingApplied));
  $('read-details').disabled = busy;
  $('read-details').hidden = Boolean(previewResult) || operationInProgress || retryAvailable || appliedSaved;
  $('prepare-button').hidden = retryAvailable || operationInProgress || appliedReview || appliedSaved;
  $('mark-applied').disabled = busy || appliedSaved || Boolean(appliedReview && !complete);
  $('mark-applied').textContent = savingApplied ? 'Saving…' : appliedSaved ? 'Applied ✓' : appliedReview ? 'Confirm & mark as applied' : 'Mark as applied';
  $('mark-applied').className = `button ${appliedReview ? 'primary' : 'secondary'} full`;
  $('capture-details').disabled = busy;
  $('retry-button').disabled = busy || Boolean(previewResult && !complete);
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
  if (!(browserModeEngines[$('browser-mode').value] || []).includes($('engine').value)) {
    $('browser-mode').value = (browserModeEngines.managed || []).includes($('engine').value) ? 'managed' : 'current_tab';
  }
  const currentTabMode = $('browser-mode').value === 'current_tab';
  $('browser-mode').querySelector('option[value="current_tab"]').disabled = !(browserModeEngines.current_tab || []).includes($('engine').value);
  $('current-tab-setup').hidden = !currentTabMode;
  $('browser-mode-help').textContent = currentTabMode
    ? 'Uses this tab and your existing login.'
    : $('engine').value === 'codex'
      ? 'Codex opens a separate Chrome window. Choose AGY to use this tab.'
      : 'Opens a separate Chrome window. You may need to sign in.';
  $('options-summary').textContent = `${$('engine').value === 'codex' ? 'Codex' : 'AGY'} · ${currentTabMode ? 'This tab' : 'New window'}`;
  $('prepare-button').textContent = currentTabMode ? 'Confirm & fill this tab' : 'Confirm & open browser';
  updatePrepareEnabled();
}

function drawOperation(operation) {
  if (!operation) return;
  operationInProgress = ['ACCEPTED', 'RESOLVING', 'IMPORTING', 'STARTING', 'OUTCOME_UNKNOWN'].includes(operation.state);
  retryAvailable = operation.state === 'FAILED' && operation.available_action === 'retry';
  if (retryAvailable && operation.engine) {
    $('engine').value = operation.engine;
    if (operation.browser_mode) $('browser-mode').value = operation.browser_mode;
    updateBrowserMode();
  }
  updatePrepareEnabled();
  $('operation-section').hidden = false;
  $('operation-state').className = `state-dot ${operation.state === 'FAILED' ? 'failed' : ''}`;
  const states = {
    ACCEPTED: 'Request accepted', RESOLVING: 'Checking posting', IMPORTING: 'Saving role',
    STARTING: 'Starting agent', LAUNCHED: 'Agent launched', FAILED: 'Could not prepare',
    INTERRUPTED: 'Backend restarted', OUTCOME_UNKNOWN: 'Check launch status',
  };
  $('operation-heading').textContent = states[operation.state] || 'Preparation status';
  $('operation-message').textContent = operation.state === 'LAUNCHED'
    ? 'Continue in the agent window, then review your answers.'
    : operation.message || '';
  $('details-section').hidden = !previewResult || operationInProgress || operation.state === 'LAUNCHED';
  if (operationInProgress || operation.state === 'LAUNCHED') {
    $('capture-details').hidden = true;
  }
  const warnings = $('operation-warnings');
  warnings.replaceChildren(...(operation.warnings || []).map((warning) => {
    const item = document.createElement('li');
    item.textContent = warning;
    return item;
  }));
  warnings.hidden = !(operation.warnings || []).length;
  if (operation.pipeline_url) {
    $('pipeline-link').href = operation.pipeline_url;
    $('pipeline-link').hidden = false;
  }
  $('retry-button').hidden = !retryAvailable;
  $('retry-button').textContent = previewResult ? 'Confirm & retry' : 'Review job again';
  const canResolve = operation.state === 'OUTCOME_UNKNOWN';
  $('resolve-confirmation').hidden = !canResolve;
  $('resolve-button').hidden = !canResolve;
  $('resolve-button').disabled = !canResolve || !$('confirm-no-agent').checked;
  if (['ACCEPTED', 'RESOLVING', 'IMPORTING', 'STARTING'].includes(operation.state)) {
    window.clearTimeout(operationTimer);
    operationTimer = window.setTimeout(() => refreshOperation(operation.operation_id, operation.client_request_id), 1200);
  }
}

async function refreshOperation(operationId, clientRequestId) {
  try {
    const operation = await tellWorker({ type: 'status', operationId, clientRequestId });
    await chrome.storage.local.set({ lastOperationId: operation.operation_id, lastClientRequestId: operation.client_request_id || clientRequestId });
    drawOperation(operation);
    return operation;
  } catch (error) {
    if (/not found/i.test(error.message)) return null;
    feedback(error.message);
    return undefined;
  }
}

async function startPreparation() {
  if (operationInProgress || !previewResult || readingJob) return;
  if (!$('company').value.trim() || !$('title').value.trim() || !$('description').value.trim()) return;
  operationInProgress = true;
  retryAvailable = false;
  updatePrepareEnabled();
  feedback('');
  const clientRequestId = crypto.randomUUID();
  $('retry-button').hidden = true;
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
      // The explicit Confirm & fill action is the metadata-review confirmation.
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
    const accepted = await tellWorker({ type: 'start', body: payload });
    await chrome.storage.local.set({ lastOperationId: accepted.operation_id });
    await refreshOperation(accepted.operation_id, clientRequestId);
  } catch (error) {
    feedback(`${error.message} If the request may have reached the backend, reopen the extension to recover its status.`);
    const recovered = await refreshOperation(undefined, clientRequestId);
    if (recovered === null) {
      operationInProgress = false;
      updatePrepareEnabled();
    }
  }
}

$('save-api-base').addEventListener('click', async () => {
  try {
    await tellWorker({ type: 'saveApiBase', apiBase: $('api-base').value.trim() });
    feedback('Local backend address saved.');
  } catch (error) { feedback(error.message); }
});

$('pair-button').addEventListener('click', async () => {
  try {
    await tellWorker({ type: 'saveApiBase', apiBase: $('api-base').value.trim() });
    await tellWorker({ type: 'pair', apiBase: $('api-base').value.trim(), code: $('pairing-code').value.trim() });
    feedback('Extension paired.');
    await loadPopup();
  } catch (error) { feedback(error.message); }
});

async function readJob(usePageText = false) {
  if (readingJob || operationInProgress) return;
  feedback('');
  readingJob = true;
  appliedReview = false;
  $('read-details').textContent = 'Reading job…';
  updatePrepareEnabled();
  try {
    await readDetails(usePageText ? await captureVisibleText() : undefined);
  } catch (error) {
    $('capture-details').hidden = false;
    feedback(error.message);
  } finally {
    readingJob = false;
    $('read-details').textContent = 'Read job';
    updatePrepareEnabled();
  }
}
$('read-details').addEventListener('click', () => readJob());
$('capture-details').addEventListener('click', () => readJob(true));

$('mark-applied').addEventListener('click', async () => {
  if (savingApplied || readingJob || operationInProgress || appliedSaved) return;
  savingApplied = true;
  feedback('');
  updatePrepareEnabled();
  try {
    if (!tab?.url || !/^https?:\/\//i.test(tab.url)) throw new Error('Open the job posting or its confirmation page first.');
    const current = await chrome.tabs.get(tab.id);
    if (current.url !== tab.url) throw new Error('This tab changed. Reopen the extension on the application page.');
    const body = {country_code: $('market').value, url: tab.url};
    if (!appliedReview) {
      const result = await tellWorker({type: 'appliedPreview', body});
      if (!result.job_id) {
        appliedReview = true;
        showDetails(result);
        feedback('Review the job details, then confirm to save it as applied.');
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
    window.clearTimeout(operationTimer);
    $('details-section').hidden = true;
    $('operation-section').hidden = true;
    $('read-details').hidden = true;
    $('capture-details').hidden = true;
    $('retry-button').hidden = true;
    $('pipeline-link').href = result.pipeline_url;
    $('pipeline-link').textContent = 'Open in My Jobs';
    $('pipeline-link').hidden = false;
    feedback(`${result.company} · ${result.title}: ${result.already_applied ? 'already marked applied' : 'saved as applied'}.${result.next_action_due_at ? ` Follow-up: ${result.next_action_due_at}.` : ''}`);
    await chrome.storage.local.set({market: body.country_code});
  } catch (error) {
    feedback(`${error.message} You can retry safely; an existing application will be reused.`);
  } finally {
    savingApplied = false;
    updatePrepareEnabled();
  }
});

$('prepare-button').addEventListener('click', startPreparation);
$('retry-button').addEventListener('click', async () => {
  $('retry-button').hidden = true;
  if (!previewResult) {
    retryAvailable = false;
    updatePrepareEnabled();
    await readJob();
    return;
  }
  void startPreparation();
});
$('confirm-no-agent').addEventListener('change', () => {
  $('resolve-button').disabled = !$('confirm-no-agent').checked;
});
$('resolve-button').addEventListener('click', async () => {
  if (!$('confirm-no-agent').checked) return;
  const saved = await chrome.storage.local.get(['lastOperationId']);
  try {
    const operation = await tellWorker({ type: 'resolveLaunch', operationId: saved.lastOperationId, body: { confirm_no_running_process: true } });
    $('confirm-no-agent').checked = false;
    drawOperation(operation);
    feedback('Previous launch resolved. Review the posting again before retrying.');
  } catch (error) { feedback(error.message); }
});
for (const field of ['company', 'title', 'location', 'description']) $(field).addEventListener('input', () => {
  updateReviewSummary();
  updatePrepareEnabled();
});
$('market').addEventListener('change', async () => {
  await chrome.storage.local.set({ market: $('market').value });
  $('details-section').hidden = true;
  $('capture-details').hidden = true;
  previewResult = null;
  appliedReview = false;
  appliedSaved = false;
  retryAvailable = false;
  $('retry-button').hidden = true;
  updatePrepareEnabled();
});
$('engine').addEventListener('change', updateBrowserMode);
$('browser-mode').addEventListener('change', () => {
  void chrome.storage.local.set({ browserMode: $('browser-mode').value });
  updateBrowserMode();
});
$('disconnect-button').addEventListener('click', async () => {
  await chrome.storage.local.remove(['token', 'pairingId', 'pipelineOrigin', 'lastOperationId', 'lastClientRequestId', 'lastSourceUrl']);
  window.location.reload();
});

for (const id of ['pipeline-link', 'settings-link']) $(id).addEventListener('click', async (event) => {
  event.preventDefault();
  try {
    await chrome.tabs.create({url: $(id).href, active: true});
    window.close();
  } catch (error) {
    feedback(`Could not open Job Search: ${error.message}`);
  }
});

void loadPopup();
