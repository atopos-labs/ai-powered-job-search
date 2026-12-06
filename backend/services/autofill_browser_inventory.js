() => {
  const selector = 'input, select, textarea, [role="combobox"], [role="listbox"], [role="radio"], [role="checkbox"], [role="switch"], [contenteditable="true"]';
  const optionLimit = 50;
  const clean = (value) => String(value ?? '').replace(/\s+/g, ' ').trim();
  const visible = (node) => {
    const style = node.ownerDocument.defaultView.getComputedStyle(node);
    return !!node.getClientRects().length && style.visibility === 'visible' &&
      style.opacity !== '0' && !node.closest('[hidden], [inert], [aria-hidden="true"]');
  };
  const byId = (node, attribute) => clean(node.getAttribute(attribute)).split(' ')
    .map((id) => node.getRootNode().getElementById(id)).filter(Boolean);
  const labelText = (node) => {
    const copy = node.cloneNode(true);
    copy.querySelectorAll(`${selector}, [aria-hidden="true"], [role="listbox"]`).forEach((child) => child.remove());
    return clean(copy.textContent);
  };
  const label = (node) => byId(node, 'aria-labelledby').map(labelText).filter(Boolean).join(' ') ||
    clean(node.getAttribute('aria-label')) || Array.from(node.labels || []).map(labelText).filter(Boolean).join(' ') ||
    clean(node.getAttribute('title')) || clean(node.getAttribute('placeholder')) || clean(node.name) || clean(node.id);
  const groupLabel = (node) => {
    const groups = '[role="radiogroup"], [role="group"], fieldset';
    for (let group = node.parentElement?.closest(groups); group; group = group.parentElement?.closest(groups)) {
      const text = byId(group, 'aria-labelledby').map(labelText).filter(Boolean).join(' ') ||
        clean(group.getAttribute('aria-label')) || clean(group.querySelector(':scope > legend')?.innerText);
      if (text) return text;
    }
    return '';
  };
  const controls = (root, frame = []) => {
    const result = Array.from(root.querySelectorAll(selector), (node) => ({ node, frame }));
    for (const node of root.querySelectorAll('*')) {
      if (node.shadowRoot) result.push(...controls(node.shadowRoot, frame));
    }
    root.querySelectorAll('iframe').forEach((node, index) => {
      if (visible(node) && node.contentDocument) {
        result.push(...controls(node.contentDocument, [...frame, { index: index + 1, title: clean(node.title) }]));
      }
    });
    return result;
  };
  const addOptions = (record, options) => {
    record.options = options.slice(0, optionLimit);
    if (options.length > optionLimit) record.optionCount = options.length;
  };
  const fields = [];
  for (const { node, frame } of controls(document)) {
    const kind = node.getAttribute('role') || (node.tagName === 'INPUT' ? node.type : node.tagName.toLowerCase());
    if (['hidden', 'button', 'reset', 'submit', 'image'].includes(kind) || !visible(node) ||
      node.matches(':disabled, [readonly]') || node.closest('[aria-disabled="true"], [aria-readonly="true"]')) continue;
    if (kind === 'combobox' && node.tagName !== 'INPUT' && node.querySelector('input[role="combobox"]')) continue;
    if (kind === 'listbox' && (node.closest('[role="combobox"]') || (node.id &&
      Array.from(node.getRootNode().querySelectorAll('[role="combobox"]')).some((combo) =>
        byId(combo, 'aria-controls').concat(byId(combo, 'aria-owns')).includes(node))))) continue;
    const record = { kind, label: label(node), group: groupLabel(node) };
    if (frame.length) record.frame = frame;
    const form = node.form || node.closest('form');
    const formLabel = form && (byId(form, 'aria-labelledby').map(labelText).filter(Boolean).join(' ') ||
      clean(form.getAttribute('aria-label')) || clean(form.id));
    if (formLabel) record.form = formLabel;
    if (node.id) record.id = node.id;
    if (node.name) record.name = node.name;
    if (node.required || node.getAttribute('aria-required') === 'true') record.required = true;
    if (kind === 'checkbox' || kind === 'radio' || kind === 'switch') {
      record.checked = node.tagName === 'INPUT' ? node.checked : node.getAttribute('aria-checked');
      if (node.tagName !== 'INPUT' && (!record.label || record.label === node.id)) record.label = clean(node.innerText) || record.label;
    } else if (node.tagName === 'SELECT') {
      record.selected = Array.from(node.selectedOptions, (option) => clean(option.label));
      addOptions(record, Array.from(node.options).filter((option) => !option.disabled && !option.hidden && !option.closest('optgroup:disabled'))
        .map((option) => clean(option.label)));
    } else if (kind === 'file') {
      record.files = Array.from(node.files, (file) => file.name);
    } else if (kind === 'password' || /(?:^|\s)(?:current-password|new-password|one-time-code)(?:\s|$)/.test(node.autocomplete || '')) {
      record.filled = !!node.value;
    } else if (kind === 'combobox' || kind === 'listbox') {
      const lists = kind === 'listbox' ? [node] : byId(node, 'aria-controls').concat(byId(node, 'aria-owns'));
      const options = lists
        .flatMap((list) => Array.from(list.querySelectorAll('[role="option"]'))).filter(visible);
      if (kind === 'combobox') {
        record.value = node.value ?? node.getAttribute('aria-valuetext') ?? clean(node.innerText);
        record.expanded = node.getAttribute('aria-expanded') === 'true';
      }
      if (options.length) {
        const optionLabel = (option) => byId(option, 'aria-labelledby').map(labelText).filter(Boolean).join(' ') ||
          clean(option.getAttribute('aria-label')) || clean(option.innerText);
        addOptions(record, [...new Set(options.filter((option) => !option.closest('[aria-disabled="true"]'))
          .map(optionLabel))]);
        record.selected = options.filter((option) => option.getAttribute('aria-selected') === 'true')
          .map(optionLabel);
      }
    } else {
      record.value = node.value ?? clean(node.innerText);
    }
    if (node.getAttribute('aria-invalid') === 'true' || node.validity?.customError) {
      record.error = clean(byId(node, 'aria-errormessage').concat(byId(node, 'aria-describedby'))
        .filter(visible).map((error) => error.innerText).join(' ')) || node.validationMessage || 'Invalid';
    } else if (node.validity && !node.validity.valid && !node.validity.valueMissing) {
      record.error = node.validationMessage;
    }
    fields.push(record);
  }
  return fields;
}
