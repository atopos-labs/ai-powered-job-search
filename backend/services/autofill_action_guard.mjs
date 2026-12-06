const NODE = /^([ \t]*)uid=([\w.-]+)\s+(\w+)(?:\s+("(?:[^"\\]|\\.)*"))?(.*)$/u;
const EDITABLE = new Set(["textbox", "searchbox", "combobox", "spinbutton", "listbox", "slider", "textarea", "input"]);
const NATIVE_DATE_INPUT = new Set(["date", "datetime"]);
const ANSWER_CHOICE = new Set(["radio", "option", "menuitemradio", "menuitemcheckbox", "checkbox", "switch"]);
const ACTION = new Set(["button", "link", "menuitem", "togglebutton", "disclosuretriangle"]);
const APPLICATION_ENTRY = /^(?:apply(?: now| for (?:this|the) (?:job|role|position))?|i(?:'m| am) interested|show interest|(?:start|begin)(?: your| the)? application|join our team|view job and apply)$/u;
const FINAL = /\b(?:submit|send|finish|complete|finali[sz]e|confirm)\b/u;
const CONSENT = /\b(?:consent|attest(?:ation)?|acknowledg(?:e|ement|ment)|agreement|privacy policy|terms of (?:service|use)|i (?:accept|agree|certify|understand|authorize)|accept (?:all|cookies|terms))\b/u;
const PROGRESSION = /^(?:next(?: (?:step|page))?|(?:save (?:and|&) )?continue(?: to (?:review|(?:the )?next step))?|review(?: (?:your )?application)?)$/u;
const ADD_RECORD = /^add (?:another )?(?:work experience|employment(?: history)?|(?:previous )?job|(?:previous )?employer|(?:work|employment|education) record|education(?: history)?|school|(?:educational )?institution|degree)$/u;
const SECTIONS = /^(?:optional )?(?:demographics?|equal opportunity|voluntary self[- ]identification|additional information|self[- ]identification)\b/u;
const COOKIE_DISMISSAL = /^(?:reject (?:all|optional)(?: cookies)?|decline (?:all|optional)(?: cookies)?|only necessary cookies|dismiss cookie banner|close cookie banner)$/u;
const UPLOAD = /\b(?:resume|résumé|cv|choose file|browse files|upload(?: a)? file)\b/u;
const FORM_PROGRESS = /\b(?:step|page)\s+(\d+)\s*(?:of|\/)\s*(\d+)\b/u;
const STEPPER = /\b(?:(?:application|form) (?:steps|progress)|progress (?:steps|tracker)|stepper)\b/u;
const ACTIVE_STEP = /\b(?:current step|active step|in progress)\b/u;
const EXPANDABLE = /(?:^|\s)(?:expandable|expanded(?:=(?:true|false))?)(?:\s|$)/u;
const POPUP = /(?:^|\s)haspopup="?(?:listbox|menu|tree|grid)"?(?:\s|$)/u;

function labelFrom(quotedLabel) {
  if (!quotedLabel) return "";
  try {
    return JSON.parse(quotedLabel).normalize("NFKC").toLowerCase().replace(/[’‘]/gu, "'").trim();
  } catch {
    return "";
  }
}

function parseSnapshot(result) {
  const nodes = new Map();
  const parents = [];
  const text = (result?.content || []).filter(block => block.type === "text").map(block => block.text).join("\n");
  for (const line of text.split(/\r?\n/u)) {
    const match = line.match(NODE);
    if (!match) continue;
    const [, indentation, uid, role, quotedLabel, attributes] = match;
    const depth = indentation.length;
    while (parents.length && parents.at(-1).depth >= depth) parents.pop();
    const node = {
      depth, role: role.toLowerCase(), label: labelFrom(quotedLabel), attributes,
      parent: parents.at(-1),
    };
    // An ambiguous UID cannot authenticate either target.
    nodes.set(uid, nodes.has(uid) ? null : node);
    parents.push(node);
  }
  const visible = [...nodes.values()].filter(Boolean);
  const hasForm = visible.some(node => {
    if (/^(?:search|filter)\b/u.test(node.label) || CONSENT.test(node.label)) return false;
    return node.role === "form" || ["textbox", "combobox", "radio", "checkbox", "spinbutton", "switch"].includes(node.role);
  });
  const hasNumberedStep = visible.some(node => {
    const isProgress = node.role === "heading" || node.role === "progressbar" || node.role === "status"
      || (node.role === "statictext" && /^(?:step|page)\s+\d/u.test(node.label));
    const progress = isProgress && node.label.match(FORM_PROGRESS);
    return progress && Number(progress[1]) > 0 && Number(progress[1]) < Number(progress[2]);
  });
  return { nodes, hasForm, hasLaterStep: hasNumberedStep || hasLaterNamedStep(visible) };
}

function hasLaterNamedStep(nodes) {
  const steppers = new Map();
  for (const node of nodes) {
    if (node.role !== "listitem" || node.parent?.role !== "list" || !STEPPER.test(node.parent.label)) continue;
    const items = steppers.get(node.parent) ?? [];
    items.push(node);
    steppers.set(node.parent, items);
  }
  for (const items of steppers.values()) {
    const active = items.filter(item => /\bcurrent="?(?:step|true)"?/u.test(item.attributes)
      || ACTIVE_STEP.test(item.label)
      || nodes.some(child => child.parent === item && (ACTIVE_STEP.test(child.label)
        || /\bcurrent="?(?:step|true)"?/u.test(child.attributes))));
    if (active.length === 1 && items.indexOf(active[0]) < items.length - 1) return true;
  }
  return false;
}

function guardedLabel(node) {
  if (CONSENT.test(node.label)) return true;
  if ((ACTION.has(node.role) || node.role === "switch") && FINAL.test(node.label)) return true;
  for (let parent = node.parent; parent; parent = parent.parent) {
    if (["group", "radiogroup", "combobox", "listbox"].includes(parent.role) && CONSENT.test(parent.label)) {
      return true;
    }
  }
  return false;
}

function checkTarget(snapshot, name, uid) {
  const node = snapshot.nodes.get(uid);
  if (!node) return "Take a fresh snapshot of this page before using a form control.";
  if (/(?:^|\s)disabled(?:\s|$)/u.test(node.attributes)) return "This control is disabled.";
  if (guardedLabel(node)) return "This control requires the candidate's action in Chrome.";
  for (let parent = node.parent; parent; parent = parent.parent) {
    if (ACTION.has(parent.role) && (guardedLabel(parent) || APPLICATION_ENTRY.test(parent.label) || PROGRESSION.test(parent.label))) {
      return "Use the observed parent control directly. Its children cannot be used to bypass review.";
    }
  }
  if (name === "fill" || name === "fill_form") {
    if (EDITABLE.has(node.role) || NATIVE_DATE_INPUT.has(node.role)) return null;
    return "Use fill tools for observed answer fields.";
  }
  if (name === "upload_file") {
    if (node.label && UPLOAD.test(node.label) && (ACTION.has(node.role) || EDITABLE.has(node.role))) return null;
    return "Use upload_file on an observed resume or file upload control.";
  }
  if (ANSWER_CHOICE.has(node.role) || EDITABLE.has(node.role)) return null;
  if (!ACTION.has(node.role) || !node.label) return "The purpose of this control is unclear.";
  if (APPLICATION_ENTRY.test(node.label)) {
    return snapshot.hasForm ? "The form is open. Leave its Apply control for the candidate." : null;
  }
  if (PROGRESSION.test(node.label)) {
    return snapshot.hasForm && snapshot.hasLaterStep ? null : "A later form step could not be verified.";
  }
  if (ADD_RECORD.test(node.label)) {
    return snapshot.hasForm ? null : "An open application form could not be verified.";
  }
  if (node.parent?.role === "listbox" && ["button", "menuitem"].includes(node.role)) return null;
  if (SECTIONS.test(node.label) || COOKIE_DISMISSAL.test(node.label) || node.role === "disclosuretriangle") return null;
  if (node.role === "button" && (POPUP.test(node.attributes)
    || (EXPANDABLE.test(node.attributes) && /^(?:select|choose|learn more|show more|expand)\b/u.test(node.label)))) return null;
  return "This control is not a recognized form entry, answer, or non-final step. Leave it for the candidate.";
}

export function matchingApplicationPages(result, targetUrl) {
  const text = (result.content ?? []).filter(block => block.type === "text").map(block => block.text).join("\n");
  const pages = [];
  for (const [, id, url] of text.matchAll(/^\s*(\d+):\s+(https?:\/\/\S+)/gmu)) {
    try {
      if (new URL(url).href === targetUrl) pages.push(Number(id));
    } catch {
      // Non-URL entries cannot identify the candidate's tab.
    }
  }
  return pages;
}

export function createAutofillActionGuard() {
  const snapshots = new Map();
  return {
    observeSnapshot(pageId, result) {
      snapshots.delete(pageId);
      if (pageId != null && result && !result.isError) snapshots.set(pageId, parseSnapshot(result));
    },
    clearSnapshot(pageId) {
      snapshots.delete(pageId);
    },
    refusalReason(pageId, name, args = {}) {
      if (!["click", "fill", "fill_form", "upload_file"].includes(name)) return null;
      const snapshot = snapshots.get(pageId);
      if (!snapshot) return "Take a fresh snapshot of this page before changing the form.";
      const uids = name === "fill_form"
        ? (Array.isArray(args.elements) ? args.elements.map(element => element?.uid) : [])
        : [args.uid];
      if (!uids.length) return "No observed form control was specified.";
      for (const uid of uids) {
        const refusal = checkTarget(snapshot, name, uid);
        if (refusal) return refusal;
      }
      if (name === "click" && args.dblClick) return "Use a single click on the observed form control.";
      return null;
    },
  };
}
