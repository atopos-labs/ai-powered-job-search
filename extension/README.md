# Job Search Companion

Optional unpacked Chrome extension for reviewing a posting, starting application
preparation and recording an application you submitted yourself.

1. Start your personal workspace and open Settings → Advanced → Chrome extension
   connections. Select **Download extension ZIP** and extract the archive to a folder
   you can keep.
2. Open `chrome://extensions`, enable **Developer mode**, and select **Load unpacked**.
   Choose the extracted folder that contains `manifest.json`. Use Chrome's
   Extensions menu to open or pin **Job Search Companion**.
3. Review the data-use notice and select **Agree and continue**. Select **Connect**
   in the extension, then **Allow** in the Job Search tab.
   Return to your posting and reopen the extension.
4. On a posting, read the extracted company, role, location and description.
   Confirm the review before starting preparation. Resume attachment needs its own
   explicit confirmation; a changed resume requires confirmation again.
5. Review all filled answers. Submit the employer form yourself.

The default backend is `http://127.0.0.1:8050`; another loopback address/port can be
entered under Connection settings. Non-local backend addresses are refused.
Connection credentials stay in local extension storage and can be revoked in Settings.
The manifest's public key keeps the ID stable across local installs
(`ckkbfnhlhiklpnepebgmgblcoeknkgnh`). To update, extract the new ZIP over the
files in the same folder and select **Reload** on the extension's card.

Choose **Preparation options → Browser → This tab** with Google Antigravity (AGY) or OpenCode to fill the
form in the Chrome tab you already opened. In Chrome 144+, enable remote debugging
at `chrome://inspect/#remote-debugging` and approve the connection when Chrome prompts
you. **New window** opens a separate Chrome session and is available for all agents.

Select **Back** during a fill to stop its agent and return to the job review.
Review any answers already entered on the employer’s page. If you close the agent
terminal yourself, reopen Companion on the same page and select **Fill again**.

An explicit metadata review permits drafting from an unverified imported role;
it does not mark the posting verified or application-eligible. Preparation must
stop before final submission, consent, legal attestations, login/MFA or CAPTCHA.
Missing candidate facts stay unresolved for your review.

Companion matches the paired Job Search tab’s appearance when you open it.
When the app tab is closed, it uses the last colors it read from that workspace.
**Disconnect Companion** revokes the browser’s pairing in the local app.

Use **Mark as applied** only after actually submitting. Confirmation pages do not
always identify a role; return to the original posting or update the saved role in
the app. Repeated operations reuse saved records and preserve tracking history.

The fictional demo disables extension preparation and other external actions.
HTTP pairing/authentication and worker behavior have isolated regression tests;
these tests do not establish compatibility with every Chrome version or ATS.

## Build a local ZIP

From the repository root, run:

```powershell
python -m scripts.package_extension
```

The command writes `dist/job-search-companion-<version>.zip` and prints its SHA-256.
It works offline with the Python standard library from a clean checkout. Both the
app download and the command use the manifest version and package only the
allowlisted runtime files. Developers can also load this `extension/` folder
directly in Chrome.

To prepare a Chrome Web Store upload, run `python -m scripts.package_extension --chrome-store`.
See the [Chrome Web Store release notes](CHROME_WEB_STORE.md) and [privacy policy](PRIVACY.md).
