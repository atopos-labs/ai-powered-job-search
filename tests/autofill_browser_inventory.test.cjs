const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } = require('node:fs');
const { join } = require('node:path');
const { tmpdir } = require('node:os');
const { pathToFileURL } = require('node:url');
const test = require('node:test');

const chrome = [process.env.CHROME_BIN, join(process.env.ProgramFiles || '', 'Google/Chrome/Application/chrome.exe'),
  '/usr/bin/google-chrome', '/usr/bin/chromium'].find((path) => path && existsSync(path));
const script = readFileSync(join(__dirname, '../backend/services/autofill_browser_inventory.js'), 'utf8');

test('audits real Chrome controls and their committed values through a conditional change', { skip: !chrome }, () => {
  const workspace = mkdtempSync(join(tmpdir(), 'form-inventory-'));
  try {
    const fixture = join(workspace, 'form.html');
    writeFileSync(fixture, `<!doctype html><meta charset="utf-8">
      <form>
        <label>Full name <input id="name" value="Ada Lovelace" required></label>
        <label>Password <input type="password" value="do-not-export"></label>
        <label>Login code <input id="code" autocomplete="one-time-code" value="123456"></label>
        <input id="hidden" type="hidden" value="decoy">
        <input id="disabled" disabled><input id="readonly" readonly>
        <fieldset><legend>Eligible to work?</legend>
          <div role="group">
            <label><input type="radio" name="eligible" id="yes" checked>Yes</label>
            <label><input type="radio" name="eligible" id="no">No</label>
          </div>
        </fieldset>
        <label>Country<select id="country"><option>India</option><option disabled>Unavailable</option></select></label>
        <span id="degree-label">Degree</span><span id="hint">level</span>
        <input id="degree" role="combobox" value="BA" aria-expanded="true" aria-controls="degrees"
          aria-labelledby="degree-label hint" aria-invalid="true" aria-errormessage="degree-error">
        <div id="degrees" role="listbox">
          <div role="option" aria-selected="true">BTech</div>
          <div role="option" aria-disabled="true">Other</div>
        </div>
        <div id="degree-error">Choose an offered degree.</div>
        <div role="listbox" aria-label="Language" id="language"><div role="option" aria-selected="true">English</div></div>
        <div role="switch" aria-label="Open to relocation" aria-checked="false" id="relocation">Relocation</div>
        <label>Location<select id="location">
          ${Array.from({ length: 60 }, (_, index) => `<option>Location ${index}</option>`).join('')}
          <option selected>Selected location</option>
        </select></label>
        <label hidden id="conditional">Sponsor details <textarea></textarea></label>
        <div id="component"></div>
      </form>
      <iframe title="Additional profile questions"></iframe>
      <script>
        const frame = document.querySelector('iframe');
        frame.contentDocument.body.innerHTML = '<form id="secondary"><label>City <input id="frame-city"></label></form>';
        document.querySelector('#component').attachShadow({ mode: 'open' }).innerHTML =
          '<span id="label">City</span><input aria-labelledby="label">';
        const inventory = ${script};
        const initial = inventory();
        document.querySelector('#no').checked = true;
        document.querySelector('#conditional').hidden = false;
        const changed = inventory();
        document.body.insertAdjacentHTML('beforeend', '<pre id="audit"></pre>');
        document.querySelector('#audit').textContent = encodeURIComponent(JSON.stringify({ initial, changed }));
      </script>`);
    const result = spawnSync(chrome, ['--headless', '--disable-gpu', '--disable-background-networking',
      `--user-data-dir=${join(workspace, 'profile')}`, '--dump-dom', pathToFileURL(fixture).href],
    { encoding: 'utf8', timeout: 25000 });
    assert.equal(result.status, 0, result.error?.message || result.stderr);
    const payload = result.stdout.match(/<pre id="audit">([^<]+)<\/pre>/);
    assert.ok(payload, result.stdout);
    const { initial, changed } = JSON.parse(decodeURIComponent(payload[1]));
    const field = (id) => initial.find((item) => item.id === id);
    assert.deepEqual(field('name'), { kind: 'text', label: 'Full name', group: '', id: 'name', required: true, value: 'Ada Lovelace' });
    assert.deepEqual(initial.find((item) => item.kind === 'password'), { kind: 'password', label: 'Password', group: '', filled: true });
    assert.equal(field('code').filled, true);
    assert.equal(field('code').value, undefined);
    assert.equal(field('yes').group, 'Eligible to work?');
    assert.equal(field('yes').label, 'Yes');
    assert.equal(field('yes').checked, true);
    assert.deepEqual(field('country').options, ['India']);
    assert.deepEqual(field('country').selected, ['India']);
    assert.equal(field('degree').label, 'Degree level');
    assert.equal(field('degree').value, 'BA');
    assert.deepEqual(field('degree').selected, ['BTech']);
    assert.deepEqual(field('degree').options, ['BTech']);
    assert.equal(field('degree').error, 'Choose an offered degree.');
    assert.equal(initial.some((item) => item.id === 'degrees'), false);
    assert.deepEqual(field('language').selected, ['English']);
    assert.equal(field('relocation').checked, 'false');
    assert.equal(field('location').options.length, 50);
    assert.equal(field('location').optionCount, 61);
    assert.deepEqual(field('location').selected, ['Selected location']);
    assert.deepEqual(field('frame-city').frame, [{ index: 1, title: 'Additional profile questions' }]);
    assert.equal(field('frame-city').form, 'secondary');
    for (const id of ['hidden', 'disabled', 'readonly']) assert.equal(field(id), undefined);
    assert.ok(initial.some((item) => item.label === 'City'));
    assert.ok(!initial.some((item) => item.label === 'Sponsor details'));
    assert.ok(changed.some((item) => item.label === 'Sponsor details'));
    assert.equal(changed.find((item) => item.id === 'yes').checked, false);
    assert.equal(changed.find((item) => item.id === 'no').checked, true);
  } finally {
    rmSync(workspace, { recursive: true, force: true });
  }
});
