/** Editable tracking fields, restored consistently from the server or a local draft. */
export function trackingForm(payload = {}, draft = {}) {
  const server = {
    nextAction: payload.next_action || '', dueAt: payload.next_action_due_at || '',
    contactRoute: payload.contact_route || '', resumeVariant: payload.resume_variant || '',
    appliedAt: payload.applied_at ? String(payload.applied_at).slice(0, 10) : '', note: '',
    contacts: Array.isArray(payload.contacts) ? payload.contacts : [],
    interviews: Array.isArray(payload.interviews) ? payload.interviews : [],
  };
  return Object.fromEntries(Object.entries(server).map(([key, fallback]) => [key,
    Array.isArray(fallback) ? (Array.isArray(draft[key]) ? draft[key] : fallback) : draft[key] ?? fallback,
  ]));
}
