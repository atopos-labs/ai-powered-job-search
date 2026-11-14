import { useResourceQuery } from '../hooks/useRequests';
import FollowUpQueue from '../components/FollowUpQueue';
import { JOB_ACTION_COLORS } from '../utils/jobPresentation';
import { Alert, Badge, Button, Group, Loader, Stack, Text, Title } from '@mantine/core';
import { ArrowRight, ExternalLink, FileText, ShieldCheck } from 'lucide-react';

const OPEN_PREPARATION_STATES = new Set(['STARTING', 'INSPECTING', 'READY_FOR_REVIEW', 'FILLING', 'NEEDS_USER', 'REVIEW_REQUIRED']);
const CLOSEABLE_PREPARATION_STATES = new Set(['READY_FOR_REVIEW', 'NEEDS_USER', 'REVIEW_REQUIRED']);

export default function TodayView({
  onNavigateView,
  onInspectJob,
  onStartAutofill,
  onApplyPreset,
  followUpQueue,
  followUpQueueLoading,
  onEditFollowUp,
  onCompleteFollowUp,
  onSnoozeQueueItem,
  preparationSessions = [],
  onClosePreparation,
}) {
  const { data, loading, error, refresh } = useResourceQuery('Could not load Today workspace', '/api/workspace/today', { strictJson: true, statusOnly: true });
  const summary = data?.summary || {};
  const needsVerification = data?.needs_verification?.items || [];
  const readyToPrepare = data?.ready_to_prepare?.items || [];
  const sessions = preparationSessions.filter((item) => OPEN_PREPARATION_STATES.has(String(item.state || '').toUpperCase()));

  return (
    <Stack gap="md" className="today-workspace">
      <Group justify="space-between" align="center" wrap="wrap">
        <div>
          <Title order={1} size="h2">Today</Title>
          <Group gap="xs" mt={4}>
            <Badge color="red" variant="light">{summary.overdue_count || 0} overdue</Badge>
            <Badge color="orange" variant="light">{summary.due_today_count || 0} due</Badge>
            <Badge color="yellow" variant="light">{summary.needs_verification_count || 0} verify</Badge>
            <Badge color="blue" variant="light">{summary.ready_to_prepare_count || 0} can prepare</Badge>
          </Group>
        </div>
        <Group gap="xs">
          <Button size="xs" variant="default" onClick={() => onNavigateView?.('find')}>Find jobs</Button>
          <Button size="xs" rightSection={<ArrowRight size={14} />} onClick={() => onNavigateView?.('jobs')}>Pipeline</Button>
        </Group>
      </Group>

      {loading && <Group><Loader size="xs" /><Text size="sm" c="dimmed">Loading priorities…</Text></Group>}
      {error && <Alert color="red" title="Today did not load" withCloseButton onClose={refresh}>{error}<Button size="xs" variant="subtle" onClick={refresh}>Retry</Button></Alert>}

      {!loading && !error && <FollowUpQueue
        queue={followUpQueue}
        loading={followUpQueueLoading}
        defaultOpen
        onEdit={onEditFollowUp}
        onComplete={onCompleteFollowUp}
        onSnooze={onSnoozeQueueItem}
      />}

      {sessions.length > 0 && (
        <section className="workspace-section">
          <Group gap="xs" mb="xs"><FileText size={16} /><Text fw={700} size="sm">Application sessions</Text><Badge size="sm" variant="light">{sessions.length}</Badge></Group>
          <Stack gap={4}>
            {sessions.map((session) => (
              <div key={session.session_id} className="today-role-row">
                <div><Text size="sm" fw={600}>{session.title || 'Application preparation'}</Text><Text size="xs" c="dimmed">{session.company || 'Employer'} · {session.state?.replaceAll('_', ' ').toLowerCase()}</Text></div>
                <Group gap="xs">
                  <Button size="xs" variant="default" onClick={() => onInspectJob?.(session.job_id)}>Open role</Button>
                  {CLOSEABLE_PREPARATION_STATES.has(String(session.state || '').toUpperCase()) && <Button size="xs" color={JOB_ACTION_COLORS.track} variant="light" onClick={() => onClosePreparation?.(session)}>Complete session</Button>}
                </Group>
              </div>
            ))}
          </Stack>
        </section>
      )}

      {!loading && !error && <section className="workspace-section">
        <Group gap="xs" mb="xs"><ShieldCheck size={16} /><Text fw={700} size="sm">Needs verification</Text><Badge size="sm" variant="light" color="yellow">{summary.needs_verification_count || 0}</Badge></Group>
        {needsVerification.length === 0 ? <Text size="sm" c="dimmed">No imported roles need verification.</Text> : <Stack gap={4}>
          {needsVerification.map((role) => <div className="today-role-row" key={role.job_id}>
            <div><Text size="sm" fw={600}>{role.title || 'Untitled role'}</Text><Text size="xs" c="dimmed">{role.company || 'Employer'} · {role.country_code || 'Market'} · {role.source_site || 'Imported'}</Text></div>
            <Group gap="xs">
              <Button size="xs" color={JOB_ACTION_COLORS.review} onClick={() => onInspectJob?.(role.job_id)}>Review evidence</Button>
              {role.exact_apply_url && <Button component="a" href={role.exact_apply_url} target="_blank" rel="noreferrer" size="xs" variant="subtle" aria-label="Open exact requisition"><ExternalLink size={14} /></Button>}
            </Group>
          </div>)}
          {summary.needs_verification_count > needsVerification.length && <Button size="xs" variant="subtle" w="fit-content" onClick={() => onApplyPreset?.('needs_verification')}>View all in Pipeline</Button>}
        </Stack>}
      </section>}

      {!loading && !error && <section className="workspace-section">
        <Group gap="xs" mb={2}><FileText size={16} /><Text fw={700} size="sm">Preparation available</Text><Badge size="sm" variant="light" color="blue">{summary.ready_to_prepare_count || 0}</Badge></Group>
        <Text size="xs" c="dimmed" mb="xs">These roles have an application link. Review fit and eligibility before applying.</Text>
        {readyToPrepare.length === 0 ? <Text size="sm" c="dimmed">No roles with an application link are available yet. <Button size="compact-xs" variant="subtle" onClick={() => onNavigateView?.('find')}>Find jobs</Button></Text> : <Stack gap={4}>
          {readyToPrepare.map((role) => <div className="today-role-row" key={role.job_id}>
            <div><Text size="sm" fw={600}>{role.title || 'Untitled role'}</Text><Text size="xs" c="dimmed">{role.company || 'Employer'}{role.fit_score != null ? ` · Fit ${role.fit_score}` : ''}{role.is_drafting ? ' · preparation in progress' : ''}</Text></div>
            <Group gap="xs">
              <Button size="xs" color={JOB_ACTION_COLORS.prepare} onClick={() => onStartAutofill?.(role.job_id)}>{role.is_drafting ? 'Resume preparation' : 'Prepare application'}</Button>
              <Button size="xs" variant="default" onClick={() => onInspectJob?.(role.job_id)}>Review</Button>
            </Group>
          </div>)}
        </Stack>}
      </section>}
    </Stack>
  );
}
