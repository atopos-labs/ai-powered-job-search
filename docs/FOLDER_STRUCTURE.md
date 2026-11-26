# Folder guide

```text
job-search-workspace/
├── Start.bat                 Normal app, port 8050
├── Start Demo.bat            Fictional offline demo, port 8051
├── Stop.bat                  Stop only this project's app processes
├── README.md
├── backend/                  API and application services
├── frontend/                 React interface
├── extension/                Optional Chrome extension
├── pipeline/                 Discovery and evidence engine
│   ├── scripts/
│   ├── schemas/
│   ├── defaults/
│   └── catalog/
├── scripts/                  Setup, launch and maintenance entry points
│   ├── launcher.py
│   ├── migrate_workspace.py
│   ├── privacy_audit.py
│   └── windows/
├── tests/
├── test_support/             Shared synthetic test builders
├── docs/
├── workspace/                Private normal data; automatically created, Git-ignored
│   ├── config/               Candidate, preferences, answers and local secrets
│   ├── resumes/              Candidate documents
│   ├── jobs/                 Search-result batches, registry and evidence
│   ├── applications/         Application ledger, follow-ups and preparation state
│   ├── searches/             Run history, presets, feedback, audits and caches
│   ├── browser-profiles/     Private browser sessions
│   ├── reports/
│   ├── logs/
│   ├── backups/              Verified migration snapshots and private backups
│   └── .internal/            Transaction recovery data
└── demo-workspace/           Same layout; isolated fictional data, Git-ignored
```

Hidden Python environments, caches and temporary test directories are local tooling;
they are not part of the Git repository. There is no `legacy-private` directory.

## Migration

First launch recognizes this project's previous `.workspace/pipeline/` or
`.demo-workspace/pipeline/` layout. It creates a private migration backup, verifies
source and backup SHA-256 hashes, copies data into the new layout and records each
destination hash. It never replaces an existing destination profile or job file.
The source remains intact. Later launches use the new files and do not import the
old records again. Pending transactions must be recovered before migration.

For an explicit old pipeline data directory, stop the app and use:

```powershell
.\.venv\Scripts\python.exe -m scripts.migrate_workspace --source PATH_TO_OLD_PIPELINE --destination workspace
```

The source must contain `config/candidate_profile.json`. Only runtime directories
are imported; source code, skills, prompts and Git history are excluded. Linked
files/directories and conflicting destinations are rejected. Browser-profile data
is copied as private binary state; no browser sessions or external services run
during migration. Resumes and stored file references are adjusted where they can
be mapped to copied documents.

If `JOB_SEARCH_DATA_ROOT` is set, it points directly at the data directory; jobs are
under its `jobs/`, applications under its `applications/`, and so on. A backup is
private data too: do not add it to Git or upload it as a support attachment.

Run `python -m scripts.launcher --demo --init` to initialize only the demo, or
`python -m scripts.launcher --reset-demo` to remove its marked dedicated directory.
Demo cleanup never targets the normal workspace.
