import { useEffect, useState } from 'react';
import { useQueryRequest, useRequestMutation } from '../hooks/useRequests';
import { ModalError } from '../hooks/useModal';
import {
  ActionIcon,
  Alert,
  Accordion,
  Anchor,
  Badge,
  Button,
  Card,
  CloseButton,
  Divider,
  Drawer,
  Group,
  Modal,
  Progress,
  ScrollArea,
  Select,
  SimpleGrid,
  Stack,
  Text,
  TextInput,
  Title,
  Tabs,
  Tooltip,
} from '@mantine/core';
import './role-file.css';
import { Camera, ChevronLeft, ChevronRight, ExternalLink, Lock, MapPin, MessageSquareText, ShieldCheck } from 'lucide-react';
import AppFeedback from './AppFeedback';
import JobDescription, { jobDescriptionAsText } from './JobDescription';
import { APPLICATION_STATUSES, JOB_ACTION_COLORS, formatJobLocation, formatJobPay, getApplicationStatusMeta, getJobId, getJobUrl, sponsorshipColor, sponsorshipLabel } from '../utils/jobPresentation';

const safeExternalUrl = (value) => {
  try {
    const parsed = new URL(String(value || ''));
    return parsed.protocol === 'https:' || parsed.protocol === 'http:' ? parsed.href : null;
  } catch {
    return null;
  }
};

