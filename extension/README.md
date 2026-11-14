# Job Search Workspace Prep

Optional unpacked Chrome extension for reviewing a posting, starting application
preparation and recording an application you submitted yourself.

1. Start the local app and open Settings → Chrome application preparation.
2. In `chrome://extensions`, enable Developer mode and load this `extension/` folder
   using Load unpacked.
3. Generate a one-use pairing code in app Settings. Enter it in the extension.
4. On a posting, read the extracted company, role, location and description.
   Confirm the review before starting preparation. Resume attachment needs its own
   explicit confirmation; a changed resume requires confirmation again.
5. Review all filled answers. Submit the employer form yourself.

The default backend is `http://127.0.0.1:8050`; another loopback address/port can be
entered under Connection settings. Non-local backend addresses are refused.
Pairing credentials stay in local extension storage and can be revoked in Settings.
The manifest includes a stable public key to keep the extension ID consistent;
this is not a secret or a provider credential.

Managed preparation opens a dedicated Chrome session through the configured
AGY/Gemini or Codex CLI and Chrome DevTools MCP. Current-tab attachment requires
AGY, a compatible Chrome remote-debugging configuration, and explicit approval in
Chrome. Availability depends on installed versions and tooling. It was not tested
against a live employer form for this release.

An explicit metadata review permits drafting from an unverified imported role;
it does not mark the posting verified or application-eligible. Preparation must
stop before final submission, consent, legal attestations, login/MFA or CAPTCHA.
Missing candidate facts stay unresolved for your review.

Use **Mark as applied** only after actually submitting. Confirmation pages do not
always identify a role; return to the original posting or update the saved role in
the app. Repeated operations reuse saved records and preserve tracking history.

The fictional demo disables extension preparation and other external actions.
HTTP pairing/authentication and worker behavior have isolated regression tests;
these tests do not establish compatibility with every Chrome version or ATS.
