import { useEffect, useState } from 'react';
import {
  Alert,
  Anchor,
  Button,
  Group,
  Modal,
  SegmentedControl,
  Stack,
  Text,
  Textarea,
} from '@mantine/core';
import { ExternalLink, RefreshCw, Sparkles } from 'lucide-react';
import { getJobId } from '../utils/jobPresentation';
import { useQueryRequest } from '../hooks/useRequests';
import { ModalError, useDraft } from '../hooks/useModal';

export default function OutreachComposer({ job, onClose }) {
  const [recipient, setRecipient] = useState('recruiter');
  const [channel, setChannel] = useState('linkedin');
  const [message, setMessage] = useState('');
  const { run, cancel } = useQueryRequest();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [copied, setCopied] = useState(false);
  const [requestKey, setRequestKey] = useState(0);
  const jobId = getJobId(job);

  const draftValue = message.trim() ? { message, recipient, channel } : null;
  const { load: loadDraftHook, clear: clearDraftHook, restored: hasRestoredDraft, savedAt: draftSavedAt } = useDraft(jobId ? `draft_outreach_${jobId}` : 'draft_outreach_none', draftValue, { enabled: Boolean(jobId) && !loading });
  const [draftSaved, setDraftSaved] = useState(false);

  useEffect(() => {
    if (!job) return undefined;
    // Check for existing draft on initial load
    if (requestKey === 0) {
      const draft = loadDraftHook();
      if (draft?.data?.message) {
        setMessage(draft.data.message);
        if (draft.data.recipient) setRecipient(draft.data.recipient);
        if (draft.data.channel) setChannel(draft.data.channel);
        return undefined;
      }
    }

    void run('Could not generate an outreach draft.', {
      url: '/api/outreach/generate',
      options: {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          job_id: jobId,
          channel: channel === 'linkedin' ? 'LinkedIn' : 'Email',
          recipient_role: recipient === 'recruiter' ? 'Technical Recruiter' : 'Hiring Manager',
          country: job.country_code || undefined,
        }),
      },
    }, {
      setLoading, setError, onSuccess: (data) => setMessage(data.outreach_text || ''),
    });
    return cancel;
  }, [job, recipient, channel, requestKey, jobId, run, cancel, loadDraftHook]);

  // Debounced autosave effect
  useEffect(() => {
    if (!jobId || !message.trim() || loading) return undefined;
    const timer = window.setTimeout(() => setDraftSaved(true), 500);
    return () => window.clearTimeout(timer);
  }, [jobId, message, recipient, channel, loading]);

  const discardDraft = () => {
    if (!jobId) return;
    clearDraftHook();
    setDraftSaved(false);
    setRequestKey((k) => k + 1);
  };

  const isLinkedIn = channel === 'linkedin';
  const maxChars = isLinkedIn ? 300 : 2000;
  const remote = job?.country_code === 'REMOTE' || job?.track === 'GLOBAL_REMOTE';
  const place = remote ? 'remote' : (job?.country_code || 'uk').toLowerCase();
  const searchTerms = recipient === 'recruiter' ? 'technical recruiter' : 'engineering manager';
  const peopleUrl = `https://www.linkedin.com/search/results/people/?keywords=${encodeURIComponent(`${job?.company || ''} ${searchTerms} ${place}`)}`;

  const copyMessage = async () => {
    try {
      await navigator.clipboard.writeText(message);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch (copyError) {
      setError(copyError.message || 'Clipboard access was denied.');
    }
  };

  return (
    <Modal
      opened={Boolean(job)}
      onClose={onClose}
      centered
      size="lg"
      title={<Group gap="sm"><Sparkles size={18} /><Text fw={700}>Outreach draft</Text></Group>}
    >
      {job && (
        <Stack gap="md">
          <Text size="sm" c="dimmed">{job.title} · {job.company}</Text>

          <Group grow align="flex-start">
            <Stack gap={6}>
              <Text size="xs" fw={700} tt="uppercase" c="dimmed">Write to</Text>
              <SegmentedControl
                fullWidth
                value={recipient}
                onChange={setRecipient}
                data={[
                  { label: 'Recruiter', value: 'recruiter' },
                  { label: 'Hiring manager', value: 'hiring_manager' },
                ]}
              />
            </Stack>
            <Stack gap={6}>
              <Text size="xs" fw={700} tt="uppercase" c="dimmed">Format</Text>
              <SegmentedControl
                fullWidth
                value={channel}
                onChange={setChannel}
                data={[
                  { label: 'LinkedIn · 300 chars', value: 'linkedin' },
                  { label: 'Email', value: 'email' },
                ]}
              />
            </Stack>
          </Group>

          <Anchor href={peopleUrl} target="_blank" rel="noreferrer" size="sm">
            Find a {searchTerms} at {job.company} <ExternalLink size={13} />
          </Anchor>

          {hasRestoredDraft && (
            <Alert color="blue" title="Restored unsaved draft">
              <Group justify="space-between" align="center" wrap="wrap">
                <Text size="xs">
                  Recovered unsaved draft from {draftSavedAt ? new Date(draftSavedAt).toLocaleTimeString() : 'earlier'}.
                </Text>
                <Button size="xs" variant="default" onClick={discardDraft}>
                  Discard draft
                </Button>
              </Group>
            </Alert>
          )}
          {draftSaved && !hasRestoredDraft && (
            <Text size="xs" c="dimmed" ta="right">Draft autosaved locally</Text>
          )}

          <ModalError error={error} title="Draft failed" />
          <Textarea
            label="Draft"
            description="Review every claim and edit the message before sending."
            value={message}
            onChange={(event) => { setMessage(event.currentTarget.value); setCopied(false); }}
            minRows={isLinkedIn ? 6 : 10}
            maxRows={16}
            autosize
            disabled={loading}
            rightSection={null}
          />
          <Group justify="space-between">
            <Text size="xs" c={message.length > maxChars ? 'red' : 'dimmed'}>
              {message.length.toLocaleString()} / {maxChars.toLocaleString()} characters
            </Text>
            <Group gap="xs">
              <Button variant="default" leftSection={<RefreshCw size={14} />} onClick={() => {
                setRequestKey((value) => value + 1);
                setError('');
              }} loading={loading}>
                Regenerate
              </Button>
              <Button onClick={copyMessage} disabled={!message || loading}>
                {copied ? 'Copied' : 'Copy draft'}
              </Button>
            </Group>
          </Group>
        </Stack>
      )}
    </Modal>
  );
}
