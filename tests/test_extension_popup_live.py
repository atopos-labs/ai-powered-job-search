"""Opt-in popup UI regression using Chrome DevTools and disposable Chrome API stubs."""

import http.server
import os
from pathlib import Path
import re
import shutil
import threading

import pytest

from backend.services import application_autofill as af
from test_chrome_devtools_live import MCPClient

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_DEVTOOLS_MCP_SMOKE") != "1",
    reason="Opt-in disposable browser UI test",
)
ROOT = Path(__file__).resolve().parents[1]
CHROME_STUB = r"""
const params = new URLSearchParams(location.search);
const fixtureTab = {id: 7, windowId: 3, url: 'https://jobs.example.test/role', title: 'Staff Software Engineer at Fixture'};
if (params.has('confirmation')) Object.assign(fixtureTab, {url: 'https://job-boards.greenhouse.io/fixture/jobs/123/confirmation', title: 'Thank you for applying'});
if (params.has('unsupported')) fixtureTab.url = 'chrome://settings';
globalThis.fixture = {messages: [], tabsQueried: 0, themeReads: [], stored: {token: 'disposable-token', privacyDisclosureVersion: 2}};
const darkWorkspaceColors = {'--app-canvas': '#141d2c', '--app-raised': '#1b273a',
  '--app-text': '#edf3ff', '--app-muted': '#b4c2d9', '--app-divider': '#3b4d69', '--app-input-line': '#7e94b5',
  '--app-primary': '#a8c6f7', '--app-on-primary': '#10203a', '--app-accent-wash': '#2a4163'};
window.close = () => { fixture.closed = true; };
if (params.has('privacy')) delete fixture.stored.privacyDisclosureVersion;
if (params.has('theme') || params.has('cached-theme')) {
  fixture.stored.pipelineOrigin = location.origin;
}
if (params.has('cached-theme')) {
  fixture.stored.workspaceAppearance = {origin: location.origin, scheme: 'dark', colors: {...darkWorkspaceColors, '--app-canvas': '#18191d'}};
}
if (params.has('unpaired')) delete fixture.stored.token;
if (params.has('codex')) Object.assign(fixture.stored, {engine: 'gemini', browserMode: 'current_tab'});
if (params.has('stale-codex')) Object.assign(fixture.stored, {engine: 'codex'});
if (params.has('other-job')) Object.assign(fixture.stored, {lastOperationId: 'old', lastSourceUrl: 'https://jobs.example.test/other'});
if (params.has('unknown')) Object.assign(fixture.stored, {lastOperationId: 'old', lastSourceUrl: fixtureTab.url});
if (params.has('status-offline')) Object.assign(fixture.stored, {lastOperationId: 'old', lastSourceUrl: fixtureTab.url});
if (params.has('refill-reopened')) Object.assign(fixture.stored, {lastOperationId: 'old', lastSourceUrl: fixtureTab.url});
if (params.has('preparation-receipt')) Object.assign(fixture.stored, {lastOperationId: 'fixture-operation', lastSourceUrl: fixtureTab.url});
fixture.failStatus = params.has('status-offline');
fixture.failContext = params.has('offline');
fixture.agentRunning = params.has('refill');
fixture.preparationState = 'INSPECTING';
globalThis.chrome = {
  scripting: {executeScript: async ({func, args, target}) => {
    if (args) {
      fixture.themeReads.push(target.tabId);
      const root = document.documentElement;
      root.dataset.jobSearchWorkspace = '';
      root.dataset.mantineColorScheme = 'dark';
      for (const [name, value] of Object.entries(darkWorkspaceColors)) root.style.setProperty(name, value);
      return [{result: func(...args)}];
    }
    const posting = document.createElement('main');
    posting.innerHTML = '<h1>Staff engineer at Fixture Systems</h1><p>Design reliable payment systems</p><form><p>private form text</p><input value="private value"></form><p contenteditable>private edit</p><p hidden>private hidden</p><p style="opacity:0">private opacity</p><p style="display:none">private display</p><p style="visibility:hidden">private visibility</p><iframe title="private iframe"></iframe>';
    document.body.prepend(posting);
    const original = posting.innerHTML;
    const observer = new MutationObserver(() => {});
    observer.observe(document.body, {childList: true, subtree: true});
    const result = func();
    fixture.captureMutatedPage = observer.takeRecords().length > 0 || posting.innerHTML !== original;
    observer.disconnect();
    posting.remove();
    return [{result}];
  }},
  storage: {local: {
    get: async () => ({...fixture.stored}),
    set: async (value) => Object.assign(fixture.stored, value),
    remove: async (keys) => keys.forEach((key) => delete fixture.stored[key]),
  }},
  tabs: {query: async ({url} = {}) => {
    if (url && params.has('theme')) return [{id: 8, url: 'http://127.0.0.1:1/'}, {id: 9, url: location.href}];
    if (url) return [];
    fixture.tabsQueried += 1;
    return [fixtureTab];
  }, get: async () => fixtureTab, create: async (options) => {
    if (fixture.failOpen) throw new Error('Browser refused the tab');
    fixture.openedTab = options;
  }},
  runtime: {sendMessage(message, callback) {
    fixture.messages.push(message);
    let result;
    if (message.type === 'context' && fixture.failContext) {
      callback({ok: false, error: 'Backend unavailable'});
      return;
    }
    if (message.type === 'beginConnection') {
      fixture.stored.pendingConnection = {};
      result = {approvalUrl: 'http://127.0.0.1:8050/extension/connect#aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'};
    }
    if (message.type === 'finishConnection') {
      if (fixture.approved) {
        delete fixture.stored.pendingConnection;
        fixture.stored.token = 'paired-fixture-token';
      }
      result = {status: fixture.approved ? 'approved' : 'pending'};
    }
    if (message.type === 'context') result = {
      default_country: 'UK', default_engine: params.has('codex') ? 'codex' : params.has('opencode') ? 'opencode' : 'gemini',
      browser_modes: ['managed', 'current_tab'],
      browser_mode_engines: {managed: ['gemini', 'codex', 'opencode'], current_tab: ['gemini', 'opencode']},
      resume_available: true, resume_filename: 'Resume.pdf', resume_confirmation_ref: 'fixture-hash',
    };
    if (message.type === 'preview') result = {
      company: 'Fixture Systems', title: 'Staff Software Engineer', location: 'London, UK',
      description: params.has('missing') ? '' : 'Build reliable distributed backend systems.',
      apply_url: fixtureTab.url, review_required: params.has('capture') && !message.body.captured_text,
    };
    if (message.type === 'start') result = {operation_id: 'fixture-operation'};
    if (message.type === 'appliedPreview') result = params.has('new-job') ? {
      company: 'Fixture Systems', title: 'Staff Software Engineer', location: 'London, UK',
      description: 'Build reliable distributed backend systems.', apply_url: fixtureTab.url,
    } : {job_id: 'fixture', company: 'Fixture Systems', title: 'Staff Software Engineer'};
    if (message.type === 'markApplied') {
      if (fixture.failApplied) { callback({ok: false, error: 'Backend unavailable'}); return; }
      result = {company: 'Fixture Systems', title: 'Staff Software Engineer', application_status: 'applied',
        next_action_due_at: '2026-10-29', pipeline_url: 'http://localhost:5173/?view=jobs&job_id=fixture'};
    }
    if (message.type === 'status' && fixture.failStatus) {
      callback({ok: false, status: 503, error: 'Backend unavailable'});
      return;
    }
    if (message.type === 'status') result = {
      operation_id: 'fixture-operation', state: 'LAUNCHED', warnings: [],
      pipeline_url: 'http://localhost:5173/?job_id=fixture', message: 'Long technical launch instructions',
    };
    if (message.type === 'status' && (params.has('refill') || params.has('refill-reopened'))) {
      result.available_action = params.has('submitted') ? 'track' : fixture.agentRunning ? 'check' : 'refill';
      result.message = fixture.agentRunning ? 'Close the agent’s terminal before filling this job again.' : '';
    }
    if (message.type === 'status' && params.has('preparation-receipt')) {
      result.available_action = 'check';
      result.preparation_state = fixture.preparationState;
      if (fixture.preparationState !== 'INSPECTING') {
        result.review_counts = {discovered: 5, verified: 3, unresolved: 2};
      }
    }
    if (message.type === 'status' && params.has('unknown')) result = {
      operation_id: 'fixture-operation', state: 'OUTCOME_UNKNOWN', warnings: [], message: 'Check for an existing agent first.',
    };
    if (message.type === 'resolveLaunch') result = {
      operation_id: 'fixture-operation', state: 'FAILED', available_action: 'retry', warnings: [], message: 'Launch resolved.',
    };
    if (message.type === 'cancel') result = {
      operation_id: 'fixture-operation', state: 'CANCELLED', warnings: [], message: 'Review the job again.',
    };
    callback({ok: true, result: result || {}});
  }},
};
"""


