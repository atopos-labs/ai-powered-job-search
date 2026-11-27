# Job Search

A single-user, local-first job search and application tracker. Import roles from a
link, pasted posting or CSV; deduplicate and save jobs; track application stages,
interviews, contacts and follow-ups. Optional AI-powered discovery uses **JEV Browser**
with Gemini or Codex to find additional job postings. Application preparation
retains posting evidence and stops for human review before submission.

No app account, billing or cloud storage. No automatic application submission.

## Install and run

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

![Fictional demo follow-up workspace](docs/demo.png)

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

The inherited connectors cover UK, CA, DE, NL, IE, AU and a remote track, primarily
software, platform/reliability and data engineering. Manual tracking works without
live discovery. Connector coverage and evidence quality vary; this is not universal
job coverage. A company sponsor licence does not prove an individual role sponsors.
No sponsor-register snapshot or candidate records are bundled. Sponsored searches
may remain ineligible until current employer and exact-posting evidence exists.
Visa rules are dated research inputs, not current legal advice.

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

To use JEV Browser for a search, open **Find jobs → Search method**, select
**Gemini CLI** or **Codex CLI**, and turn on **JEV Browser discovery**. The
selected CLI needs access to the JEV Browser MCP server. After the direct search,
JEV opens job boards and employer postings to collect leads for review.

CSV import, saving, tracking and follow-ups need no AI key. Live link preview and
discovery contact external job sources. Semantic classification and evidence
analysis use the optional `TYPESAFE_API_KEY` provider; without it, unverified leads
remain unverified and some discovery stages cannot qualify roles. Source/API
availability, authentication and rate limits can change.

Optional Gemini/AGY or Codex preparation requires the corresponding installed CLI,
provider access and Chrome DevTools tooling. Configure executable paths and models
in Settings. These features can send selected posting text, preferences and
candidate material to external providers. Review provider retention policies and
the material being used. Local storage does not make these features offline.
Do not use real candidate files in demo mode.

Preparation never authorizes final submission, consent, legal attestations,
account creation or messaging. Unsupported candidate facts are left for review;
outreach is a local draft. Applied tracking requires explicit confirmation and is
not proof of an employer receiving an application without evidence.

The optional [Chrome extension](extension/README.md) uses an explicit local pairing
code and token. Pair it from Settings after loading `extension/` unpacked in Chrome.
Its stable manifest public key is intentional, not a credential. Untrusted web
origins and non-loopback hostnames are rejected by the API. Do not forward the
port, bind it publicly or treat it as a multi-user service.

## Checks

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest tests pipeline/scripts -q
cd frontend
npm test
npm run lint
npm run build
```

Pytest selects temporary state before importing the backend. Live Chrome/MCP tests
require explicit opt-in (`RUN_DEVTOOLS_MCP_SMOKE=1`). Normal tests do not read an
original candidate workspace. See [migration and release notes](docs/IMPLEMENTATION.md)
for changes, verification results and limits.

## Source and licensing

This source was derived from an existing local application. No public software
licence has been selected; ownership/redistribution rights need review before a
public release. Dependency licences remain their respective authors' terms.
The reviewed ATS slug catalogs retain their [CC BY-NC 4.0 attribution](pipeline/catalog/ATTRIBUTION.md);
the upstream [dataset licence notice](https://github.com/Feashliaa/job-board-aggregator#license)
restricts commercial use. Catalog entries are discovery hints, not live jobs or
permission to scrape. Sponsor snapshots, personal search documents, private skills,
resumes, personal screenshots and old Git history are not part of this repository.
