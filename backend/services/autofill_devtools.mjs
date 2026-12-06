// Application-only stdio adapter. Chrome and its snapshot UIDs stay owned by
// one upstream DevTools process for the entire interactive CLI session.
import { execFile, spawn } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { createInterface } from 'node:readline';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import { createAutofillActionGuard, matchingApplicationPages } from './autofill_action_guard.mjs';

const [cli, receipt, resume, targetFlag, ...chromeArgs] = process.argv.slice(2);
if (!targetFlag?.startsWith('--application-url=')) throw new Error('Missing application URL');
const targetUrl = new URL(targetFlag.slice('--application-url='.length));
if (!['http:', 'https:'].includes(targetUrl.protocol)) throw new Error('Invalid application URL');
const sourceFlag = '--candidate-context=';
const sourceArgs = chromeArgs[0]?.startsWith(sourceFlag) ? JSON.parse(chromeArgs.shift().slice(sourceFlag.length)) : null;
const contextReader = fileURLToPath(new URL('./autofill_context.py', import.meta.url));
const runReader = promisify(execFile);
const currentTab = chromeArgs.includes('--autoConnect');
const inventory = readFileSync(new URL('./autofill_browser_inventory.js', import.meta.url), 'utf8');
const allowed = new Set(['list_pages', 'select_page', 'take_snapshot', 'click', 'fill', 'fill_form']);
if (!currentTab) allowed.add('navigate_page');
if (resume) allowed.add('upload_file');
const reportName = 'report_application_review';
const inspectName = 'inspect_application_fields';
const contextName = 'read_application_context';
const sources = ['profile', 'preferences', 'answers'];
const contextSchema = {name: contextName, description: 'Read candidate evidence for this application. Profile includes private contact details. Answers are scoped to this role and country.',
  inputSchema: {type: 'object', required: ['source'], additionalProperties: false, properties: {source: {type: 'string', enum: sources}}}};
const counts = ['discovered', 'verified', 'unresolved'];
const reportSchema = {
  name: reportName, description: 'Record a review handoff or a blocking manual step. Counts only.',
  inputSchema: {type: 'object', additionalProperties: false, required: ['state', ...counts], properties: {
    state: {type: 'string', enum: ['READY_FOR_REVIEW', 'NEEDS_USER']},
    ...Object.fromEntries(counts.map(key => [key, {type: 'integer', minimum: 0, maximum: 10000}]))
  }}
};
const guard = createAutofillActionGuard();
const child = spawn(process.execPath, [cli, ...chromeArgs], {stdio: ['pipe', 'pipe', 'inherit'], windowsHide: true});
const pending = new Map();
let selectedPage;
let targetPages = [];
let inspected = false;
let handedOff = false;
try {
  handedOff = JSON.parse(readFileSync(receipt, 'utf8')).state === 'READY_FOR_REVIEW';
} catch (error) {
  if (error.code !== 'ENOENT') throw new Error('Invalid application review receipt.');
}
let pageSchema;
let verboseSnapshots = false;
const send = message => process.stdout.write(JSON.stringify(message) + '\n');
const toolText = (text, isError = false) => ({content: [{type: 'text', text}], isError});
function matchesTarget(url) {
  try { return new URL(url).href === targetUrl.href; } catch { return false; }
}

function handoff(args) {
  if (handedOff) return toolText('Review already handed to the candidate.', true);
  const {state, discovered, verified, unresolved} = args;
  if (!reportSchema.inputSchema.properties.state.enum.includes(state) ||
      Object.keys(args).some(key => !reportSchema.inputSchema.required.includes(key)) ||
      counts.some(key => !Number.isInteger(args[key]) || args[key] < 0 || args[key] > 10000) ||
      discovered !== verified + unresolved || (state === 'READY_FOR_REVIEW' && (!inspected || !discovered))) {
    return toolText('Review requires a fresh field inspection and reconciled question counts. Use NEEDS_USER for a blocker.', true);
  }
  mkdirSync(dirname(receipt), {recursive: true});
  const temp = receipt + '.' + randomUUID() + '.tmp';
  writeFileSync(temp, JSON.stringify({state, discovered, verified, unresolved, updated_at: new Date().toISOString()}));
  renameSync(temp, receipt);
  handedOff = state === 'READY_FOR_REVIEW';
  return toolText('Handoff recorded. Leave the browser open for the candidate.');
}