def test_compact_popup_review_resume_and_agent_choices(tmp_path):
    cli, _version = af._find_devtools_mcp_cli()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            name = self.path.split('?')[0].rsplit('/', 1)[-1]
            if name == 'fixture.js':
                body, content_type = CHROME_STUB, 'text/javascript'
            elif self.path == '/icons/compass-48.png':
                image = (ROOT / 'extension' / 'icons' / 'compass-48.png').read_bytes()
                self.send_response(200)
                self.send_header('Content-Type', 'image/png')
                self.end_headers()
                self.wfile.write(image)
                return
            elif name in {'popup.html', 'popup.js', 'popup.css'}:
                body = (ROOT / 'extension' / name).read_text(encoding='utf-8')
                content_type = {'html': 'text/html', 'js': 'text/javascript', 'css': 'text/css'}[name.rsplit('.', 1)[-1]]
                if name == 'popup.html':
                    body = body.replace('</head>', '<script src="fixture.js"></script></head>')
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Type', content_type + '; charset=utf-8')
            self.end_headers()
            self.wfile.write(body.encode('utf-8'))

        def log_message(self, *_args):
            pass

    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    client = None
    try:
        args = [arg for arg in af.DEVTOOLS_MCP_COMMON_ARGS if arg != '--no-category-emulation']
        if os.environ.get('EXTENSION_POPUP_SCREENSHOTS'):
            folder = Path(os.environ['EXTENSION_POPUP_SCREENSHOTS'])
            folder.mkdir(parents=True, exist_ok=True)
            args.extend(['--workspace', str(folder)])
        client = MCPClient([shutil.which('node'), str(cli), *args, '--headless', '--userDataDir', str(tmp_path / 'chrome')])
        schemas = {tool['name']: tool['inputSchema'] for tool in client.request('tools/list', {})['tools']}
        listing = client.tool('list_pages')
        page = int(re.search(r'^\s*(\d+):', listing, re.MULTILINE)[1])

        def tool(name, **arguments):
            if 'pageId' in schemas[name].get('properties', {}):
                arguments['pageId'] = page
            return client.tool(name, **arguments)

        def evaluate(code):
            return tool('evaluate_script', function='async () => { ' + code + ' }')

        def check(expression):
            result = evaluate('return Boolean(' + expression + ');')
            assert re.search(r'```json\s*true\s*```', result), (expression, result)

        def open_popup(query=''):
            tool('navigate_page', url=f'http://127.0.0.1:{server.server_port}/popup.html{query}')
            result = evaluate("for(let i=0;i<100;i++){ if(document.querySelector('#connection-indicator').textContent !== 'Checking…') return true; await new Promise(r=>setTimeout(r,20)); } return false;")
            assert 'true' in result, result

        def read_job():
            evaluate("document.querySelector('#read-details').click(); for(let i=0;i<100;i++){ if(!document.querySelector('#details-section').hidden) return true; await new Promise(r=>setTimeout(r,20)); } return false;")

        def settle_motion():
            evaluate("await Promise.all(document.getAnimations().filter(a => a.effect.getComputedTiming().iterations !== Infinity).map(a => a.finished.catch(() => {}))); return true;")

        def screenshot(name):
            if not os.environ.get('EXTENSION_POPUP_SCREENSHOTS'):
                return
            folder = Path(os.environ['EXTENSION_POPUP_SCREENSHOTS'])
            folder.mkdir(parents=True, exist_ok=True)
            settle_motion()
            snapshot = tool('take_snapshot')
            main = re.search(r'uid=([\w.-]+)\s+main\b', snapshot)
            arguments = {'filePath': str(folder / name)}
            if main:
                arguments['uid'] = main[1]
            tool('take_screenshot', **arguments)

        tool('resize_page', width=380, height=600)
        tool('emulate', colorScheme='dark', viewport='380x600x1')
        open_popup('?privacy=1')
        check("!document.querySelector('#privacy-section').hidden && fixture.tabsQueried === 0 && !fixture.messages.length")
        screenshot('popup-privacy.png')
        evaluate("document.querySelector('#accept-privacy').click();")
        check("document.querySelector('#privacy-section').hidden && fixture.tabsQueried === 1 && fixture.stored.privacyDisclosureVersion === 2")
        tool('emulate', colorScheme='light', viewport='380x600x1')
        open_popup('?theme=1')
        check("fixture.themeReads.join(',') === '9' && document.documentElement.dataset.workspaceScheme === 'dark' && getComputedStyle(document.documentElement).getPropertyValue('--canvas').trim() === '#141d2c' && getComputedStyle(document.querySelector('#market')).color === 'rgb(237, 243, 255)'")
        screenshot('popup-workspace-theme.png')
        open_popup('?cached-theme=1')
        check("fixture.themeReads.length === 0 && getComputedStyle(document.documentElement).getPropertyValue('--canvas').trim() === '#18191d'")
        tool('emulate', colorScheme='dark', viewport='380x600x1')
        open_popup()
        check("!document.querySelector('#options-panel').open && document.querySelector('#browser-mode').value === 'current_tab' && !document.querySelector('#attach-resume').checked")
        screenshot('popup-start.png')
        read_job()
        check("fixture.messages.filter(m=>m.type==='start').length === 0 && !document.querySelector('#job-editor').open && !document.querySelector('#prepare-button').disabled && document.querySelector('#read-details').hidden")
        check("document.activeElement.id === 'review-heading' && !document.querySelector('#resume-option').hidden")
        screenshot('popup-review.png')
        tool('emulate', colorScheme='light', viewport='380x600x1')
        screenshot('popup-review-light.png')
        evaluate("document.querySelector('#options-panel').open = true;")
        check("""(() => {
            const provider = document.querySelector('#engine');
            const context = document.createElement('canvas').getContext('2d');
            const style = getComputedStyle(provider);
            context.font = style.font;
            return provider.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight) - 16
                >= context.measureText(provider.selectedOptions[0].text).width;
        })()""")
        screenshot('popup-options.png')
        evaluate("document.querySelector('#options-panel').open = false;")
        settle_motion()
        check("document.querySelector('#review-title').textContent === 'Staff Software Engineer'")
        dimensions = evaluate("return {width: document.body.scrollWidth, height: document.querySelector('main').getBoundingClientRect().height};")
        assert re.search(r'"width":\s*380\b', dimensions), dimensions
        check("document.querySelector('main').getBoundingClientRect().height < 600")
        evaluate("document.querySelector('#prepare-button').click();")
        check("fixture.messages.find(m=>m.type==='start').body.metadata_reviewed === true && fixture.messages.find(m=>m.type==='start').body.attach_resume_confirmed === false && fixture.messages.find(m=>m.type==='start').body.chrome_tab_id === 7")

        open_popup()
        read_job()
        evaluate("document.querySelector('#attach-resume').click(); document.querySelector('#prepare-button').click();")
        check("fixture.messages.find(m=>m.type==='start').body.attach_resume_confirmed === true && fixture.messages.find(m=>m.type==='start').body.resume_confirmation_ref === 'fixture-hash'")

        open_popup('?missing=1')
        read_job()
        check("document.querySelector('#job-editor').open && document.querySelector('#prepare-button').disabled")
        evaluate("document.querySelector('#description').value = 'Corrected job description'; document.querySelector('#description').dispatchEvent(new Event('input')); ")
        check("!document.querySelector('#prepare-button').disabled")
        evaluate("document.querySelector('#cancel-review').click();")
        check("document.querySelector('#details-section').hidden && document.activeElement.id === 'read-details'")

        open_popup('?capture=1')
        read_job()
        evaluate("document.querySelector('#capture-details').click();")
        check("fixture.messages.find(m=>m.type==='preview' && m.body.captured_text).body.captured_text === 'Staff engineer at Fixture Systems\\nDesign reliable payment systems' && !fixture.captureMutatedPage")

        open_popup('?codex=1')
        check("document.querySelector('#engine').value === 'codex' && document.querySelector('#browser-mode').value === 'managed' && document.querySelector('#options-summary').textContent.includes('New window')")
        open_popup('?stale-codex=1')
        check("document.querySelector('#engine').value === 'gemini' && document.querySelector('#browser-mode').value === 'current_tab'")
        open_popup('?opencode=1')
        check("document.querySelector('#engine').value === 'opencode' && document.querySelector('#browser-mode').value === 'current_tab' && document.querySelector('#options-summary').textContent.includes('This tab')")
        read_job()
        evaluate("document.querySelector('#prepare-button').click();")
        check("fixture.messages.some(m => m.type === 'start' && m.body.engine === 'opencode' && m.body.browser_mode === 'current_tab' && m.body.chrome_tab_id === fixtureTab.id)")
        open_popup('?opencode=1&refill=1')
        read_job()
        evaluate("document.querySelector('#attach-resume').click(); document.querySelector('#prepare-button').click();")
        check("!document.querySelector('#check-status').hidden && document.querySelector('#retry-button').hidden")
        evaluate("fixture.agentRunning = false; document.querySelector('#check-status').click();")
        check("document.querySelector('#check-status').hidden && !document.querySelector('#retry-button').hidden && document.querySelector('#retry-button').textContent === 'Fill again'")
        evaluate("document.querySelector('#retry-button').click();")
        check("!document.querySelector('#details-section').hidden && !document.querySelector('#prepare-button').hidden && !document.querySelector('#prepare-button').disabled && !document.querySelector('#attach-resume').checked && fixture.messages.filter(m => m.type === 'start').length === 1")
        evaluate("document.querySelector('#prepare-button').click();")
        check("fixture.messages.filter(m => m.type === 'start').length === 2 && new Set(fixture.messages.filter(m => m.type === 'start').map(m => m.body.client_request_id)).size === 2 && fixture.messages.filter(m => m.type === 'start')[1].body.attach_resume_confirmed === false")
        open_popup('?refill-reopened=1')
        check("!document.querySelector('#retry-button').hidden && document.querySelector('#retry-button').textContent === 'Fill again'")
        evaluate("document.querySelector('#back-from-fill').click();")
        check("fixture.messages.some(m => m.type === 'cancel' && m.operationId === 'fixture-operation') && !document.querySelector('#details-section').hidden && document.querySelector('#back-from-fill').hidden && !document.querySelector('#attach-resume').checked")
        open_popup('?refill-reopened=1&submitted=1')
        check("document.querySelector('#retry-button').hidden && document.querySelector('#mark-applied').disabled && !document.querySelector('#pipeline-link').hidden")
        open_popup('?preparation-receipt=1')
        check("document.querySelector('#operation-heading').textContent === 'Agent launched' && !document.querySelector('#back-from-fill').disabled")
        evaluate("fixture.preparationState = 'NEEDS_USER';")
        check("await new Promise(resolve => setTimeout(() => resolve(document.querySelector('#operation-heading').textContent === 'Action needed' && document.querySelector('#operation-message').textContent.includes('3 verified · 2 unresolved')), 2300))")
        evaluate("fixture.preparationState = 'READY_FOR_REVIEW';")
        check("await new Promise(resolve => setTimeout(() => resolve(document.querySelector('#operation-heading').textContent === 'Ready for review' && document.querySelector('#operation-message').textContent.includes('submit yourself') && document.querySelector('#operation-message').textContent.includes('3 verified · 2 unresolved')), 2300))")
        check("!document.querySelector('#back-from-fill').hidden && !document.querySelector('#back-from-fill').disabled && !document.querySelector('#mark-applied').disabled && !fixture.messages.some(m => m.type === 'markApplied')")
        open_popup('?other-job=1')
        check("!fixture.messages.some(m=>m.type==='status') && !document.querySelector('#read-details').disabled")
        open_popup('?status-offline=1')
        check("!document.querySelector('#check-status').hidden && document.querySelector('#mark-applied').disabled && document.querySelector('#read-details').hidden")
        screenshot('popup-launch-recovery.png')
        evaluate("fixture.failStatus = false; document.querySelector('#check-status').click();")
        check("document.querySelector('#check-status').hidden && document.querySelector('#operation-heading').textContent === 'Agent launched' && document.querySelector('#read-details').hidden")
        open_popup('?unknown=1')
        check("document.querySelector('#read-details').hidden && document.querySelector('#resolve-button').disabled && !fixture.messages.some(m=>m.type==='start')")
        evaluate("document.querySelector('#confirm-no-agent').click(); document.querySelector('#resolve-button').click();")
        check("fixture.messages.find(m=>m.type==='resolveLaunch').body.confirm_no_running_process === true && !document.querySelector('#retry-button').hidden && document.querySelector('#read-details').hidden")

        open_popup('?confirmation=1')
        check("!fixture.messages.some(m=>m.type==='markApplied') && !document.querySelector('#mark-applied').disabled")
        evaluate("document.querySelector('#mark-applied').click(); document.querySelector('#mark-applied').click();")
        check("fixture.messages.filter(m=>m.type==='markApplied').length === 1 && fixture.messages.find(m=>m.type==='markApplied').body.confirmed_submission === true && !fixture.messages.some(m=>m.type==='start')")
        check("document.querySelector('#mark-applied').textContent === 'Applied ✓' && document.querySelector('#mark-applied').disabled && document.querySelector('#feedback').textContent.includes('2026-10-29') && document.querySelector('#pipeline-link').textContent === 'Open in My jobs' && document.querySelector('#read-details').hidden")
        screenshot('popup-applied.png')
        evaluate("fixture.failOpen = true; document.querySelector('#pipeline-link').click();")
        check("!fixture.closed && !fixture.openedTab && document.querySelector('#feedback').textContent.includes('Browser refused the tab')")
        evaluate("fixture.failOpen = false; document.querySelector('#pipeline-link').click();")
        check("fixture.openedTab.url === 'http://localhost:5173/?view=jobs&job_id=fixture' && fixture.openedTab.active === true && fixture.closed === true && location.pathname.endsWith('/popup.html')")

        open_popup('?new-job=1')
        evaluate("document.querySelector('#mark-applied').click();")
        check("!fixture.messages.some(m=>m.type==='markApplied') && !document.querySelector('#details-section').hidden && document.querySelector('#prepare-button').hidden && document.querySelector('#mark-applied').textContent === 'Confirm & mark as applied'")
        evaluate("document.querySelector('#mark-applied').click();")
        check("fixture.messages.find(m=>m.type==='markApplied').body.company === 'Fixture Systems' && fixture.messages.find(m=>m.type==='markApplied').body.reviewed_apply_url === 'https://jobs.example.test/role' && !fixture.messages.some(m=>m.type==='start')")

        open_popup('?confirmation=1')
        evaluate("fixture.failApplied = true; document.querySelector('#mark-applied').click();")
        check("!document.querySelector('#mark-applied').disabled && document.querySelector('#feedback').textContent.includes('Backend unavailable') && document.querySelector('#pipeline-link').hidden")
        evaluate("fixture.failApplied = false; document.querySelector('#mark-applied').click();")
        check("document.querySelector('#mark-applied').textContent === 'Applied ✓'")

        tool('emulate', prefersReducedMotion='reduce', colorScheme='dark', viewport='380x600x1')
        open_popup()
        check("getComputedStyle(document.querySelector('main')).animationName === 'none' && getComputedStyle(document.querySelector('#mark-applied')).transitionDuration === '0s'")
        read_job()
        evaluate("document.querySelector('#options-panel').open = true;")
        check("getComputedStyle(document.querySelector('#details-section')).animationName === 'none' && document.querySelector('#options-panel .option-grid').getBoundingClientRect().height > 0 && !document.querySelector('#prepare-button').disabled")
        evaluate("document.querySelector('#mark-applied').click();")
        check("document.querySelector('#mark-applied').textContent === 'Applied ✓'")
        open_popup('?unpaired=1')
        check("!document.querySelector('#connection-section').hidden && document.querySelector('#prepare-section').hidden && !document.querySelector('.disclosure').open")
        screenshot('popup-connect.png')
        evaluate("document.querySelector('#connect-button').click();")
        check("fixture.openedTab.url.startsWith('http://127.0.0.1:8050/extension/connect#') && fixture.closed === true && !document.querySelector('#pairing-code')")
        evaluate("document.querySelector('#reconnect-button').click();")
        check("document.querySelector('#connection-indicator').textContent === 'Awaiting approval' && document.querySelector('#prepare-section').hidden")
        evaluate("fixture.approved = true; document.querySelector('#reconnect-button').click();")
        check("fixture.messages.some(m=>m.type==='finishConnection') && !document.querySelector('#prepare-section').hidden")

        open_popup('?offline=1')
        check("!document.querySelector('#reconnect-button').hidden && document.querySelector('#connect-button').hidden")
        evaluate("fixture.failContext = false; document.querySelector('#reconnect-button').click();")
        check("!document.querySelector('#prepare-section').hidden && document.querySelector('#connection-section').hidden")

        open_popup('?unsupported=1')
        check("!document.querySelector('#unsupported-section').hidden && document.querySelector('#prepare-section').hidden && !fixture.messages.some(m=>m.type==='preview')")
        screenshot('popup-unsupported.png')

        tool('emulate', colorScheme='dark', viewport='150x600x2')
        open_popup('?unpaired=1')
        narrow_layout = evaluate("""
            const box = selector => document.querySelector(selector).getBoundingClientRect();
            const title = box('.brand h1');
            const status = box('#connection-indicator');
            const connect = box('#connect-button');
            return document.body.clientWidth === 380
                && box('main').width <= innerWidth
                && title.right <= innerWidth
                && status.top >= title.bottom
                && status.right <= innerWidth
                && connect.right <= innerWidth && connect.bottom < innerHeight;
        """)
        assert re.search(r"```json\s*true\s*```", narrow_layout), narrow_layout
        screenshot('popup-narrow.png')

        if os.environ.get('EXTENSION_POPUP_SCREENSHOTS'):
            tool('emulate', colorScheme='light', viewport='1280x800x1')
            open_popup()
            read_job()
            evaluate("""
                document.body.style.cssText = 'width:auto; min-height:100vh; display:grid; grid-template-columns:minmax(0,1fr) 380px; font-family:inherit;';
                const posting = document.createElement('article');
                posting.style.cssText = 'padding:96px 72px; background:#fff; border-right:1px solid #cdcdca;';
                posting.innerHTML = '<p>Fixture Systems · Careers</p><h1 style="font-size:36px;margin:16px 0 8px">Staff Software Engineer</h1><p>London, UK</p><h2 style="margin-top:32px">About the role</h2><p style="margin-top:6px">Build reliable distributed backend systems.</p>';
                document.body.prepend(posting);
            """)
            settle_motion()
            path = Path(os.environ['EXTENSION_POPUP_SCREENSHOTS']) / 'store-review.png'
            tool('take_screenshot', filePath=str(path))
    finally:
        if client:
            client.close()
        server.shutdown()
        server.server_close()
