# Generalization and release notes

The release tree is independent of the copied workspace. Private files were left
in place outside this tree. No original Git history or machine configuration was
copied. Only source, synthetic tests, reviewed defaults and attributed public ATS
catalogs were included. No software licence was invented.

| Assumption | Replacement |
| --- | --- |
| Private config/resume exists on first run | `workspace_runtime.py` initializes blank valid local state; `WorkspaceSetup.jsx` offers optional setup |
| Source folder is also the user's state folder | Dedicated `workspace/` or `JOB_SEARCH_DATA_ROOT`; all active pipeline state paths use the runtime root |
| Senior candidate with a fixed employer advantage | Neutral seniority defaults; configured target levels and explicit `employer_channels` |
| Every search needs sponsorship | Country-specific authorization and sponsorship context in construction and re-audit paths |
| Missing boolean means no; missing notice means zero | Nullable preferences and screening defaults; unsupported facts remain unknown |
| Remote means foreign employers hiring in India | Configured residence in model geography; opt-in regional legacy gates; no default INR/HQ exclusions |
| Editing policy changes tracked defaults | Complete ignored local policy overrides consumed by API and pipeline readers |
| Private candidate fixtures supply tests | Temporary runtime roots and explicit fictional test scenarios |
| Candidate permits guessed application facts | Both preparation prompts require supplied facts and human review; no final submission or consent |
| Demo reuses personal state | Marked dedicated demo root, synthetic example-domain jobs, unverified posting state and external-action API blocks |
| CORS alone protects local data | API rejects hostile origins, cross-site requests and non-loopback hostnames; pairing/token checks retained |

The compatibility `former_amazon_employee` key can still be read from an explicitly
configured older profile; it is absent from first-run defaults and visible UI.
Public employer names in ATS connectors and identity tests are source references,
not implied candidate employment. Legacy region-specific helper functions are
kept for explicit policy compatibility, not enabled as candidate defaults.

Discovery still targets the inherited software-engineering families and supported
markets. Unknown semantic evidence does not become verified through this migration.
No live job search, employer submission, AI-provider preparation or outreach was
performed as release verification. Current visa-law and FX accuracy are unverified.
Live Chrome extension integration remains opt-in; HTTP/token and worker tests are
separate evidence from a real employer form.

Release verification (15 November 2026):

- Installed `backend/requirements-dev.txt` in this project's own virtual environment
  and `npm ci` from the checked-in frontend lock. No dependency on the original
  project's environment is required.
- `python -m pytest tests pipeline/scripts -q`: **884 passed, 1 failed, 2 skipped**,
  with 172 passing subtests. The failing Windows Job Object integration test receives
  Access Denied while assigning a worker descendant. Its implementation is unchanged
  from the original source. Discovery fails closed on ownership errors; reliable
  process-tree cleanup is not verified in this managed environment. The skipped
  tests are opt-in live Chrome/MCP checks.
- After the last remote-record generalization, the affected configuration,
  record-contract and remote tests passed: **36 passed**. The authorization-aware
  ranking/schema change also passed its focused 316-case regression run.
- Frontend `npm test`: **32 passed**. `npm run lint` and `npm run build` succeed
  with existing React lint warnings. No claim of a warning-free build.
- Headless local Chrome exercised first-run setup/save/reload with blank identity,
  manual CSV import/save/follow-up, the isolated five-job demo, external-action
  denials and the Today view. No external page requests or browser errors occurred.
  `docs/demo.png` is the visually reviewed fictional-only capture; no browser chrome,
  terminal paths, real accounts or candidate records are in that image.
- Reviewed the exact 270-file staged allowlist, parsed staged JSON, compiled staged
  Python, checked modes and text/binary contents, and scanned against 14 private
  local reference values. The only binary is the demo screenshot. Private config,
  resumes, runtime state, browser sessions, dependencies and machine settings are
  ignored; synthetic fixtures and shared defaults remain trackable.
- A fresh repository was initialized without importing any Git objects or refs.
  The initial commit uses the neutral author/committer `Job Search Workspace` with
  an empty email, avoiding the machine's personal email and any invented GitHub
  noreply identity. The repository is private and has one clean initial commit.

Detailed test output, review diffs and temporary browser tools stay in ignored local
test directories. Automated privacy scanning is evidence, not a guarantee against
every possible form of sensitive data; a public release needs a separate review.

## Folder layout upgrade

The runtime now uses the flat layout documented in [FOLDER_STRUCTURE.md](FOLDER_STRUCTURE.md).
Launch/setup/privacy helpers moved into `scripts/`; three top-level batch entry
points start the app, start the demo and stop owned servers. Existing runtime
files are copied into the new layout with SHA-256 verified private backups.
No `legacy-private` directory is created.

Layout-upgrade verification: the complete Python suite reports **889 passed,
1 failed, 2 skipped**, plus 172 passing subtests. The remaining failure is the
unchanged Windows Job Object integration limitation recorded above. Frontend
checks report **32 passed**; lint and production build succeed with the existing
React warnings. Migration tests cover hash-verified backups, unchanged source
files, destination conflicts, automatic upgrade, pending transactions and refusal
to start an interrupted migration. Fresh users still receive blank local state.