async function prepareCall(message, context) {
  const {name, arguments: args = {}} = message.params;
  const page = args.pageId ?? selectedPage;
  Object.assign(context, {name, page});
  if (name === reportName) return handoff(args);
  if (name === contextName) {
    if (!sourceArgs || !sources.includes(args.source) || Object.keys(args).length !== 1) return toolText('Choose an available candidate source.', true);
    const [python, ...scope] = sourceArgs;
    const { stdout } = await runReader(python, [contextReader, ...scope, args.source], {windowsHide: true, encoding: 'utf8', maxBuffer: 4 * 1024 * 1024});
    return toolText(stdout.trim());
  }
  if (name === 'select_page' && currentTab && (selectedPage !== undefined
      ? args.pageId !== selectedPage : targetPages.length !== 1 || args.pageId !== targetPages[0])) {
    return toolText('Select the uniquely matching application tab from list_pages.', true);
  }
  if (!['select_page', 'list_pages'].includes(name) && (selectedPage === undefined || page !== selectedPage)) {
    return toolText('Select and verify the application page first.', true);
  }
  if (name === inspectName) {
    if (!pageSchema || Object.keys(args).some(key => key !== 'pageId') ||
        (args.pageId !== undefined && !pageSchema.pageId)) return toolText('Use the advertised inspection schema.', true);
    message.params = {name: 'evaluate_script', arguments: {...args, function: inventory}};
    return;
  }
  if (!allowed.has(name)) return toolText('Tool unavailable for application preparation.', true);
  if (handedOff && !['list_pages', 'take_snapshot'].includes(name)) return toolText('Form handed to the candidate for manual review.', true);
  if (name === 'take_snapshot') {
    if (args.filePath !== undefined) return toolText('Use the in-session form snapshot.', true);
    if (verboseSnapshots) message.params.arguments = {...args, verbose: true};
  }
  if (name === 'navigate_page' && ((args.type !== undefined && args.type !== 'url') || !matchesTarget(args.url) ||
      Object.keys(args).some(key => !['type','url','pageId','timeout'].includes(key)))) {
    return toolText('Use the exact application URL supplied at launch.', true);
  }
  if (name === 'upload_file') {
    const paths = args.filePaths ?? [args.filePath];
    if (!Array.isArray(paths) || paths.length !== 1 || typeof paths[0] !== 'string' ||
        resolve(paths[0]) !== resolve(resume) || (args.filePath && args.filePaths)) {
      return toolText('Only the selected resume can be uploaded.', true);
    }
  }
  const reason = guard.refusalReason(page, name, args);
  if (reason) return toolText(reason, true);
  if (['select_page', 'navigate_page', 'click', 'fill', 'fill_form', 'upload_file'].includes(name)) {
    inspected = false;
    guard.clearSnapshot(page);
  }
}

function finishResponse(message, context) {
  const result = message.result;
  if (!result || result.isError) return;
  if (context.method === 'tools/list' && Array.isArray(result.tools)) {
    const evaluate = result.tools.find(item => item.name === 'evaluate_script');
    verboseSnapshots = !!result.tools.find(item => item.name === 'take_snapshot')?.inputSchema?.properties?.verbose;
    result.tools = result.tools.filter(item => allowed.has(item.name));
    if (evaluate) {
      const original = evaluate.inputSchema;
      pageSchema = original.properties?.pageId ? {pageId: original.properties.pageId} : {};
      result.tools.push({name: inspectName, description: 'Inspect visible application controls, question groups, selections and validation. Use current snapshot UIDs for edits.',
        inputSchema: {type: 'object', properties: pageSchema, additionalProperties: false,
          required: (original.required ?? []).filter(key => key === 'pageId')}});
    }
    result.tools.push(reportSchema);
    if (sourceArgs) result.tools.push(contextSchema);
  } else if (context.name === 'list_pages' && currentTab) {
    targetPages = matchingApplicationPages(result, targetUrl.href);
  } else if (context.name === 'select_page') selectedPage = context.page;
  else if (context.name === 'take_snapshot') {
    guard.observeSnapshot(context.page, result);
  } else if (context.name === inspectName) inspected = true;
}

// Serialize tool calls so snapshots, selected-page changes and actions cannot race.
// Other JSON-RPC traffic (including cancellation and upstream requests) passes through.
let queue = Promise.resolve();
async function request(message) {
  try {
    const context = {method: message.method};
    if (message.method === 'tools/call') {
      const local = await prepareCall(message, context);
      if (local) { send({jsonrpc:'2.0', id:message.id, result:local}); return; }
    }
    await new Promise(done => {
      context.done = done;
      pending.set(message.id, context);
      child.stdin.write(JSON.stringify(message) + '\n');
    });
  } catch {
    send({jsonrpc:'2.0', id:message.id, error:{code:-32603, message:'Application tool failed. Check the configured local source and retry.'}});
  }
}
const input = createInterface({input: process.stdin, crlfDelay: Infinity});
input.on('line', line => {
  let message;
  try { message = JSON.parse(line); } catch { return; }
  if (message.id !== undefined && message.method) {
    if (message.method === 'tools/call') queue = queue.then(() => request(message));
    else void request(message);
  } else child.stdin.write(line + '\n');
});
createInterface({input: child.stdout, crlfDelay: Infinity}).on('line', line => {
  let message;
  try { message = JSON.parse(line); } catch { return; }
  const context = !message.method && pending.get(message.id);
  if (context) {
    pending.delete(message.id);
    finishResponse(message, context);
  }
  send(message);
  if (context) context.done();
});
input.on('close', () => child.stdin.end());
child.stdin.on('error', () => child.kill());
child.on('error', () => process.exit(1));
child.on('exit', code => process.exit(code ?? 1));
