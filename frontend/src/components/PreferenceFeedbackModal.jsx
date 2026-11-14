import { useEffect, useState } from 'react';
import { Button, Group, Modal, Select, SegmentedControl, Stack, Text, TextInput } from '@mantine/core';
import AppFeedback from './AppFeedback';
import { useRequestMutation, useQueryRequest } from '../hooks/useRequests';
import { ModalError } from '../hooks/useModal';

export default function PreferenceFeedbackModal({ opened, onClose, jobs = [] }) {
  const [jobId, setJobId] = useState('');
  const [outcome, setOutcome] = useState('saved');
  const [category, setCategory] = useState('domain');
  const [term, setTerm] = useState('');
  const [reason, setReason] = useState('');
  const [proposal, setProposal] = useState(null);
  const [rules, setRules] = useState([]);
  const { run, cancel } = useQueryRequest();
  const { mutate, busy, error, setError } = useRequestMutation();
  const job = jobs.find((item) => String(item.job_id || item.id) === jobId);
  const payload = () => ({ job_id: job?.job_id || job?.id, company: job?.company, title: job?.title, outcome, category, term, reason });
  useEffect(() => {
    if (!opened) return undefined;
    setProposal(null); setError(''); setRules([]);
    void run('Could not load preferences.', { url: '/api/preference-feedback' }, {
      setError, onSuccess: (data) => setRules(data.rules || []),
    });
    return cancel;
  }, [opened, run, cancel, setError]);
  const preview = () => mutate('Could not create proposal.', '/api/preference-feedback/propose', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload()) }, { onSuccess: setProposal, setBusy: () => {}, setError });
  const approve = () => mutate('Could not save this preference.', '/api/preference-feedback/approve', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload()) }, { onSuccess: (data) => { setRules(data.rules || []); setProposal(null); setTerm(''); setReason(''); }, setBusy: () => {}, setError });
  const reset = () => mutate('Could not reset preferences.', '/api/preference-feedback', { method: 'DELETE' }, { onSuccess: (data) => { setRules(data.rules || []); setProposal(null); }, setBusy: () => {}, setError });
  return <Modal opened={opened} onClose={onClose} title="Explicit preference feedback" centered size="md" closeOnEscape={!busy} closeOnClickOutside={!busy} withCloseButton={!busy}>
    <Stack>
      <Text size="sm" c="dimmed">Tell Job Search Workspace why you saved or passed a role. Suggestions only affect Opportunity Map ordering after you approve them. They never change eligibility or sponsorship gates.</Text>
      <Select disabled={busy} label="Role" placeholder="Choose a role currently in the pipeline" data={jobs.map((item) => ({ value: String(item.job_id || item.id), label: `${item.company} — ${item.title}` }))} value={jobId || null} onChange={(value) => { setJobId(value || ''); setProposal(null); }} searchable />
      <SegmentedControl disabled={busy} value={outcome} onChange={(value) => { setOutcome(value); setProposal(null); }} data={[{ label: 'Saved', value: 'saved' }, { label: 'Passed', value: 'passed' }]} />
      <SegmentedControl disabled={busy} value={category} onChange={(value) => { setCategory(value); setProposal(null); }} data={[{ label: 'Domain', value: 'domain' }, { label: 'Language', value: 'language' }]} />
      <TextInput disabled={busy} label="Preference term" placeholder={category === 'domain' ? 'Distributed systems' : 'Java'} value={term} onChange={(event) => { setTerm(event.currentTarget.value); setProposal(null); }} maxLength={100} />
      <TextInput disabled={busy} label="Why?" placeholder="The role’s responsibilities fit my experience" value={reason} onChange={(event) => { setReason(event.currentTarget.value); setProposal(null); }} maxLength={250} />
      {proposal && <AppFeedback tone="info" title={`Proposed: ${proposal.proposed_decision} ${proposal.term}`}>
        <Text size="xs">Current: {proposal.current_decision || 'no rule'} → {proposal.proposed_decision}. {proposal.effect}</Text>
      </AppFeedback>}
      {rules.length > 0 && <AppFeedback tone="info" title={`Approved rules (${rules.length})`}>{rules.map((rule) => `${rule.decision} ${rule.term} — ${rule.reason}`).join(' · ')}</AppFeedback>}
      <ModalError error={error} title="Preference update failed" />
      <Group justify="space-between"><Button variant="subtle" color="red" onClick={reset} disabled={busy || !rules.length}>Reset approved rules</Button><Group>
        <Button variant="default" onClick={onClose} disabled={busy}>Close</Button>
        {!proposal ? <Button onClick={preview} loading={busy} disabled={!job || !term.trim() || !reason.trim()}>Preview change</Button> : <Button onClick={approve} loading={busy}>Approve rule</Button>}
      </Group></Group>
    </Stack>
  </Modal>;
}
