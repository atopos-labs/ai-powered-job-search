# Job Search

A single-user, local-first job search and application tracker. Import roles from a
link, pasted posting or CSV; deduplicate and save jobs; track application stages,
interviews, contacts and follow-ups. Use an installed Gemini, Codex or OpenCode CLI to analyze
postings collected from employer feeds. Optionally use browser discovery to find more
postings beyond those feeds. Application preparation
retains posting evidence and stops for human review before submission.

**Try the demo on Windows.** Run the x64 testing installer, open **Job Search**
from the Start menu, then click **Try Demo**. The installer includes Python,
Node.js, and the built app. The demo opens in your browser with five fictional
employers and needs no resume, API key, or AI account. [Windows setup](#install-and-run)

![Fictional demo follow-up workspace](docs/demo.png)

**Maintenance status.** Development is winding down. This release is provided as-is,
with no commitment to ongoing updates as employer sites and provider CLIs change.

## What changed

This history covers the local-first app through **6 December 2026**. The
current Companion version is **0.9.2**.

| Date | Change | What you can do |
| --- | --- | --- |
| 6 Dec 2026 | Companion 0.9.2 | Recognize the same monochrome icon in the app, Chrome toolbar, and Windows launcher. |
| 6 Dec 2026 | Companion 0.9.1 | Use the same badge, colors, and provider names in both interfaces. Disconnect directly from Companion to revoke that browser’s pairing. |
| 6 Dec 2026 | Companion 0.9.0 | Review the data-use notice before connecting. A compatible Windows build can link to Companion’s Chrome Web Store listing once it has been approved. |
| 6 Dec 2026 | Application autofill and Companion 0.8.7 | Fill differently worded and conditional questions from saved candidate data. See verified and unresolved counts, review the form in Chrome, and submit it yourself. |
| 29 Nov 2026 | Job Search Companion 0.8.6 | Download the updated extension package. [Installation and updates](#chrome-extension) |
| 29 Nov 2026 | Job Search Companion 0.8.5 | Select **Back** in Companion to stop the fill and review the job again. [Installation and updates](#chrome-extension) |
| 29 Nov 2026 | Job Search Companion 0.8.4 | Use **Fill again** to retry preparation for the same saved job after closing its agent. [Installation and updates](#chrome-extension) |
| 29 Nov 2026 | Job Search Companion 0.8.3 | Select **This tab** with OpenCode to fill the application in the Chrome tab you already have open. [Installation and updates](#chrome-extension) |
| 29 Nov 2026 | Job Search Companion 0.8.2 | Use the Newsprint palette in the Chrome popup in light or dark mode. [Installation and updates](#chrome-extension) |
| 29 Nov 2026 | Job Search Companion 0.8.1 | Use a compact popup that fits the browser toolbar at narrow widths and high zoom. [Installation and updates](#chrome-extension) |
| 29 Nov 2026 | Job Search Companion 0.8.0 | Select Connect in Chrome and approve access in Job Search. [Installation and updates](#chrome-extension) |
| 29 Nov 2026 | Job Search Companion 0.7.0 | Use the redesigned Chrome popup to review a posting, prepare an application, and record a submission. [Installation and updates](#chrome-extension) |
| 29 Nov 2026 | OpenCode and discovery reliability | Select OpenCode for any of the five AI tasks. OpenCode and Codex browse with Chrome DevTools. UK search shows OpenCode analysis progress and counts saved postings separately from eligible roles. [Provider choices](#discovery-preparation-and-privacy) |
| 27 Nov 2026 | Job Search Prep 0.6.0 | Download the extension from Settings, review a posting in Chrome, opt in to resume attachment, and recover an interrupted preparation. [Installation and updates](#chrome-extension) |
| 27 Nov 2026 | AI providers and models | Choose a provider separately for posting analysis, additional web discovery, saved link checks, repost matching, and application preparation. Pick one model per provider or enter a custom model ID. [Provider choices](#discovery-preparation-and-privacy) |
| 27 Nov 2026 | Workspace redesign | Use **Today** for follow-ups, **Find jobs → Search** to start a run, **History** to revisit results, and **My jobs** for saved roles. Press **Ctrl+K** to search the workspace. The run timeline shows progress and incomplete stages. [Search progress](#search-progress) |
| 27 Nov 2026 | Private folder layout | Find your profile in `workspace/config/`, search results in `workspace/jobs/`, run history in `workspace/searches/`, and application state in `workspace/applications/`. Startup migrates supported older layouts with a verified backup. [Folder guide](docs/FOLDER_STRUCTURE.md) |
| 15 Nov 2026 | First local-first release | Start with a blank profile, set your own search preferences and work authorization, or explore a separate fictional demo. The Windows launchers create the workspace on first run. [Install and run](#install-and-run) · [Demo](#fictional-offline-demo) |

## Install and run

### Windows installer

1. Run the local `Job-Search-Setup-<version>-x64.exe` testing build on Windows 11
   x64 or Windows 10 22H2 x64.
2. Open **Job Search** from the Start menu. Choose **Try Demo** or **Open Workspace**.
   Keep the launcher window open while using the app. Closing it stops the workspace.
3. For optional application autofill, click **Set up autofill** in your personal workspace.
   Follow the steps to pair Chrome Companion, sign in to a provider, and fill out your profile.
   After installing a new provider CLI, save any settings changes and restart Job Search
   so the launcher can pick up its executable.
   Review the answers and submit each application on the employer’s site.

The installer works per Windows user. Workspace files live under
`%LOCALAPPDATA%\Job Search` and stay there when you uninstall. The testing build
opens a separate workspace from a source checkout. If you already run the app
from source, stop it before opening the installed copy so it can use the same ports.

### Run from source

Windows is the supported desktop environment. Use Python 3.11–3.14, Node.js
20.19+ or 22.12+, and npm 10+. The browser interface and Python services are
portable, but browser preparation and process ownership have Windows-specific code.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.lock.txt
cd frontend
npm ci
npm run build
cd ..
.\.venv\Scripts\python.exe -m scripts.launcher
```

Open [the local app](http://127.0.0.1:8050). It binds to loopback. The first launch
creates blank valid settings and offers search setup. Residence, target markets,
roles, seniority, work mode, relocation and country-specific authorization are
explicit preferences. Blank answers remain unknown. Choose **Browse now** to
start without identity, contact details, a resume or AI credentials.

Use **Search preferences** to reopen setup. Settings also offers a profile editor,
resume tools and full JSON editors. Restarts preserve existing local settings.
The **Equal Employment Opportunity (EEO)** section holds optional answers for
employer demographic questionnaires. Leave a field blank to keep it unspecified.

Double-click **Start.bat** for your normal workspace (port 8050), **Start Demo.bat**
for the isolated fictional demo (port 8051), or **Stop.bat** to stop this project's
servers. The launchers set up dependencies and build the interface as needed.

Development and maintenance helpers live in `scripts/`. For hot reload, run
`scripts/windows/run_dev.bat`, or `scripts/windows/run_app.ps1 -Mode dev`.
Set `PORT` and `FRONTEND_PORT` before launching if the default ports are occupied.
`Stop.bat` checks the standard ports and the configured `PORT`; it leaves unrelated
processes untouched. The Python launcher stays in the foreground and stops with Ctrl+C.

## Fictional offline demo

After building the frontend:

```powershell
.\.venv\Scripts\python.exe -m scripts.launcher --demo --port 8051
```

Open [the demo](http://127.0.0.1:8051). Five fictional employers, example-domain
postings, application stages and follow-ups show the workflow. Every posting stays
**unverified** and application-ineligible. Demo activity is simulated; no application
was sent. Discovery, link fetching, outreach, extension preparation, resume access
and autofill are blocked by the demo API. Tracking changes stay in the demo root.
No resume, account or API key is needed. The demo is idempotent across restarts.

Stop the demo, then run `python -m scripts.launcher --reset-demo` to remove only its marked,
dedicated data directory. Cleanup refuses filesystem links or an invalid marker.

## Search progress

During a search, Find jobs shows the active stage, processed counts and overall progress.
Use **Stop search** to request a stop. Expand **Diagnostics and run logs** for individual events.

![Search timeline with simulated progress](docs/search-progress.png)

## Local data, backup and reset

Normal state is under `workspace/`; demo state is under
`demo-workspace/`. Both directories are ignored by Git. To choose another
dedicated normal data directory, set `JOB_SEARCH_DATA_ROOT` before starting the app
or a pipeline CLI. Use the same value in every process. `--demo` explicitly chooses
its separate directory, regardless of the normal environment setting.

The runtime contains `config/`, `resumes/`, `jobs/`, `applications/`, `searches/`,
`browser-profiles/`, `reports/`, `logs/` and `backups/`. Software schemas stay in the source tree. Contact overlays, saved screening answers, uploaded resumes, browser
profiles and application artifacts are private local files. Settings edits write
ignored profile/settings files and `*.local.json` policy overrides; tracked
`pipeline/defaults/` is never edited by the app. Startup initializes missing files
without replacing an existing profile. Corrupt existing data causes errors rather
than a silent reset.

The data-root setting now points directly at these folders; no extra `pipeline/`
level is added. Existing `.workspace/pipeline/` and `.demo-workspace/pipeline/` stores
are migrated automatically on first launch, with a verified private backup and no
source deletion. A fresh checkout simply creates a blank workspace. See the
[folder guide](docs/FOLDER_STRUCTURE.md) for the layout and migration details.

To back up, stop the app and copy the whole selected data directory to a private
location. To restore, point `JOB_SEARCH_DATA_ROOT` at that copy. To start over safely,
choose a new empty data directory and retain the old one as a backup. There is no
destructive automatic reset of the normal workspace. Data is not encrypted at rest;
use your OS account and disk protection.

## Preferences and coverage

Country searches include employers listed for that market in the
[international employer directory](pipeline/catalog/international_employer_targets.json).
The app checks supported ATS boards and public career pages for software,
platform and data roles. Additional browser discovery can follow up on sites
that need JavaScript and employers whose recruiting URL is unknown. Its per-run
limits apply. Global Remote has its own sources. Manual tracking works offline.
A company sponsor licence does not prove an individual role sponsors.
The UK sponsor register is refreshed separately. Sponsored searches
may remain ineligible until current employer and exact-posting evidence exists.
Visa rules are dated research inputs, not current legal advice.

Australia, Canada, the UAE, Singapore and Germany have source-linked employer and
brand evidence in [the country catalogs](pipeline/defaults/sponsor_evidence).
Each entry links to its source and records the evidence date. Open postings
can show an implicit sponsor badge based on an exact legal employer, or on a
verified brand and recruiting site. Exact posting links awaiting review can
also show a verified brand match. Dated accreditation and labour-market
approval records appear under historical sponsor precedent. Provincial
designations apply only to postings that identify the relevant province.
These signals help prioritize review. Each vacancy retains its own
sponsorship and eligibility decision.

| Country | Evidence available in the app |
| --- | --- |
| Australia | Home Affairs accredited sponsors on 15 January 2025, standard business sponsors on 30 April 2025, and named labour agreements on 30 September 2026. All three feed historical sponsor precedent. Uncertain names from the scanned standard-sponsor register are excluded from matching. |
| Canada | Only reviewed employers with Canadian software or data hiring evidence can flag a vacancy. Atlantic designations require a matching province. |
| UAE and Singapore | Individually sourced employer policies, vacancies and documented hiring history. Brand matches have a corporate relationship source and a verified recruiting site. |
| Germany | Employer visa-support evidence and the 3 November 2026 BAMF register of recognised research hosts. The latter applies to research vacancies and retains published expiry dates and site restrictions. |

The [bulk snapshots](pipeline/defaults/sponsor_evidence/bulk) record official sources,
dates and coverage. Importers in [scripts](scripts) rebuild them from the published files.
Country totals count distinct employer or institution names after the same normalization
used for job matching. Multiple sources and brand aliases do not increase a country's total.
Run `python -m pipeline.schemas.sponsor_evidence` to print the counts for the installed catalogs.

Country-specific authorization lives in the candidate profile, for example:

```json
"ats_screening_assertions": {
  "requires_visa_sponsorship": null,
  "work_authorization_by_country": {
    "CA": {"authorized": true, "requires_sponsorship": false},
    "UK": {"authorized": false, "requires_sponsorship": true}
  }
}
```

Unknown authorization never proves eligibility. The domestic authorization flag is
retained for older files but does not grant authorization in another country.
Sponsorship gates apply to the configured route; location, posting, seniority and
clearance checks remain. Employer relationships are optional, explicit settings:

```json
"search_preferences": {
  "desired_roles": ["Platform Engineer"],
  "target_markets": ["CA"],
  "work_modes": ["remote", "hybrid"],
  "compensation": {"currency": "CAD", "minimum": 100000, "maximum": null},
  "employer_channels": {"Example Employer": "Employee Referral"}
}
```

Skills belong in `technical_stack`; seniority in `employment.target_levels`.
Preferences inform matching and review; salary preferences do not establish a
posting's actual pay. Compensation conversions in the inherited remote engine are
rough static estimates, not current FX quotes. Legacy India-specific policy gates
remain available as opt-in compatibility settings and are disabled by default.

## Discovery, preparation and privacy

Open **Settings → AI providers** to choose a provider for each task, then select
**Save changes**. Saving preferences does not start a search or an application.

| Task | Available choices | When it runs |
| --- | --- | --- |
| Posting analysis | JEV (Typesafe), Google Gemini CLI, Codex CLI, OpenCode CLI, Off | During a search, to assess employer postings against your criteria |
| Additional web discovery | Off, Google Antigravity (AGY), Codex, OpenCode | When a search looks beyond employer feeds with a browser |
| Saved link checks | JEV (Typesafe), Google Gemini CLI, Codex CLI, OpenCode CLI, Off | When previewing a link that needs analysis or checking a saved posting again. Off keeps basic link checks available |
| Repost matching | JEV (Typesafe), Google Gemini CLI, Codex CLI, OpenCode CLI, Off | When you turn on **Match likely reposts** in **Compare reposts** |
| Application preparation | Google Antigravity (AGY), Codex, OpenCode | When you choose to prepare an application for review |

To analyze employer listings with an existing CLI, sign in to Google Gemini CLI, Codex CLI,
or OpenCode on the computer running Job Search. Under **Find jobs → Search method**, choose
the CLI for **Posting analysis** and leave **Additional
discovery** off. This mode needs neither JEV Browser nor a Typesafe API key.
Open **Settings → AI providers → Provider setup** to choose a model for each
provider. Pick a listed model or choose **Custom model ID** and enter an ID your
account supports. Select **Save changes**. Each task uses the model saved for
its assigned provider.

OpenCode uses the v2 CLI and its connected provider account. Enter a `provider/model`
ID from `opencode models` in **OpenCode model ID** or let the isolated CLI session
select an available model. In Job Search Companion, choose **Preparation options →
Browser → This tab** to use OpenCode in the Chrome tab you already opened.
Preparation started from the workspace opens a separate Chrome window.

On a fresh workspace, Google Gemini CLI (`gemini`) uses **Use CLI default**,
Google Antigravity (`agy`) starts with `gemini-3.8-flash`, Codex starts with
`gpt-6-luna`, and JEV (Typesafe) starts with `jev-latest`. These are app
defaults. The models you can run depend on your installed CLI and provider account.
Google Antigravity has its own model for browser discovery and application preparation.
The JEV (Typesafe) model setting applies to posting analysis, saved link checks
and repost matching. Antigravity discovery uses JEV Browser for page navigation.

The CLI sends posting text and relevant matching preferences to the selected
provider. These may include skills, desired roles and country of residence.
Its account limits and any usage charges apply. The app caches complete
assessments locally for seven days. If the CLI fails, open **Review saved
postings** to inspect the listings that still need review. Choose **Off** under
**Posting analysis** to skip AI analysis.

For a wider search, choose a CLI under **Additional discovery**. After the employer
search, the CLI collects leads from public boards and employer postings. Codex and OpenCode use
their configured model with Chrome DevTools MCP in an isolated headless Chrome session.
This requires Chrome and Node.js. With either CLI selected for discovery and analysis,
searches run without JEV or a Typesafe API key. Antigravity discovery requires JEV
Browser MCP.

If Antigravity discovery reports a missing Chromium executable, use the Playwright CLI installed
alongside the JEV Browser server. From that installation’s Node project directory, run
`node node_modules/playwright-core/cli.js install --only-shell chromium`.
This installs the browser revision that JEV expects. Retry from **Find jobs**.

CSV import, saving, tracking and follow-ups need no AI key. Live link preview and
discovery contact external job sources. The JEV posting-analysis option uses
`TYPESAFE_API_KEY`. Unverified evidence can prevent a role from qualifying even
when a provider is available.

Optional Gemini/AGY, Codex, or OpenCode preparation requires the corresponding installed CLI,
provider access and Chrome DevTools tooling. Configure executable paths and models
in Settings. The launcher looks for Chrome DevTools MCP 1.14.0 and installs that
exact release if needed. AGY uses its normal tool permission prompts. These
features can send selected posting text, preferences and
candidate material to external providers. Review provider retention policies and
the material being used. Local storage does not make these features offline.
Do not use real candidate files in demo mode.

Preparation never authorizes final submission, consent, legal attestations,
account creation or messaging. Unsupported candidate facts are left for review;
outreach is a local draft. Applied tracking requires explicit confirmation and is
not proof of an employer receiving an application without evidence.

## Chrome extension

**Job Search Companion** lets you review a posting, prepare an application, and record
a submission from the employer's page. Start your personal workspace with
`Start.bat` and keep it running while using the extension.

In the Windows app, open **Set up autofill** to install and connect Companion.
A build configured with the Chrome Web Store item ID links to its Store listing.
[Companion privacy policy](extension/PRIVACY.md) · [Web Store release notes](extension/CHROME_WEB_STORE.md)

1. In **Settings → Advanced → Chrome extension connections**, select **Download extension ZIP**
   and extract it to a folder you can keep.
2. Open `chrome://extensions`, enable **Developer mode**, choose **Load unpacked**,
   and select the extracted folder containing `manifest.json`.
3. Open Job Search Companion, review the data-use notice, and select **Connect**. Select **Allow** in the
   Job Search tab, then return to your posting and reopen the extension.

On a posting, select **Read job** and check the role, company, and application site.
Choose whether to attach your resume, then confirm to start filling. Review the
answers and submit on the employer's site yourself. Use **Mark as applied** to
record a submission, including one you completed without the extension.

If a launch is interrupted, use **Check launch status** when offered and check
for an open agent before retrying. To update the extension, extract the new ZIP
into the same folder and select **Reload** in Chrome. You can revoke a browser's
connection in Job Search Settings. [Browser setup and offline packaging](extension/README.md)

The extension connects to the app on this computer. Keep the backend bound to
loopback and keep its port private. The public key in the manifest keeps the
extension ID stable across updates.

## Checks

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest tests pipeline/scripts -q
node --test tests/chrome_extension_worker.test.cjs tests/test_autofill_action_guard.mjs
cd frontend
npm test
npm run lint
npm run build
```

Pytest uses temporary workspace state. Set `RUN_DEVTOOLS_MCP_SMOKE=1` to
exercise a local Chrome session on fixture pages. Set `RUN_AUTOFILL_MODEL_SMOKE=1`
to opt into the Codex model test with your own provider account.

From the root of a disposable Windows checkout, run
`.\scripts\windows\test_release.ps1` to exercise the release workflow. It starts
the fictional workspace through `Start Demo.bat`, checks the built UI and demo
API, compares the Companion download with the packaged ZIP, then stops the demo.

To build the Windows installer from a Git checkout, run
`python -m scripts.windows.build_installer` with 64-bit Python 3.14. The build
downloads checksum-pinned runtimes and compiler, then writes the unsigned test
installer to `dist/`. On a clean Windows test account, run
`.\scripts\windows\test_installer.ps1 -Installer <path-to-installer>` to check the
Start menu shortcut, both workspaces using just the bundled runtimes, the
Companion download, and uninstall. Verify the visible installer and launcher
on a clean Windows PC before public distribution.
For the original release checks, see the [November 15 migration notes](docs/IMPLEMENTATION.md).

## Source and licensing

The [MIT license](LICENSE) covers the project's original code and documentation.
Dependencies and third-party data retain their respective terms. The four ATS
board catalogs carry a noncommercial restriction. See the [catalog attribution](pipeline/catalog/ATTRIBUTION.md)
and [sponsor data notices](pipeline/defaults/sponsor_evidence/ATTRIBUTION.md) for sources, changes, and reuse terms.
The Windows installer omits the German bulk register. Its redistribution terms
remain unverified and the file exists in Git history. Resolve the rights or
exclude the register from the source and history you publish.
