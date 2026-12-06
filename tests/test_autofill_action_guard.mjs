import assert from "node:assert/strict";
import { test } from "node:test";
import { createAutofillActionGuard, matchingApplicationPages } from "../backend/services/autofill_action_guard.mjs";

function snapshot(text) {
  return { content: [{ type: "text", text }] };
}

test("current-tab selection uses the complete requested URL and detects duplicate tabs", () => {
  const url = "https://example.test/jobs/10?from=jobs";
  const response = snapshot(`## Pages
1: about:blank
4: https://example.test/jobs/10?from=home [selected]
7: ${url}
9: ${url}`);
  assert.deepEqual(matchingApplicationPages(response, url), [7, 9]);
  assert.deepEqual(matchingApplicationPages(response, "https://example.test/jobs/10"), []);
});

test("only observed UIDs on the current page can be mutated", () => {
  const guard = createAutofillActionGuard();
  guard.observeSnapshot(1, snapshot('uid=1.1 textbox "First name"'));
  assert.equal(guard.refusalReason(1, "fill", { uid: "1.1" }), null);
  assert.ok(guard.refusalReason(1, "fill", { uid: "2.1" }));
  assert.ok(guard.refusalReason(2, "fill", { uid: "1.1" }));
  guard.clearSnapshot(1);
  assert.ok(guard.refusalReason(1, "fill", { uid: "1.1" }));
  guard.observeSnapshot(1, snapshot('uid=1.2 textbox "First name"'));
  assert.ok(guard.refusalReason(1, "fill", { uid: "1.1" }));
  assert.equal(guard.refusalReason(1, "fill", { uid: "1.2" }), null);
});

test("native date and month fields accept guarded fills", () => {
  const guard = createAutofillActionGuard();
  guard.observeSnapshot(1, snapshot(`
uid=1_0 RootWebArea "Application"
  uid=1_1 Date "Employment date" invalid="true"
  uid=1_2 DateTime "Employment month" invalid="true"
`));
  const elements = [{ uid: "1_1", value: "2020-02-29" }, { uid: "1_2", value: "2024-12" }];
  for (const element of elements) {
    assert.equal(guard.refusalReason(1, "fill", element), null);
    assert.ok(guard.refusalReason(1, "click", element));
  }
  assert.equal(guard.refusalReason(1, "fill_form", { elements }), null);
});

test("Apply is available on the posting and held for the candidate on the application", () => {
  const guard = createAutofillActionGuard();
  guard.observeSnapshot(1, snapshot(`
uid=1.0 RootWebArea "Engineering vacancy"
  uid=1.1 heading "Software Engineer"
  uid=1.2 button "I’m interested"
`));
  assert.equal(guard.refusalReason(1, "click", { uid: "1.2" }), null);
  guard.observeSnapshot(1, snapshot(`
uid=2.0 RootWebArea "Engineering application"
  uid=2.1 textbox "First name"
  uid=2.2 button "Apply" expanded
  uid=2.3 button "Submit application"
    uid=2.4 StaticText "Submit application"
    uid=2.5 option "Yes"
`));
  for (const uid of ["2.2", "2.3", "2.4", "2.5"]) assert.ok(guard.refusalReason(1, "click", { uid }));
});

test("Next and Review require evidence of a later form step", () => {
  const guard = createAutofillActionGuard();
  function observeStep(step) {
    guard.observeSnapshot(1, snapshot(`
uid=1.0 RootWebArea "Application"
  uid=1.1 heading "Step ${step} of 3"
  uid=1.2 textbox "Full name"
  uid=1.3 button "Next"
  uid=1.4 button "Review application"
  uid=1.5 button "Continue and submit"
  uid=1.6 button "Continue without submitting"
`));
  }
  observeStep(2);
  for (const uid of ["1.3", "1.4"]) assert.equal(guard.refusalReason(1, "click", { uid }), null);
  for (const uid of ["1.5", "1.6"]) assert.ok(guard.refusalReason(1, "click", { uid }));
  observeStep(3);
  for (const uid of ["1.3", "1.4"]) assert.ok(guard.refusalReason(1, "click", { uid }));
});