export default function JobInspectorDrawer({
  job,
  onClose,
  onUpdateStatus,
  onRoleDispositionChange,
  onOutreach,
  onVerificationSaved,
  preparationSessions = [],
  onClosePreparation,
  onResolveLaunch,
  onPrepare,
  layoutMode = 'drawer',
  onPrevJob,
  onNextJob,
  hasPrevJob = false,
  hasNextJob = false,
  jobIndex,
  totalJobs,
}) {
  const [copiedFor, setCopiedFor] = useState(null);
  const [verification, setVerification] = useState(null);
  const [verificationBusy, setVerificationBusy] = useState(false);
  const [confirmSubmitted, setConfirmSubmitted] = useState(false);
  const [submittedDate, setSubmittedDate] = useState('');
  const [artifacts, setArtifacts] = useState(null);
  const [detailTab, setDetailTab] = useState('overview');
  const { run: loadArtifacts, cancel: cancelArtifacts } = useQueryRequest();
  const { mutate } = useRequestMutation();
  const fit = job?.fit || {};
  const sponsorship = job?.sponsorship || {};
  const source = job?.source || {};

  useEffect(() => {
    const jobId = getJobId(job);
    if (!jobId) return undefined;
    void loadArtifacts('Could not load application artifacts', {
      url: `/api/applications/${encodeURIComponent(jobId)}/artifacts?country=${encodeURIComponent(job?.country_code || 'UK')}`,
    }, { strictJson: true, statusOnly: true, onSuccess: setArtifacts, onError: () => setArtifacts(null) });
    return cancelArtifacts;
  }, [job, loadArtifacts, cancelArtifacts]);
  const metadataRefreshes = Array.isArray(source.metadata_refreshes) ? source.metadata_refreshes : [];
  const evidence = Array.isArray(sponsorship.evidence)
    ? sponsorship.evidence
    : (job?.sponsorship_evidence ? [{ summary: job.sponsorship_evidence }] : []);
  const fitComponents = Object.entries(fit.components || {})
    .filter(([, component]) => component && typeof component === 'object' && component.reason)
    .sort((left, right) => Number(right[1].score || 0) - Number(left[1].score || 0));
  const strongestSignals = fitComponents.filter(([, component]) => Number(component.score || 0) > 0).slice(0, 3);
  const reviewUnknowns = [
    ...(Array.isArray(job?.eligibility?.unresolved_questions) ? job.eligibility.unresolved_questions : []),
    ...(Array.isArray(sponsorship.unresolved_questions) ? sponsorship.unresolved_questions : []),
  ];
  const hardDisqualifiers = Array.isArray(job?.hard_disqualifiers) ? job.hard_disqualifiers : [];
  const sponsorshipStatus = String(sponsorship.status || job?.sponsorship_status || 'UNKNOWN').toUpperCase();
  const implicitSponsor = sponsorshipStatus === 'UNKNOWN' && sponsorship.implicit_sponsor;
  if (sponsorshipStatus === 'UNKNOWN' && sponsorship.sponsor_affiliate?.licence_holder) {
    reviewUnknowns.unshift(`${sponsorship.sponsor_affiliate.licence_holder} is listed as a UK sponsor. Confirm the legal employer and sponsorship for this role.`);
  } else if (sponsorshipStatus === 'EMPLOYER_CAPABLE' || sponsorshipStatus === 'HISTORICAL_PRECEDENT') {
    reviewUnknowns.unshift('Employer capability or historical precedent does not confirm sponsorship for this exact role.');
  } else if (sponsorshipStatus === 'UNKNOWN' || sponsorshipStatus === 'NO_SPONSORSHIP') {
    reviewUnknowns.unshift(`Role-level sponsorship is ${sponsorshipStatus === 'UNKNOWN' ? 'unknown' : 'not indicated'}.`);
  }
  const compensationDetails = job?.compensation_details;
  if ((!job?.salary || job.is_salary_posted === false) && compensationDetails?.evidence_status !== 'STATED') {
    reviewUnknowns.push('No stated numeric compensation range is recorded.');
  }
  const uniqueReviewUnknowns = [...new Set(reviewUnknowns)];
  const status = job?.application_status === 'not_interested'
    ? 'archived'
    : (job?.application_status || 'not_applied');
  const url = getJobUrl(job);
  const exactUrl = safeExternalUrl(url);
  const originalUrl = safeExternalUrl(source.original_url);
  const resolvedUrl = safeExternalUrl(job?.audit?.final_url);
  const statusMeta = getApplicationStatusMeta(status);
  const roleDisposition = String(job?.role_disposition || 'ACTIVE').toUpperCase();
  const statusOptions = [
    ...APPLICATION_STATUSES,
  ];
  const copied = Boolean(job && copiedFor === getJobId(job));
  const canVerify = Boolean(onVerificationSaved) && job?.country_code === 'UK' && Boolean(job?.exact_apply_url) && !job?.application_eligible;
  const roleSessions = preparationSessions.filter((session) => session.job_id === getJobId(job));

  const previewVerification = async () => {
    if (!job || verificationBusy) return;
    setVerificationBusy(true);
    setVerification(null);
    try {
      const data = await mutate((status) => `Verification failed (${status})`, `/api/jobs/${encodeURIComponent(getJobId(job))}/verification/preview`, { method: 'POST' }, {
        strictJson: true, rawDetail: true, throwOnError: true,
      });
      setVerification(data);
    } catch (error) {
      setVerification({ error: error?.message || 'Could not verify this role.' });
    } finally {
      setVerificationBusy(false);
    }
  };

  const saveVerification = async () => {
    if (!job || !verification?.preview_token || verificationBusy) return;
    setVerificationBusy(true);
    try {
      const data = await mutate((status) => `Could not save verification (${status})`, `/api/jobs/${encodeURIComponent(getJobId(job))}/verification/save`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ preview_token: verification.preview_token }),
      }, { strictJson: true, rawDetail: true, throwOnError: true });
      setVerification((current) => ({ ...current, preview_token: null, saved: true, application_eligible: data.application_eligible }));
      onVerificationSaved?.(data.job);
    } catch (error) {
      setVerification((current) => ({ ...current, error: error?.message || 'Could not save verification.' }));
    } finally {
      setVerificationBusy(false);
    }
  };

  const copyText = async (value) => {
    try {
      await navigator.clipboard.writeText(value);
      const jobId = getJobId(job);
      setCopiedFor(jobId);
      window.setTimeout(() => setCopiedFor((current) => current === jobId ? null : current), 1600);
    } catch (error) {
      console.error('Could not copy text:', error);
    }
  };

  const navControls = (
    <Group gap="xs" wrap="nowrap" align="center">
      {totalJobs != null && jobIndex != null && (
        <Text size="xs" c="dimmed">
          {jobIndex + 1} of {totalJobs}
        </Text>
      )}
      <Tooltip label="Previous role">
        <ActionIcon
          variant="default"
          size="sm"
          disabled={!hasPrevJob}
          onClick={onPrevJob}
          aria-label="Previous role"
        >
          <ChevronLeft size={16} />
        </ActionIcon>
      </Tooltip>
      <Tooltip label="Next role">
        <ActionIcon
          variant="default"
          size="sm"
          disabled={!hasNextJob}
          onClick={onNextJob}
          aria-label="Next role"
        >
          <ChevronRight size={16} />
        </ActionIcon>
      </Tooltip>
      {layoutMode === 'split' && (
        <CloseButton onClick={onClose} aria-label="Close role file" size="sm" />
      )}
    </Group>
  );

  const confirmModal = (
    <Modal opened={confirmSubmitted} onClose={() => setConfirmSubmitted(false)} centered title="Record an application you submitted">
      <Stack gap="sm">
        <Text size="sm">This records an external submission in your pipeline. It will not submit anything on the employer site. Confirm only if you already sent the application.</Text>
        <TextInput label="Submission date (optional)" type="date" value={submittedDate} onChange={(event) => setSubmittedDate(event.currentTarget.value)} />
        <Group justify="flex-end">
          <Button variant="default" onClick={() => setConfirmSubmitted(false)}>Cancel</Button>
          <Button onClick={async () => {
            const appliedAt = submittedDate ? new Date(`${submittedDate}T12:00:00`).toISOString() : null;
            const saved = await onUpdateStatus?.(getJobId(job), 'applied', job, true, null, appliedAt);
            if (saved) setConfirmSubmitted(false);
          }}>Confirm submission</Button>
        </Group>
      </Stack>
    </Modal>
  );

  const inspectorContent = job ? (
    <Stack className="role-file" gap="md">
      <div className="role-file-identity">
        <Text size="sm" fw={600} className="role-file-company">{job.company || 'Employer unlisted'}</Text>
        <Title order={2}>{job.title || 'Untitled role'}</Title>
        <Group gap={6} c="dimmed" wrap="nowrap">
          <MapPin size={15} aria-hidden="true" />
          <Text size="sm">{formatJobLocation(job, 'Location unverified')}</Text>
        </Group>
      </div>
    <Tabs value={detailTab} onChange={(value) => value && setDetailTab(value)} keepMounted={false}>
      <Tabs.List grow aria-label="Role file sections">
        <Tabs.Tab value="overview">Overview</Tabs.Tab>
        <Tabs.Tab value="evidence">Evidence</Tabs.Tab>
        <Tabs.Tab value="activity">Activity</Tabs.Tab>
      </Tabs.List>
      <Tabs.Panel value="overview" pt="sm">
        <Stack gap="lg" pb="md">
          <Stack gap="xs">
            <Group gap="xs">
              <Badge color={statusMeta.color} variant="light">{statusMeta.label}</Badge>
              {job.fit_assessed === false || (job.fit_assessed == null && !(Number(fit.score ?? job.fit_score) > 0 || Object.keys(fit.components || {}).length > 0)) ? (
                <Badge color="gray" variant="light">Fit not assessed</Badge>
              ) : (
                <Badge color="gray" variant="light">
                  Fit {fit.score ?? job.fit_score}/100
                </Badge>
              )}
              <Badge color={sponsorshipColor(job)} variant="light">{sponsorshipLabel(job)}</Badge>
              {job.level && <Badge variant="outline" color="gray">{job.level.replaceAll('_', ' ')}</Badge>}
              {job.advertised_level && job.advertised_level !== job.level && (
                <Badge variant="outline" color="cyan">Advertised: {job.advertised_level.replaceAll('_', ' ')}</Badge>
              )}
            </Group>
            {implicitSponsor && (
              <Stack gap={2}>
                <Text size="sm">{implicitSponsor.employer_name} · {implicitSponsor.evidence_date}</Text>
                <Text size="sm">{implicitSponsor.summary}</Text>
                <Group gap="sm">
                  <Anchor size="xs" href={safeExternalUrl(implicitSponsor.source_url)} target="_blank" rel="noreferrer">Sponsorship evidence</Anchor>
                  {implicitSponsor.relationship_url && <Anchor size="xs" href={safeExternalUrl(implicitSponsor.relationship_url)} target="_blank" rel="noreferrer">Brand or group relationship</Anchor>}
                </Group>
              </Stack>
            )}
          </Stack>

          <SimpleGrid cols={2} className="role-file-facts">
            <Metric label="Compensation" value={formatJobPay(job) || 'Not listed'} />
            <Metric label="Work mode" value={job.work_mode || 'Not specified'} />
            <Metric label="Posting" value={job.posting_status || 'Unverified'} />
            <Metric label="Required experience" value={job.required_years_experience || 'Missing / unstated'} />
          </SimpleGrid>

          {hardDisqualifiers.length > 0 && <Alert color="red" title="Blocking reasons">{hardDisqualifiers.join(' · ')}</Alert>}

          {(source.original_url || job.requisition_id || job.audit?.final_url || metadataRefreshes.length > 0) && (
            <Accordion variant="default">
              <Accordion.Item value="link-history">
                <Accordion.Control>Posting link history</Accordion.Control>
                <Accordion.Panel>
              <SectionTitle>Posting link history</SectionTitle>
              <Stack gap="xs" mt="xs">
                {exactUrl && <Anchor size="sm" href={exactUrl} target="_blank" rel="noreferrer" style={{ overflowWrap: 'anywhere' }}>Exact posting URL</Anchor>}
                {originalUrl && originalUrl !== exactUrl && <Anchor size="sm" href={originalUrl} target="_blank" rel="noreferrer" style={{ overflowWrap: 'anywhere' }}>Original supplied URL</Anchor>}
                {resolvedUrl && resolvedUrl !== exactUrl && resolvedUrl !== originalUrl && <Anchor size="sm" href={resolvedUrl} target="_blank" rel="noreferrer" style={{ overflowWrap: 'anywhere' }}>Last resolved URL</Anchor>}
                {job.requisition_id && <Metric label="Requisition ID" value={job.requisition_id} />}
                {metadataRefreshes.map((refresh, index) => (
                  <Stack key={`${refresh.at || 'refresh'}-${index}`} gap={2}>
                    <Text size="xs" fw={600}>Details refreshed {refresh.at ? new Date(refresh.at).toLocaleString() : ''}</Text>
                    <Text size="xs" c="dimmed">Updated: {(refresh.updated_fields || []).join(', ') || 'no fields changed'} · Source: {refresh.source || 'link'}</Text>
                    {safeExternalUrl(refresh.original_url) && <Anchor size="xs" href={safeExternalUrl(refresh.original_url)} target="_blank" rel="noreferrer">Refreshed source link</Anchor>}
                    {safeExternalUrl(refresh.final_url) && refresh.final_url !== refresh.original_url && <Anchor size="xs" href={safeExternalUrl(refresh.final_url)} target="_blank" rel="noreferrer">Resolved refresh link</Anchor>}
                  </Stack>
                ))}
              </Stack>
                </Accordion.Panel>
              </Accordion.Item>
            </Accordion>
          )}

          <Card withBorder radius="md" padding="md">
            <Group justify="space-between" align="end" wrap="wrap">
              <Group gap="xs" align="end" wrap="wrap">
              <Select
                label="Application stage"
                data={statusOptions}
                value={status}
                onChange={(value) => {
                  if (value === 'applied') {
                    setSubmittedDate('');
                    setConfirmSubmitted(true);
                  } else if (value) onUpdateStatus?.(getJobId(job), value, job);
                }}
                allowDeselect={false}
                w={160}
              />
              <Select label="Role validity" data={[{ value: 'ACTIVE', label: 'Active' }, { value: 'EXPIRED', label: 'Expired' }, { value: 'INVALID', label: 'Invalid' }]} value={roleDisposition} onChange={(value) => value && value !== roleDisposition && onRoleDispositionChange?.(job, value)} w={135} />
              <Group gap="xs">
                {onPrepare && roleDisposition === 'ACTIVE' && !['applied', 'submitted', 'interviewing', 'offer'].includes(status) && <Button color={JOB_ACTION_COLORS.prepare} onClick={() => onPrepare(job)}>Prepare application</Button>}
                {onOutreach && <Button variant="light" leftSection={<MessageSquareText size={15} />} onClick={() => onOutreach(job)}>Draft outreach</Button>}
                {url && <Button component="a" href={url} target="_blank" rel="noreferrer" rightSection={<ExternalLink size={15} />}>Open posting</Button>}
              </Group>
              </Group>
            </Group>
          </Card>

          {canVerify && (
            <Card withBorder radius="md" padding="md">
              <Stack gap="sm">
                <Group gap="xs"><ShieldCheck size={17} /><Text fw={700}>Verify this imported role</Text></Group>
                <Text size="sm" c="dimmed">Checks the live requisition, fit, and UK sponsorship evidence using your configured policy. This contacts the posting source; it does not submit an application.</Text>
                <Button color={JOB_ACTION_COLORS.verify} onClick={previewVerification} loading={verificationBusy} disabled={verificationBusy}>Verify role</Button>
                <ModalError error={verification?.error} title="Verification needs another attempt" />
                {verification && !verification.error && (
                  <AppFeedback tone={verification.outcome === 'ELIGIBLE' ? 'success' : 'warning'} title={verification.saved ? (verification.application_eligible ? 'Verification saved · eligible' : 'Verification saved · blocked') : (verification.application_eligible ? 'Preview · all policy gates pass' : 'Preview · role remains blocked')}>
                    <Stack gap="xs">
                      <Text size="sm">Posting: {verification.posting_status || 'Unknown'} · Sponsorship: {verification.sponsorship_status || 'Unknown'} · Fit: {verification.fit_score ?? 'Not assessed'}{verification.checked_at ? ` · checked ${verification.checked_at.slice(0, 10)}` : ''}</Text>
                      {verification.hard_disqualifiers?.length > 0 && <Text size="sm">Blocking reasons: {verification.hard_disqualifiers.join(', ')}</Text>}
                      {verification.unresolved_questions?.length > 0 && <Text size="sm">Still unknown: {verification.unresolved_questions.join(' ')}</Text>}
                      {verification.evidence?.slice(0, 3).map((item, index) => {
                        const sourceUrl = safeExternalUrl(item.source_url);
                        return <Text key={`${item.evidence_type || 'evidence'}-${index}`} size="xs">{item.summary || item.excerpt || item.evidence_type}{sourceUrl && <> · <Anchor href={sourceUrl} target="_blank" rel="noreferrer">Source</Anchor></>}</Text>;
                      })}
                      {verification.preview_token && <Button color={JOB_ACTION_COLORS.verify} variant="filled" onClick={saveVerification} loading={verificationBusy} disabled={verificationBusy}>Save verification result</Button>}
                      {verification.saved && <Text size="sm">Application stage and history were left unchanged.</Text>}
                    </Stack>
                  </AppFeedback>
                )}
              </Stack>
            </Card>
          )}

          <section>
            <Group justify="space-between" mb="xs">
              <SectionTitle>Job description</SectionTitle>
              {job.description_text && <Button variant="subtle" size="xs" onClick={() => copyText(jobDescriptionAsText(job.description_text))}>{copied ? 'Copied' : 'Copy text'}</Button>}
            </Group>
            <Card withBorder radius="md" padding="md">
              {job.description_text ? <JobDescription value={job.description_text} /> : <Text size="sm">No description was captured for this requisition.</Text>}
            </Card>
          </section>
        </Stack>
      </Tabs.Panel>
      <Tabs.Panel value="evidence" pt="sm">
        <Stack gap="lg" pb="md">

          <section>
            <SectionTitle>Why review this role</SectionTitle>
            <Card withBorder radius="md" padding="md" mt="xs">
              <Stack gap="sm">
                <Text size="xs" c="dimmed">A summary of stored evidence and scoring inputs. The fit score is a prioritization aid, not a probability of getting the job.</Text>
                {strongestSignals.length > 0 ? (
                  <Stack gap={4}>
                    <Text size="xs" fw={700}>Strongest scored signals</Text>
                    {strongestSignals.map(([name, component]) => (
                      <Text key={name} size="sm"><strong>{name.replaceAll('_', ' ')}</strong> · {component.reason}</Text>
                    ))}
                  </Stack>
                ) : <Text size="sm" c="dimmed">Fit has not been assessed for this role.</Text>}
                {Array.isArray(fit.matched_terms) && fit.matched_terms.length > 0 && (
                  <Text size="sm"><strong>Profile terms found in the posting:</strong> {fit.matched_terms.slice(0, 10).join(', ')}</Text>
                )}
                {hardDisqualifiers.length > 0 && (
                  <Stack gap={2}>
                    <Text size="xs" fw={700} c="red">Recorded disqualifiers</Text>
                    {hardDisqualifiers.map((item, index) => <Text key={`${item}-${index}`} size="sm" c="red">{item}</Text>)}
                  </Stack>
                )}
                {uniqueReviewUnknowns.length > 0 && (
                  <Stack gap={2}>
                    <Text size="xs" fw={700}>Unknowns and checks</Text>
                    {uniqueReviewUnknowns.map((item, index) => <Text key={`${item}-${index}`} size="sm" c="dimmed">{item}</Text>)}
                  </Stack>
                )}
                {evidence.length > 0 && (
                  <Stack gap={2}>
                    <Text size="xs" fw={700}>Evidence sources</Text>
                    {evidence.slice(0, 3).map((item, index) => {
                      const evidenceUrl = safeExternalUrl(item.source_url);
                      return (
                        <Text key={`${item.source_type || 'source'}-${index}`} size="sm">
                          {item.summary || item.excerpt || item.source_type || 'Evidence recorded'}
                          {item.checked_at && <Text span c="dimmed"> · checked {item.checked_at.slice(0, 10)}</Text>}
                          {evidenceUrl && <> · <Anchor href={evidenceUrl} target="_blank" rel="noreferrer">Source</Anchor></>}
                        </Text>
                      );
                    })}
                  </Stack>
                )}
              </Stack>
            </Card>
          </section>

          <section>
            <SectionTitle>Evidence</SectionTitle>
            <Card withBorder radius="md" padding="md" mt="xs">
              <Stack gap="sm">
                <Metric label="Legal employer" value={job.legal_employer_name || job.company || 'Not specified'} />
                <Metric label="Sponsorship status" value={sponsorship.status || 'UNKNOWN'} />
                {sponsorship.visa_sponsorship?.status && <Metric label="Role-level visa statement" value={sponsorship.visa_sponsorship.status} />}
                {sponsorship.offshore_hiring?.status && <Metric label="Overseas hiring" value={sponsorship.offshore_hiring.status} />}
                {sponsorship.relocation_assistance?.status && <Metric label="Relocation" value={sponsorship.relocation_assistance.status} />}
                {evidence.length > 0 ? evidence.map((item, index) => (
                  <Card key={`${item.source_type || 'evidence'}-${index}`} withBorder radius="sm" padding="sm">
                    <Text size="xs" c="dimmed" fw={600}>
                      {[item.source_type, item.checked_at?.slice(0, 10)].filter(Boolean).join(' · ') || 'Evidence'}
                    </Text>
                    <Text size="sm" mt={4}>{item.excerpt || item.summary || item.reason || 'Evidence recorded for this role.'}</Text>
                    {item.source_url && <Anchor size="xs" href={item.source_url} target="_blank" rel="noreferrer">Evidence source</Anchor>}
                  </Card>
                )) : <Text size="sm" c="dimmed">No evidence details were attached to this record.</Text>}
              </Stack>
            </Card>
            {source.manual_import && (source.url || source.import_notes || source.unverified_sponsorship_notes || source.unverified_sponsorship_source_url) && (
              <AppFeedback tone="warning" title="Manual import notes" mt="xs">
                <Stack gap="xs">
                  {source.url && <Anchor size="xs" href={source.url} target="_blank" rel="noreferrer">Open source page</Anchor>}
                  {source.import_notes && <Text size="sm">{source.import_notes}</Text>}
                  {source.unverified_sponsorship_notes && (
                    <Text size="sm">Sponsorship claim (unverified): {source.unverified_sponsorship_notes}</Text>
                  )}
                  {source.unverified_sponsorship_source_url && (
                    <Anchor size="xs" href={source.unverified_sponsorship_source_url} target="_blank" rel="noreferrer">Open sponsorship source</Anchor>
                  )}
                </Stack>
              </AppFeedback>
            )}
          </section>

          {fit.components && Object.keys(fit.components).length > 0 && (
            <section>
              <SectionTitle>Fit breakdown</SectionTitle>
              <Card withBorder radius="md" padding="md" mt="xs">
                <Stack gap="sm">
                  {Object.entries(fit.components).map(([name, component]) => {
                    const score = Number(component?.score ?? component ?? 0);
                    return (
                      <Stack key={name} gap={4}>
                        <Group justify="space-between">
                          <Text size="sm" fw={600}>{name.replaceAll('_', ' ')}</Text>
                          <Text size="sm" c="dimmed">{score}</Text>
                        </Group>
                        <Progress value={Math.min(100, Math.max(0, score))} color="gray" size="sm" />
                        {component?.reason && <Text size="xs" c="dimmed">{component.reason}</Text>}
                      </Stack>
                    );
                  })}
                </Stack>
              </Card>
            </section>
          )}

        </Stack>
      </Tabs.Panel>
      <Tabs.Panel value="activity" pt="sm">
        <Stack gap="lg" pb="md">

          {roleSessions.length > 0 && <section>
            <SectionTitle>Preparation sessions</SectionTitle>
            <Stack gap="xs" mt="xs">
              {roleSessions.map((session) => <Card key={session.session_id} withBorder padding="sm">
                <Group justify="space-between" wrap="wrap">
                  <div><Text size="sm" fw={600}>{session.state?.replaceAll('_', ' ')}</Text><Text size="xs" c="dimmed">{session.engine || 'Application'} · updated {session.updated_at?.slice(0, 10) || 'recently'}</Text>
                    {session.review_counts && <Text size="xs">{session.review_counts.verified} of {session.review_counts.discovered} verified · {session.review_counts.unresolved} unresolved</Text>}</div>
                  {['READY_FOR_REVIEW', 'NEEDS_USER', 'REVIEW_REQUIRED'].includes(String(session.state || '').toUpperCase()) && <Button size="xs" color={JOB_ACTION_COLORS.track} variant="light" onClick={() => onClosePreparation?.(session)}>Complete session</Button>}
                  {String(session.state || '').toUpperCase() === 'INTERRUPTED' && <Button size="xs" variant="light" onClick={() => onResolveLaunch?.(session)}>Resolve launch</Button>}
                </Group>
              </Card>)}
            </Stack>
          </section>}

          <section>
            <SectionTitle>Application artifacts & timeline</SectionTitle>
            <Card withBorder radius="md" padding="md" mt="xs">
              <Stack gap="md">
                <div>
                  <Group justify="space-between" mb={4}>
                    <Text size="xs" fw={700} tt="uppercase" c="dimmed">Resume variant</Text>
                    <Badge size="xs" color="blue" variant="light" leftSection={<Lock size={10} />}>Stored locally</Badge>
                  </Group>
                  <Text size="sm" fw={600}>{artifacts?.resume?.variant || 'Standard (Backend/Platform)'}</Text>
                  <Text size="xs" c="dimmed">
                    {artifacts?.resume?.filename || 'Resume.pdf'}
                    {artifacts?.resume?.sha256 ? ` · SHA-256: ${artifacts.resume.sha256.slice(0, 8)}…` : ''}
                    {artifacts?.resume?.attached_at ? ` · Used ${artifacts.resume.attached_at.slice(0, 10)}` : ''}
                  </Text>
                  <Text size="xs" c="dimmed" mt={2}>
                    {artifacts?.resume?.storage_notice || 'Stored locally only; never uploaded without explicit confirmation.'}
                  </Text>
                </div>

                {Array.isArray(artifacts?.answers) && artifacts.answers.length > 0 && (
                  <div>
                    <Text size="xs" fw={700} tt="uppercase" c="dimmed" mb={6}>Approved form answers & provenance</Text>
                    <Stack gap="xs">
                      {artifacts.answers.slice(0, 6).map((ans, idx) => (
                        <Card key={idx} withBorder radius="sm" padding="xs">
                          <Group justify="space-between" align="flex-start" wrap="nowrap">
                            <div>
                              <Text size="xs" fw={600}>{ans.label || ans.field_id}</Text>
                              <Text size="sm" mt={2}>{String(ans.value ?? '—')}</Text>
                            </div>
                            <Badge size="xs" variant="light" color={ans.source === 'profile' ? 'blue' : ans.source === 'user_edited' ? 'grape' : 'gray'}>
                              {ans.source || 'profile'}
                            </Badge>
                          </Group>
                          {ans.reason && <Text size="xs" c="dimmed" mt={4}>Basis: {ans.reason}</Text>}
                        </Card>
                      ))}
                    </Stack>
                  </div>
                )}

                {Array.isArray(artifacts?.outreach_drafts) && artifacts.outreach_drafts.length > 0 && (
                  <div>
                    <Group justify="space-between" mb={4}>
                      <Text size="xs" fw={700} tt="uppercase" c="dimmed">Outreach drafts</Text>
                      <Badge size="xs" color="yellow" variant="light">Draft only · not sent</Badge>
                    </Group>
                    <Stack gap="xs">
                      {artifacts.outreach_drafts.map((draft, idx) => (
                        <Card key={idx} withBorder radius="sm" padding="xs">
                          <Group justify="space-between" mb={4}>
                            <Text size="xs" fw={600}>{draft.recipient_role || 'Recipient'} · {draft.channel || 'Message'}</Text>
                            <Text size="xs" c="dimmed">{draft.created_at ? draft.created_at.slice(0, 10) : ''}</Text>
                          </Group>
                          <Text size="xs" lineClamp={3} style={{ whiteSpace: 'pre-line' }}>{draft.message}</Text>
                        </Card>
                      ))}
                    </Stack>
                  </div>
                )}

                {Array.isArray(artifacts?.screenshots) && artifacts.screenshots.length > 0 && (
                  <div>
                    <Text size="xs" fw={700} tt="uppercase" c="dimmed" mb={4}>Local screenshots & confirmation</Text>
                    <Stack gap="xs">
                      {artifacts.screenshots.map((s, idx) => (
                        <Group key={idx} gap="xs">
                          <Camera size={14} />
                          <Text size="xs" c="dimmed">{s.path || 'Screenshot'}</Text>
                        </Group>
                      ))}
                    </Stack>
                  </div>
                )}

                {Array.isArray(artifacts?.timeline) && artifacts.timeline.length > 0 && (
                  <div>
                    <Text size="xs" fw={700} tt="uppercase" c="dimmed" mb={6}>Application timeline</Text>
                    <Stack gap={6}>
                      {artifacts.timeline.map((item, idx) => (
                        <Group key={idx} justify="space-between" align="flex-start" wrap="nowrap">
                          <div>
                            <Text size="xs" fw={600}>{item.event}</Text>
                            {item.note && <Text size="xs" c="dimmed">{item.note}</Text>}
                          </div>
                          <Text size="xs" c="dimmed" ta="right">{item.at ? item.at.slice(0, 10) : ''}</Text>
                        </Group>
                      ))}
                    </Stack>
                  </div>
                )}
              </Stack>
            </Card>
          </section>

          <Divider />
          <Group justify="space-between" c="dimmed">
            <Text size="xs">{job.source?.name || job.source_name || 'Source not recorded'}</Text>
            <Text size="xs">{job.requisition_id ? `Ref ${job.requisition_id}` : 'No requisition ID'}</Text>
          </Group>
        </Stack>
      </Tabs.Panel>
    </Tabs>
    </Stack>
  ) : null;

  if (layoutMode === 'split') {
    if (!job) return null;
    return (
      <Card withBorder radius="lg" padding="md" className="role-file-pane">
        <Group justify="space-between" align="center" mb="md" pb="xs" className="role-file-pane-header">
          <Text fw={700}>Role file</Text>
          {navControls}
        </Group>
        <ScrollArea.Autosize mah="calc(100vh - 180px)" offsetScrollbars>
          {inspectorContent}
        </ScrollArea.Autosize>
        {confirmModal}
      </Card>
    );
  }

  return (
    <Drawer
      opened={Boolean(job)}
      onClose={onClose}
      position="right"
      size="min(560px, 100vw)"
      title={
        <Group justify="space-between" align="center" w="100%" pr="md">
          <Text fw={700}>Role file</Text>
          {navControls}
        </Group>
      }
      scrollAreaComponent={ScrollArea.Autosize}
    >
      {inspectorContent}
      {confirmModal}
    </Drawer>
  );
}

function Metric({ label, value }) {
  return (
    <Stack gap={2}>
      <Text size="xs" c="dimmed" tt="uppercase" fw={700}>{label}</Text>
      <Text size="sm" fw={600}>{String(value ?? '—')}</Text>
    </Stack>
  );
}

function SectionTitle({ children }) {
  return <Text size="sm" fw={700} tt="uppercase">{children}</Text>;
}
