# Chrome Web Store release

## Listing copy

**Name** Job Search Companion

**Summary** Review job postings, prepare applications for your approval, and track submissions with the local Job Search app.

**Description**

Job Search Companion helps you go from an open job posting to a reviewed
application. Open Companion on a posting to check its details. Use your profile
in Job Search to prepare application answers. Review the filled form and submit
it yourself on the employer’s site. If you have already submitted, use Companion
to record it in Job Search.

Companion requires the separate Job Search app running on the same computer.
Application preparation currently uses a Windows desktop and a supported AI
provider you install and sign in to separately.

When connected, Companion reads the address and title of the tab you open it
on. When you choose to review or track a job, it sends the posting details to
the local app. You can also choose to send visible posting text. AI preparation
can share relevant job and profile details with the provider you select.

## Dashboard disclosures

**Single purpose** Prepare and track applications from job postings you open in Chrome.

| Permission | Justification |
| --- | --- |
| `activeTab` | Read the current tab's address and title when the user opens Companion. |
| `scripting` | Read visible posting text when the user chooses **Use text from this page**. Read appearance colors only from the paired Job Search app tab. |
| `storage` | Retain the local connection credential, preferences, and the information needed to recover an interrupted operation. |
| `http://127.0.0.1/*` and `http://localhost/*` | Connect to the separate app on the same computer. Users can choose its port. |

Disclose website content and web browsing activity for the active tab,
authentication information for the local pairing credential, and personal
information for profile-based preparation and optional resume use. Review the
dashboard categories against the [privacy policy](PRIVACY.md) before certifying
the listing. All extension code ships in the ZIP.

## Package and test

1. Run `python -m scripts.package_extension --chrome-store`. Use the ZIP ending
   in `-chrome-web-store.zip` for the Developer Dashboard. The app download and
   the packaging command without the flag still produce the keyed unpacked ZIP.
2. Create a draft in the Developer Dashboard and record the assigned item ID.
   Build the Windows app with `python -m scripts.windows.build_installer --chrome-store-id ITEM_ID`.
   That installer enables the reviewed Store identity and its listing link in
   **Set up autofill**. For source testing, set `MISSION_CONTROL_CHROME_STORE_ID` for
   the backend and `VITE_MISSION_CONTROL_CHROME_STORE_ID` when building the frontend.
3. Host the privacy policy at a public HTTPS address and enter it in the
   Privacy tab. Supply the download and support links for the matching Job
   Search app. Attach the actual product screenshots and the 128-pixel icon
   from `extension/icons/compass-128.png`.
4. Give reviewers the compatible installer link and the steps below. Verify
   the Chrome-signed build in your test profile before releasing it.

## Reviewer instructions

1. Start the Job Search personal workspace. **Try Demo** uses fictional data
   and disables application preparation.
2. Open Companion, accept the data-use disclosure, click **Connect**, and click
   **Allow** in the Job Search tab. Reopen Companion on a public job posting.
   Use **Read job** to check the role and company. The connection and review flow
   require no AI sign-in.
3. For a full preparation test, configure a supported provider in **Set up autofill**
   and use a test form and test profile. Start preparation, check the populated
   fields in Chrome, and stop before submitting. Use **Mark as applied** only
   after an actual submission.
4. Select **Disconnect Companion**. The app’s Chrome extension settings should
   remove that browser on refresh. Reopen Companion to confirm it asks for approval again.

The installer excludes the German bulk sponsor register. Existing source
history containing that snapshot still needs a separate redistribution decision.

[Chrome Web Store publishing guide](https://developer.chrome.com/docs/webstore/publish) · [Privacy fields](https://developer.chrome.com/docs/webstore/cws-dashboard-privacy)
