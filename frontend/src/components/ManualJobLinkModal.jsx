import IntakeSteps from './IntakeSteps';
import { useEffect, useState } from 'react';
import { Button, Checkbox, Group, Modal, Select, Stack, Text, TextInput, Textarea, SegmentedControl } from '@mantine/core';
import { Link2 } from 'lucide-react';
import AppFeedback from './AppFeedback';
import { useRequestMutation, useQueryRequest } from '../hooks/useRequests';
import { ModalError, useDraft } from '../hooks/useModal';

export default function ManualJobLinkModal({ opened, onClose, countries, defaultCountry, onImported }) {
  const [countryCode, setCountryCode] = useState(defaultCountry || 'UK');
  const [url, setUrl] = useState('');
  const [fields, setFields] = useState(null);
  const [alreadyApplied, setAlreadyApplied] = useState(false);
  const [intakeMode, setIntakeMode] = useState('single');
  const [bulkText, setBulkText] = useState('');
  const [bulkResults, setBulkResults] = useState(null);
  const [captureText, setCaptureText] = useState('');
  const { run, cancel } = useQueryRequest();
  const [previewLoading, setPreviewLoading] = useState(false);
  const [bulkLoading, setBulkLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const { mutate } = useRequestMutation();

  const draftValue = (url.trim() || fields) ? { countryCode, url, fields, alreadyApplied, intakeMode } : null;
  const { load: loadDraftHook, clear: clearDraftHook, restored: hasRestoredDraft, savedAt: draftSavedAt } = useDraft('draft_manual_import_link', draftValue, { enabled: opened && !saving });
  const [draftSaved, setDraftSaved] = useState(false);

  useEffect(() => {
    if (!opened || saving) return undefined;
    if (url.trim() || fields) {
      const timer = window.setTimeout(() => setDraftSaved(true), 500);
      return () => window.clearTimeout(timer);
    }
    setDraftSaved(false);
    return undefined;
  }, [opened, saving, url, fields]);

  useEffect(() => {
    if (!opened) return;
    const draft = loadDraftHook();
    if (draft?.data && (draft.data.url || draft.data.fields)) {
      if (draft.data.countryCode) setCountryCode(draft.data.countryCode);
      if (draft.data.url) setUrl(draft.data.url);
      if (draft.data.fields) setFields(draft.data.fields);
      if (draft.data.alreadyApplied != null) setAlreadyApplied(draft.data.alreadyApplied);
      if (['single', 'text'].includes(draft.data.intakeMode)) setIntakeMode(draft.data.intakeMode);
    }
  }, [opened, loadDraftHook]);

  const discardDraft = () => {
    cancelPreview();
    clearDraftHook();
    setDraftSaved(false);
    reset();
  };
  const update = (key, value) => setFields((current) => ({ ...current, [key]: value }));
  const cancelPreview = () => { cancel(); setPreviewLoading(false); setBulkLoading(false); };
  const reset = () => { setUrl(''); setFields(null); setAlreadyApplied(false); setError(''); setPreviewLoading(false); setSaving(false); setBulkText(''); setBulkResults(null); setCaptureText(''); setIntakeMode('single'); };
  const close = () => { if (saving) return; cancelPreview(); reset(); onClose(); };
  const enterManually = () => {
    cancelPreview();
    setFields({ apply_url: url.trim(), original_apply_url: url.trim(), company: '', title: '', description: '', location: '', extracted: false, extraction_status: 'failed', extraction_message: 'Enter and verify the job details manually.' });
  };
  const preview = () => run('Could not read this job link. Enter the details manually.', {
    url: '/api/jobs/import/link/preview',
    options: {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ country_code: countryCode, apply_url: url.trim() }),
    },
  }, {
    setLoading: setPreviewLoading, setError,
    onSuccess: (data) => { setUrl(data.apply_url || url.trim()); setFields(data); },
    onError: () => setFields({ apply_url: url.trim(), original_apply_url: url.trim(), company: '', title: '', description: '', location: '', extracted: false, extraction_status: 'failed', extraction_message: 'Automatic reading failed. Enter and verify the job details manually.' }),
  });
  const previewBulk = () => {
    const urls = [...new Set(bulkText.split(/[\r\n\s,]+/).map((item) => item.trim()).filter(Boolean))];
    if (!urls.length) return null;
    if (urls.length > 20) { setError('Preview up to 20 links at a time.'); return null; }
    cancelPreview();
    setBulkResults(null);
    return run('Could not preview these links.', {
      url: '/api/jobs/import/link/bulk-preview',
      options: {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ country_code: countryCode, urls }),
      },
    }, { setLoading: setBulkLoading, setError, onSuccess: setBulkResults });
  };
  const previewCapture = () => {
    cancelPreview();
    return run('Could not read pasted job details.', {
      url: '/api/jobs/capture/preview',
      options: {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ country_code: countryCode, pasted_text: captureText, apply_url: url.trim() || null }),
      },
    }, {
      setLoading: setPreviewLoading, setError,
      onSuccess: (data) => setFields({ ...data, captureText: true, extraction_status: data.title && data.company ? 'complete' : 'partial' }),
    });
  };
  const reviewBulkItem = (item) => {
    if (!item?.ok || !item.preview) return;
    setUrl(item.preview.apply_url || item.url);
    setFields(item.preview);
    setIntakeMode('single');
  };
  const enterBulkItemManually = (item) => {
    if (item?.ok) return reviewBulkItem(item);
    setUrl(item.url);
    setFields({ apply_url: item.url, original_apply_url: item.url, company: '', title: '', description: '', location: '', extracted: false, extraction_status: 'failed', extraction_message: `${item.error || 'Automatic reading failed.'} Enter and verify the details manually.` });
    setIntakeMode('single');
  };
  const save = () => {
    if (!fields) return null;
    return mutate('Could not save this job.', fields.captureText ? '/api/jobs/capture/import' : '/api/jobs/import/link', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(fields.captureText ? { country_code: countryCode, apply_url: fields.apply_url || url || null, company: fields.company, title: fields.title, description: fields.description, location: fields.location, requisition_id: fields.requisition_id || null } : { country_code: countryCode, apply_url: fields.apply_url || url, original_apply_url: fields.original_apply_url || url, company: fields.company, title: fields.title,
        metadata_source: fields.metadata_source,
        description: fields.description, location: fields.location, requisition_id: fields.requisition_id, already_applied: alreadyApplied }),
    }, {
      setBusy: setSaving, setError,
      onSuccess: (data) => { clearDraftHook(); reset(); onClose(); return onImported?.(data); },
    });
  };
  return (
    <Modal opened={opened} onClose={close} title="Add a job" centered size="lg">
      <Stack gap="md">
        <IntakeSteps source="Add posting" review="Review details" reviewing={Boolean(fields || bulkResults)} />
        <SegmentedControl aria-label="How to add a job" value={intakeMode} onChange={(value) => { cancelPreview(); setIntakeMode(value); setFields(null); setBulkResults(null); setError(''); }} data={[{ label: 'One link', value: 'single' }, { label: 'Paste job text', value: 'text' }, { label: 'Multiple links', value: 'bulk' }]} />
        {hasRestoredDraft && (
          <AppFeedback tone="info" title="Restored unsaved draft">
            <Group justify="space-between" align="center" wrap="wrap">
              <Text size="xs">
                Recovered unsaved fields from {draftSavedAt ? new Date(draftSavedAt).toLocaleTimeString() : 'earlier'}.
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
        <Select label="Market" data={countries.map((item) => ({ value: item.code, label: item.name }))}
          value={countryCode} onChange={(value) => { cancelPreview(); setCountryCode(value || 'UK'); setFields(null); setBulkResults(null); }} searchable allowDeselect={false} />
        {(intakeMode === 'single' || intakeMode === 'text') && <TextInput required={intakeMode === 'single'} label={intakeMode === 'text' ? 'Job posting URL (optional)' : 'Job posting URL'} placeholder="https://jobs.example.com/roles/123" value={url}
          onChange={(event) => { cancelPreview(); setUrl(event.currentTarget.value); setFields(null); setError(''); }} leftSection={<Link2 size={15} />} />
        }
        {intakeMode === 'text' && !fields && <Textarea label="Paste job posting text" description="Paste at least 20 characters from the posting. Review the suggested fields before saving." minRows={7} maxRows={12} maxLength={20000} value={captureText} onChange={(event) => setCaptureText(event.currentTarget.value)} />}
        {intakeMode === 'bulk' && <>
          <Textarea label="Job posting links" description="Paste one URL per line (up to 20). Each link is previewed independently." minRows={5} maxRows={10} value={bulkText} onChange={(event) => { cancelPreview(); setBulkText(event.currentTarget.value); setBulkResults(null); }} placeholder="https://jobs.example.com/role/123" />
          {bulkResults && <Stack gap="xs">
            <Text size="sm" fw={600}>Previewed {bulkResults.requested_count}: {bulkResults.complete_count} complete, {bulkResults.partial_count} partial, {bulkResults.needs_manual_count} need manual review.</Text>
            {bulkResults.results.map((item, index) => <AppFeedback key={`${item.url}-${index}`} tone={item.ok ? (item.preview.extraction_status === 'complete' ? 'success' : 'warning') : 'error'} title={item.ok ? `${item.preview.company} — ${item.preview.title || 'Title not found'}${item.preview.cache_age_label ? ` · ${item.preview.cache_age_label}` : ''}` : 'Could not read this link'}>
              <Group justify="space-between" wrap="nowrap" align="flex-start">
                <Text size="xs" style={{ overflowWrap: 'anywhere' }}>{item.url}{!item.ok && ` — ${item.error}`}</Text>
                <Button size="xs" variant="light" onClick={() => enterBulkItemManually(item)}>{item.ok ? 'Review details' : 'Enter manually'}</Button>
              </Group>
            </AppFeedback>)}
          </Stack>}
        </>}
        {fields && (intakeMode === 'single' || intakeMode === 'text') && <>
          <AppFeedback
            tone={fields.extraction_status === 'complete' ? 'success' : 'warning'}
            title={fields.extraction_status === 'complete' ? 'Details extracted — review before saving' : fields.extraction_status === 'partial' ? 'Some details extracted — review missing fields' : 'Could not extract job details'}
          >
            {fields.extraction_message || (fields.extracted
              ? 'Review all fields before saving. Posting status, fit, and sponsorship remain unverified.'
              : 'Add the details manually; the URL will still be stored as unverified.')}
          </AppFeedback>
          {fields.cached && <Text size="xs" c="dimmed">Preview reused from the local cache: {fields.cache_age_label}. Read the link again to refresh it.</Text>}
          {fields.original_apply_url && <Text size="xs" c="dimmed" style={{ overflowWrap: 'anywhere' }}>Original link: {fields.original_apply_url}</Text>}
          {fields.captureText && <>
            <Text size="xs" c="dimmed">Suggested fields: {Object.entries(fields.provenance || {}).map(([name, item]) => `${name} (${item.confidence})`).join(' · ') || 'No fields recognized'}. Review all values before saving.</Text>
            {fields.possible_duplicates?.length > 0 && <AppFeedback tone="warning" title="Possible existing roles">{fields.possible_duplicates.map((item) => `${item.company} — ${item.title}`).join(' · ')}</AppFeedback>}
          </>}
          {fields.final_url && fields.final_url !== fields.original_apply_url && <Text size="xs" c="dimmed" style={{ overflowWrap: 'anywhere' }}>Resolved posting link: {fields.final_url}</Text>}
          <Group grow><TextInput required label="Company" value={fields.company || ''} onChange={(event) => update('company', event.currentTarget.value)} />
            <TextInput required label="Job title" value={fields.title || ''} onChange={(event) => update('title', event.currentTarget.value)} /></Group>
          <TextInput label="Location (optional)" value={fields.location || ''} onChange={(event) => update('location', event.currentTarget.value)} />
          {fields.requisition_id && <TextInput label="Requisition ID (optional)" value={fields.requisition_id} onChange={(event) => update('requisition_id', event.currentTarget.value)} />}
          <Textarea required label="Job description" minRows={5} maxRows={10} value={fields.description || ''} onChange={(event) => update('description', event.currentTarget.value)} />
          {!fields.captureText && <Checkbox checked={alreadyApplied} onChange={(event) => setAlreadyApplied(event.currentTarget.checked)}
            label="I already submitted an application for this role" />}
          {!fields.captureText && <Text size="xs" c="dimmed">Checking this adds it directly to Applied and creates a follow-up reminder. Otherwise, it’s saved as a new role to apply to.</Text>}
        </>}
        <ModalError error={error} title="Could not complete" />
        <Group justify="flex-end">
          {intakeMode === 'bulk' ? <>
            <Button variant="default" onClick={close} disabled={saving || bulkLoading}>Cancel</Button>
            <Button onClick={previewBulk} loading={bulkLoading} disabled={!bulkText.trim() || bulkLoading}>Preview links</Button>
        </> : intakeMode === 'text' && !fields ? <>
            <Button variant="default" onClick={close} disabled={saving}>Cancel</Button>
            <Button onClick={previewCapture} loading={previewLoading} disabled={captureText.trim().length < 20 || previewLoading}>Review pasted text</Button>
          </> : !fields ? <>
            <Button variant="default" onClick={close} disabled={saving}>Cancel</Button>
            <Button variant="light" onClick={enterManually} disabled={previewLoading || !url.trim()}>Enter manually</Button>
            {previewLoading && <Button variant="default" onClick={cancelPreview}>Cancel reading</Button>}
            <Button onClick={preview} loading={previewLoading} disabled={!url.trim() || previewLoading}>Read link</Button>
          </> : <>
            <Button variant="default" onClick={close} disabled={saving}>Cancel</Button>
            <Button onClick={save} loading={saving} disabled={saving || !fields.company?.trim() || !fields.title?.trim() || !fields.description?.trim()}>{alreadyApplied && !fields.captureText ? 'Add to Applied' : 'Add to pipeline'}</Button>
          </>}
        </Group>
      </Stack>
    </Modal>
  );
}