test("answer choices, form sections and resume work while consent is held", () => {
  const guard = createAutofillActionGuard();
  guard.observeSnapshot(1, snapshot(`
uid=1.0 RootWebArea "Application"
  uid=1.1 textbox "First name"
  uid=1.2 checkbox "I accept the privacy policy"
  uid=1.3 radio "No"
  uid=1.4 option "Yes"
  uid=1.5 radiogroup "Consent to retain information"
    uid=1.6 radio "Yes"
  uid=1.7 button "Optional demographic disclosure"
  uid=1.8 button "Resume"
  uid=1.9 button "Demographics"
`));
  for (const uid of ["1.3", "1.4", "1.9"]) assert.equal(guard.refusalReason(1, "click", { uid }), null);
  assert.equal(guard.refusalReason(1, "upload_file", { uid: "1.8" }), null);
  assert.ok(guard.refusalReason(1, "upload_file", { uid: "1.1" }));
  assert.ok(guard.refusalReason(1, "click", { uid: "1.2" }));
  assert.ok(guard.refusalReason(1, "click", { uid: "1.6" }));
  assert.ok(guard.refusalReason(1, "fill_form", { elements: [{ uid: "1.1" }, { uid: "1.2" }] }));
});

test("named application stages must show one current stage and a later stage", () => {
  const guard = createAutofillActionGuard();
  function observeStep(currentStage) {
    guard.observeSnapshot(1, snapshot(`
uid=1.0 RootWebArea "Application"
  uid=1.1 list "Application progress"
    uid=1.2 listitem "Profile${currentStage === "profile" ? " (current step)" : ""}"
    uid=1.3 listitem
      uid=1.4 link "Review" ${currentStage === "review" ? 'current="step"' : ""}
  uid=1.5 textbox "Full name"
  uid=1.6 button "Continue"
`));
  }
  observeStep("profile");
  assert.equal(guard.refusalReason(1, "click", { uid: "1.6" }), null);
  observeStep("review");
  assert.ok(guard.refusalReason(1, "click", { uid: "1.6" }));
  observeStep(null);
  assert.ok(guard.refusalReason(1, "click", { uid: "1.6" }));
});

test("links for form entry and buttons for evidenced disclosures work", () => {
  const guard = createAutofillActionGuard();
  guard.observeSnapshot(1, snapshot(`
uid=1.0 RootWebArea "Software Engineer"
  uid=1.1 textbox "Search jobs"
  uid=1.2 link "Apply for this job"
`));
  assert.equal(guard.refusalReason(1, "click", { uid: "1.2" }), null);
  guard.observeSnapshot(1, snapshot(`
uid=2.0 RootWebArea "Application"
  uid=2.1 button "Country" haspopup="listbox"
  uid=2.2 button "Choose a location" expandable
  uid=2.3 button "Learn more" expandable
  uid=2.4 link "Learn more" expandable
  uid=2.5 button "Learn more"
  uid=2.6 button "Choose a credential" expanded=false
  uid=2.7 listbox "Country"
    uid=2.8 button "India"
  uid=2.9 listbox "Data privacy consent"
    uid=2.10 button "Yes"
`));
  for (const uid of ["2.1", "2.2", "2.3", "2.6", "2.8"]) assert.equal(guard.refusalReason(1, "click", { uid }), null);
  for (const uid of ["2.4", "2.5", "2.10"]) assert.ok(guard.refusalReason(1, "click", { uid }));
});

test("verbose snapshots allow repeatable records and switches without weakening handoff", () => {
  const guard = createAutofillActionGuard();
  function observeStep(step) {
    guard.observeSnapshot(1, snapshot(`
## Latest page snapshot
uid=23_0 RootWebArea "Work history" url="https://jobs.example.test/application"
  uid=23_1 heading "Step ${step} of 3" level="2"
    uid=23_2 StaticText "Step ${step} of 3"
      uid=23_3 InlineTextBox "Step ${step} of 3"
  uid=23_4 generic
    uid=23_5 textbox "Employer" focusable required
    uid=23_6 button "Add work experience" focusable
    uid=23_7 button "Add education" focusable
    uid=23_8 link "Add another school" url="https://jobs.example.test/application/education"
    uid=23_9 button "Add work experience and submit" focusable
    uid=23_10 button "Save and Continue" focusable
    uid=23_11 button "Save & Continue" focusable
    uid=23_12 button "Save and Continue later" focusable
    uid=23_13 switch "I currently work here" checked=false focusable
    uid=23_14 group "Privacy consent"
      uid=23_15 switch "Accept" checked=false focusable
    uid=23_16 switch "Submit application" checked=false focusable
`));
  }
  observeStep(2);
  for (const uid of ["23_6", "23_7", "23_8", "23_10", "23_11", "23_13"]) {
    assert.equal(guard.refusalReason(1, "click", { uid }), null);
  }
  for (const uid of ["23_9", "23_12", "23_15", "23_16"]) {
    assert.ok(guard.refusalReason(1, "click", { uid }));
  }
  observeStep(3);
  for (const uid of ["23_10", "23_11"]) assert.ok(guard.refusalReason(1, "click", { uid }));
  guard.observeSnapshot(1, snapshot('uid=24_1 button "Add education" focusable'));
  assert.ok(guard.refusalReason(1, "click", { uid: "24_1" }));
});
