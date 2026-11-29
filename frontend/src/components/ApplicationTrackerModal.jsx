import { useEffect, useState } from 'react';
import { Badge, Button, Checkbox, Divider, Group, Loader, Modal, Paper, Select, Stack, Text, TextInput, Textarea } from '@mantine/core';
import { Plus, Trash2, Calendar, User, Phone, Mail } from 'lucide-react';
import AppFeedback from './AppFeedback';
import { trackingForm } from '../utils/trackingForm';
import { APPLICATION_EVENT_STATUSES, JOB_ACTION_COLORS, getApplicationStatusMeta } from '../utils/jobPresentation';
import { getJobId } from '../utils/jobPresentation';
import { useRequestMutation, useQueryRequest } from '../hooks/useRequests';
import { ModalError, useDraft } from '../hooks/useModal';

export default function ApplicationTrackerModal({ opened, job, onClose, onFocusReturn, onSaved }) {
  const [tracking, setTracking] = useState(null);
  const [form, setForm] = useState(trackingForm);
  const { nextAction, dueAt, contactRoute, resumeVariant, appliedAt, note, contacts, interviews } = form;
  const setField = (key, value) => setForm((current) => ({
    ...current, [key]: typeof value === 'function' ? value(current[key]) : value,
  }));
  const [newContact, setNewContact] = useState({ name: '', role: '', email: '', phone: '', linkedin: '' });
  const [showAddContact, setShowAddContact] = useState(false);
  const [newInterview, setNewInterview] = useState({ round: '', scheduled_at: '', interviewer: '', location_or_link: '', notes: '' });
  const [showAddInterview, setShowAddInterview] = useState(false);

  const [draftSaved, setDraftSaved] = useState(false);

  const { run, cancel } = useQueryRequest();
  const { mutate } = useRequestMutation();
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [correctingEvent, setCorrectingEvent] = useState(null);
  const [correctedStatus, setCorrectedStatus] = useState('SHORTLISTED');
  const [correctionReason, setCorrectionReason] = useState('');
  const [responseNote, setResponseNote] = useState('');
  const [recordingResponse, setRecordingResponse] = useState(false);
  const [correctingResponse, setCorrectingResponse] = useState(null);
  const [responseCorrectionReason, setResponseCorrectionReason] = useState('');
  const jobId = getJobId(job);
  const draftValue = tracking ? form : null;
  const { load: loadDraftHook, clear: clearDraftHook, restored: hasRestoredDraft, savedAt: draftSavedAt } = useDraft(jobId ? `draft_tracker_${jobId}` : 'draft_tracker_none', draftValue, { enabled: opened && Boolean(jobId) && Boolean(tracking) && !loading && !saving });


  useEffect(() => {
    if (!opened || !jobId) return undefined;
    setTracking(null);
    setForm(trackingForm());
    setCorrectingEvent(null);
    setCorrectionReason('');
    setResponseNote('');
    setCorrectingResponse(null);
    setResponseCorrectionReason('');
    setShowAddContact(false);
    setShowAddInterview(false);
    setDraftSaved(false);

    const draft = loadDraftHook();
    void run('Could not load application tracking.', {
      url: `/api/applications/${encodeURIComponent(jobId)}/tracking?country=${encodeURIComponent(job?.country_code || 'UK')}`,
    }, {
      setLoading, setError,
      onSuccess: (payload) => {
        setTracking(payload);
        setForm(trackingForm(payload, draft?.data || {}));
      },
    });
    return cancel;
  }, [opened, jobId, job?.country_code, run, cancel, loadDraftHook]);

  // Debounced autosave effect (write happens in useDraft; this only flips the indicator)
  useEffect(() => {
    if (!jobId || !tracking || loading || saving) return undefined;
    const isDirty = JSON.stringify({ ...form, note: note.trim() }) !== JSON.stringify(trackingForm(tracking));

    if (isDirty) {
      const timer = window.setTimeout(() => {
        setDraftSaved(true);
      }, 500);
      return () => window.clearTimeout(timer);
    }
    return undefined;
  }, [jobId, tracking, loading, saving, form, note]);

  const discardDraft = () => {
    if (!jobId || !tracking) return;
    clearDraftHook();
    setDraftSaved(false);
    setForm(trackingForm(tracking));
  };

  const handleAddContact = () => {
    if (!newContact.name.trim()) return;
    setField('contacts', (current) => [...current, { ...newContact, name: newContact.name.trim() }]);
    setNewContact({ name: '', role: '', email: '', phone: '', linkedin: '' });
    setShowAddContact(false);
  };

  const handleRemoveContact = (index) => {
    setField('contacts', (current) => current.filter((_, i) => i !== index));
  };

  const handleAddInterview = () => {
    if (!newInterview.round.trim()) return;
    setField('interviews', (current) => [...current, { ...newInterview, round: newInterview.round.trim(), completed: false }]);
    setNewInterview({ round: '', scheduled_at: '', interviewer: '', location_or_link: '', notes: '' });
    setShowAddInterview(false);
  };

  const handleToggleInterviewCompleted = (index) => {
    setField('interviews', (current) => current.map((item, i) => i === index ? { ...item, completed: !item.completed } : item));
  };

  const handleRemoveInterview = (index) => {
    setField('interviews', (current) => current.filter((_, i) => i !== index));
  };

  const save = () => {
    if (!jobId || (!nextAction.trim() && dueAt)) {
      setError('Add a next action before setting a due date.');
      return null;
    }
    const body = {
      next_action: nextAction.trim() || null,
      next_action_due_at: nextAction.trim() && dueAt ? dueAt : null,
      contact_route: contactRoute.trim() || null,
      resume_variant: resumeVariant.trim() || null,
      note: note.trim() || null,
      contacts: contacts,
      interviews: interviews,
    };
    if (appliedAt) {
      body.applied_at = new Date(`${appliedAt}T00:00:00`).toISOString();
    }
    return mutate('Could not save application tracking.', `/api/applications/${encodeURIComponent(jobId)}/tracking?country=${encodeURIComponent(job?.country_code || 'UK')}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }, {
      setBusy: setSaving, setError,
      onSuccess: (payload) => {
        setTracking(payload);
        setField('note', '');
        clearDraftHook();
        setDraftSaved(false);
        onSaved?.(payload);
        onClose();
      },
    });
  };

  const events = Array.isArray(tracking?.status_history) ? tracking.status_history.slice().reverse() : [];
  const hasConfirmedSubmission = Array.isArray(tracking?.status_history) && tracking.status_history.some((event) =>
    event?.status === 'SUBMITTED' && event?.source === 'mission_control_ui'
    && String(event?.note || '').toLowerCase().includes('user confirmed submission in mission control')
    && !event?.superseded_by
  );

  const recordResponse = () => {
    if (!hasConfirmedSubmission || !jobId) return null;
    return mutate('Could not record recruiter response.', `/api/applications/${encodeURIComponent(jobId)}/responses`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ confirmed_response: true, note: responseNote.trim() || null }),
    }, {
      setBusy: setRecordingResponse, setError,
      onSuccess: (payload) => {
        setTracking(payload);
        setResponseNote('');
        return onSaved?.(payload);
      },
    });
  };

  const correctResponse = () => {
    if (!correctingResponse || !responseCorrectionReason.trim()) {
      setError('Explain why this response event is incorrect.');
      return null;
    }
    return mutate('Could not correct the response event.', `/api/applications/${encodeURIComponent(jobId)}/responses/${encodeURIComponent(correctingResponse.event_id)}/correction`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ reason: responseCorrectionReason.trim() }),
    }, {
      setBusy: setSaving, setError,
      onSuccess: (payload) => {
        setTracking(payload);
        setCorrectingResponse(null);
        setResponseCorrectionReason('');
        return onSaved?.(payload);
      },
    });
  };

  const correctEvent = () => {
    if (!correctingEvent || !correctionReason.trim()) {
      setError('Choose the correct stage and explain what was wrong.');
      return null;
    }
    return mutate('Could not correct the event.', `/api/applications/${encodeURIComponent(jobId)}/events/correction?country=${encodeURIComponent(job?.country_code || 'UK')}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ event_id: correctingEvent.event_id, corrected_status: correctedStatus, reason: correctionReason.trim() }),
    }, {
      setBusy: setSaving, setError,
      onSuccess: (payload) => {
        setTracking(payload);
        setCorrectingEvent(null);
        setCorrectionReason('');
        return onSaved?.(payload);
      },
    });
  };

  return (
    <Modal opened={opened} onClose={() => !saving && onClose()} onExitTransitionEnd={onFocusReturn} returnFocus={false} centered size="lg" title="Application follow-through">
      <Stack gap="md" className="application-tracker-form">
        <div className="application-tracker-identity">
          <Text size="sm" fw={600} className="role-file-company">{job?.company || tracking?.company || 'Employer unlisted'}</Text>
          <Text component="h2" className="application-tracker-role">{job?.title || tracking?.title || 'Tracked role'}</Text>
          {tracking?.status && <Badge color={getApplicationStatusMeta(tracking.status).color} variant="light">{getApplicationStatusMeta(tracking.status).label}</Badge>}
        </div>
        <ModalError error={error} title="Could not save tracking" />
        {hasRestoredDraft && (
          <AppFeedback tone="info" title="Restored unsaved draft">
            <Group justify="space-between" align="center" wrap="wrap">
              <Text size="xs">
                Recovered unsaved edits from {draftSavedAt ? new Date(draftSavedAt).toLocaleTimeString() : 'earlier'}.
              </Text>
              <Button size="xs" variant="default" onClick={discardDraft}>
                Discard draft
              </Button>
            </Group>
          </AppFeedback>
        )}
        {draftSaved && !hasRestoredDraft && (
          <Text size="xs" c="dimmed" ta="right">Draft autosaved locally</Text>
        )}
        {loading ? <Group justify="center" py="lg"><Loader size="sm" /><Text size="sm" c="dimmed">Loading application history…</Text></Group> : (
          <>
            <div className="application-tracker-next">
            <TextInput
              label="Next action"
              placeholder="For example: Follow up with recruiter"
              value={nextAction}
              onChange={(event) => {
                const value = event.currentTarget.value;
                setField('nextAction', value);
                if (!value.trim()) setField('dueAt', '');
              }}
              maxLength={500}
            />
            <TextInput label="Due date" type="date" value={dueAt} onChange={(event) => setField('dueAt', event.currentTarget.value)} disabled={!nextAction.trim()} />
            </div>

            <Group grow align="flex-start">
              <TextInput label="Contact / referral route" placeholder="Recruiter, referral, employer ATS…" value={contactRoute} onChange={(event) => setField('contactRoute', event.currentTarget.value)} maxLength={300} />
              <TextInput label="Resume version" placeholder="Backend platform · Sep 2026" value={resumeVariant} onChange={(event) => setField('resumeVariant', event.currentTarget.value)} maxLength={300} />
            </Group>

            <TextInput
              label="Historical applied date"
              placeholder="YYYY-MM-DD"
              type="date"
              value={appliedAt}
              onChange={(event) => setField('appliedAt', event.currentTarget.value)}
              description="Record actual date when you submitted this application outside Job Search."
            />

            <Divider label="Recruiter responses" labelPosition="left" />
            <Stack gap="xs">
              <Text size="xs" c="dimmed">This records a response milestone; it does not change the application stage.</Text>
              {!hasConfirmedSubmission && <Text size="xs" c="dimmed">Confirm a submitted application before recording a response.</Text>}
              <Textarea size="xs" label="Response note (optional)" value={responseNote} onChange={(event) => setResponseNote(event.currentTarget.value)} maxLength={1000} minRows={1} />
              <Group justify="flex-end">
                <Button size="xs" color={JOB_ACTION_COLORS.track} variant="light" onClick={recordResponse} loading={recordingResponse} disabled={!hasConfirmedSubmission}>Record response received</Button>
              </Group>
            </Stack>

            <Divider label="Interview rounds" labelPosition="left" />
            <Stack gap="xs">
              {interviews.length === 0 ? (
                <Text size="xs" c="dimmed">No interview rounds scheduled yet.</Text>
              ) : (
                interviews.map((iv, idx) => (
                  <Group component={Paper} withBorder key={idx} justify="space-between" p="xs">
                    <div>
                      <Group gap="xs">
                        <Checkbox checked={Boolean(iv.completed)} onChange={() => handleToggleInterviewCompleted(idx)} label={<Text size="sm" fw={600} td={iv.completed ? 'line-through' : undefined}>{iv.round}</Text>} />
                        {iv.scheduled_at && <Badge size="xs" variant="light"><Calendar size={10} style={{ marginRight: 3 }} />{iv.scheduled_at}</Badge>}
                      </Group>
                      {iv.interviewer && <Text size="xs" c="dimmed" mt={2}>Interviewer: {iv.interviewer}</Text>}
                      {iv.location_or_link && <Text size="xs" c="dimmed">Link: {iv.location_or_link}</Text>}
                      {iv.notes && <Text size="xs" mt={2}>{iv.notes}</Text>}
                    </div>
                    <Button size="compact-xs" color="red" variant="subtle" aria-label={`Remove interview round ${iv.round}`} onClick={() => handleRemoveInterview(idx)}><Trash2 size={13} /></Button>
                  </Group>
                ))
              )}
              {showAddInterview ? (
                <Stack component={Paper} withBorder gap="xs" p="xs">
                  <TextInput size="xs" label="Round name" placeholder="Recruiter screen, System design..." value={newInterview.round} onChange={(e) => setNewInterview({ ...newInterview, round: e.target.value })} required />
                  <Group grow>
                    <TextInput size="xs" label="Date / Time" type="datetime-local" value={newInterview.scheduled_at} onChange={(e) => setNewInterview({ ...newInterview, scheduled_at: e.target.value })} />
                    <TextInput size="xs" label="Interviewer" placeholder="Name or title" value={newInterview.interviewer} onChange={(e) => setNewInterview({ ...newInterview, interviewer: e.target.value })} />
                  </Group>
                  <TextInput size="xs" label="Link / Location" placeholder="Zoom / Google Meet URL" value={newInterview.location_or_link} onChange={(e) => setNewInterview({ ...newInterview, location_or_link: e.target.value })} />
                  <Textarea size="xs" label="Preparation / Notes" value={newInterview.notes} onChange={(e) => setNewInterview({ ...newInterview, notes: e.target.value })} minRows={1} />
                  <Group justify="flex-end" gap="xs">
                    <Button size="xs" variant="default" onClick={() => setShowAddInterview(false)}>Cancel</Button>
                    <Button size="xs" onClick={handleAddInterview} disabled={!newInterview.round.trim()}>Add round</Button>
                  </Group>
                </Stack>
              ) : (
                <Button size="xs" variant="subtle" leftSection={<Plus size={13} />} onClick={() => setShowAddInterview(true)}>Add interview event</Button>
              )}
            </Stack>

            <Divider label="Company & recruiter contacts" labelPosition="left" />
            <Stack gap="xs">
              {contacts.length === 0 ? (
                <Text size="xs" c="dimmed">No specific contacts recorded yet.</Text>
              ) : (
                contacts.map((c, idx) => (
                  <Group component={Paper} withBorder key={idx} justify="space-between" p="xs">
                    <div>
                      <Group gap="xs">
                        <Text size="sm" fw={600}><User size={12} style={{ marginRight: 4, verticalAlign: 'middle' }} />{c.name}</Text>
                        {c.role && <Badge size="xs" variant="light">{c.role}</Badge>}
                      </Group>
                      {c.email && <Text size="xs" c="dimmed"><Mail size={10} style={{ marginRight: 3, verticalAlign: 'middle' }} />{c.email}</Text>}
                      {c.phone && <Text size="xs" c="dimmed"><Phone size={10} style={{ marginRight: 3, verticalAlign: 'middle' }} />{c.phone}</Text>}
                    </div>
                    <Button size="compact-xs" color="red" variant="subtle" aria-label={`Remove contact ${c.name}`} onClick={() => handleRemoveContact(idx)}><Trash2 size={13} /></Button>
                  </Group>
                ))
              )}
              {showAddContact ? (
                <Stack component={Paper} withBorder gap="xs" p="xs">
                  <Group grow>
                    <TextInput size="xs" label="Contact name" placeholder="Jane Doe" value={newContact.name} onChange={(e) => setNewContact({ ...newContact, name: e.target.value })} required />
                    <TextInput size="xs" label="Role" placeholder="Technical Recruiter" value={newContact.role} onChange={(e) => setNewContact({ ...newContact, role: e.target.value })} />
                  </Group>
                  <Group grow>
                    <TextInput size="xs" label="Email" placeholder="jane@example.com" value={newContact.email} onChange={(e) => setNewContact({ ...newContact, email: e.target.value })} />
                    <TextInput size="xs" label="Phone" placeholder="+44 ..." value={newContact.phone} onChange={(e) => setNewContact({ ...newContact, phone: e.target.value })} />
                  </Group>
                  <TextInput size="xs" label="LinkedIn / Profile URL" value={newContact.linkedin} onChange={(e) => setNewContact({ ...newContact, linkedin: e.target.value })} />
                  <Group justify="flex-end" gap="xs">
                    <Button size="xs" variant="default" onClick={() => setShowAddContact(false)}>Cancel</Button>
                    <Button size="xs" onClick={handleAddContact} disabled={!newContact.name.trim()}>Add contact</Button>
                  </Group>
                </Stack>
              ) : (
                <Button size="xs" variant="subtle" leftSection={<Plus size={13} />} onClick={() => setShowAddContact(true)}>Add contact</Button>
              )}
            </Stack>

            <Divider label="Notes & Activity" labelPosition="left" />
            <Textarea label="Add a note to the timeline" placeholder="Interview details, recruiter reply, reason for a decision…" value={note} onChange={(event) => setField('note', event.currentTarget.value)} minRows={2} maxRows={5} maxLength={4000} />
            {events.length > 0 && (
              <Stack gap={6}>
                <Text size="sm" fw={700}>Recent activity</Text>
                {events.map((event, index) => (
                  <Group key={`${event.at || 'event'}-${index}`} justify="space-between" align="flex-start" wrap="nowrap" gap="sm">
                    <div>
                      <Text size="sm" fw={600}>
                        {event.event_type === 'recruiter_response' ? 'Recruiter response received' : event.event_type === 'recruiter_response_correction' ? 'Response correction' : event.event_type === 'correction' ? 'Correction: ' : ''}{event.event_type?.startsWith('recruiter_response') ? '' : getApplicationStatusMeta(event.status).label}
                        {event.superseded_by ? ' · corrected' : ''}
                      </Text>
                      {event.note && <Text size="xs" c="dimmed">{event.note}</Text>}
                      {event.correction_reason && <Text size="xs" c="dimmed">Correction reason: {event.correction_reason}</Text>}
                    </div>
                    <Group gap="xs" wrap="nowrap">
                      <Text size="xs" c="dimmed" ta="right">{event.at ? new Date(event.at).toLocaleDateString() : ''}</Text>
                      {event.event_type === 'recruiter_response' && !event.superseded_by && (
                        <Button size="compact-xs" variant="subtle" onClick={() => {
                          setCorrectingResponse(event);
                          setResponseCorrectionReason('');
                        }}>Correct response</Button>
                      )}
                      {event.status && event.event !== 'tracking_updated' && event.event_type !== 'correction' && event.event_type !== 'recruiter_response' && !event.superseded_by && (
                        <Button size="compact-xs" variant="subtle" onClick={() => {
                          setCorrectingEvent(event);
                          setCorrectedStatus(event.status === 'SUBMITTED' ? 'SHORTLISTED' : 'NOT_APPLIED');
                          setCorrectionReason('');
                        }}>Correct</Button>
                      )}
                    </Group>
                  </Group>
                ))}
                {correctingResponse && (
                  <Stack component={Paper} withBorder gap="xs" p="sm">
                    <Text size="sm" fw={600}>Remove this response from outcome metrics?</Text>
                    <Textarea label="Why is this response event incorrect?" value={responseCorrectionReason} onChange={(event) => setResponseCorrectionReason(event.currentTarget.value)} minRows={2} maxRows={4} maxLength={1000} />
                    <Group justify="flex-end">
                      <Button size="xs" variant="default" onClick={() => setCorrectingResponse(null)} disabled={saving}>Cancel</Button>
                      <Button size="xs" color="red" onClick={correctResponse} loading={saving}>Save correction</Button>
                    </Group>
                  </Stack>
                )}
                {correctingEvent && (
                  <Stack component={Paper} withBorder gap="xs" p="sm">
                    <Text size="sm" fw={600}>Correct “{String(correctingEvent.status).replaceAll('_', ' ').toLowerCase()}”</Text>
                    <Select
                      label="Correct stage"
                      data={APPLICATION_EVENT_STATUSES}
                      value={correctedStatus}
                      onChange={(value) => value && setCorrectedStatus(value)}
                    />
                    <Textarea label="Why is this event incorrect?" value={correctionReason} onChange={(event) => setCorrectionReason(event.currentTarget.value)} minRows={2} maxRows={4} maxLength={1000} />
                    <Group justify="flex-end">
                      <Button size="xs" variant="default" onClick={() => setCorrectingEvent(null)} disabled={saving}>Cancel</Button>
                      <Button size="xs" onClick={correctEvent} loading={saving}>Save correction</Button>
                    </Group>
                  </Stack>
                )}
              </Stack>
            )}
          </>
        )}
        <Group justify="flex-end" className="application-tracker-footer">
          <Button variant="default" onClick={onClose} disabled={saving}>Cancel</Button>
          <Button color={JOB_ACTION_COLORS.track} onClick={save} loading={saving} disabled={loading}>Save tracking</Button>
        </Group>
      </Stack>
    </Modal>
  );
}
