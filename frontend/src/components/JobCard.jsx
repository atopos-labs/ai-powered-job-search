import {
  ActionIcon,
  Anchor,
  Badge,
  Button,
  Card,
  Checkbox,
  Group,
  Flex,
  Stack,
  Text,
  Menu,
  Select,
  Tooltip,
} from '@mantine/core';
import {
  Building2,
  ExternalLink,
  MapPin,
  MessageSquareText,
  Star,
  BadgeCheck,
  ThumbsDown,
  Terminal,
  ClipboardList,
  CalendarDays,
  MoreHorizontal,
  ChevronDown,
  Clock,
  Ban,
  RotateCcw,
  Wallet,
  Zap,
  ShieldCheck,
} from 'lucide-react';
import { APPLICATION_STATUSES, JOB_ACTION_COLORS, formatJobLocation, formatJobPay, getApplicationStatusMeta, getJobDisplayDate, getJobId, getJobUrl, getSeniorityLabel, hasUsableApplicationUrl, postingCheckIsFresh, sponsorshipColor } from '../utils/jobPresentation';

import { getJobSignal, jobSignalLabel } from '../utils/jobSignals';

const DELTA_COLORS = {
  NEW: 'cyan',
  REOPENED: 'blue',
  RESCORED: 'yellow',
  REPOSTED: 'yellow',
  CLOSED: 'orange',
  DROPPED_FROM_LATEST: 'orange',
};

const ROLE_DISPOSITION_ACTIONS = {
  expired: '__role_expired',
  invalid: '__role_invalid',
  active: '__role_active',
};

function menuTriggerFromEvent(event) {
  const targetId = event.currentTarget.closest('[role="menu"]')?.getAttribute('aria-labelledby');
  return (targetId && document.getElementById(targetId)) || event.currentTarget;
}

export default function JobCard({
  job,
  onInspect,
  onSignalFilter,
  onStatusChange,
  onRoleDispositionChange,
  onOutreach,
  onPrepareAlternate,
  onPrepareDefault,
  defaultAutofillLabel = 'Prepare application',
  alternateAutofillOptions = [],
  onTrackApplication,
  preparationLoading = false,
  preparationDisabled = false,
  onMarkSubmitted,
  shortlistMode = false,
  selectable = false,
  selected = false,
  inspected = false,
  onToggleSelect,
  isKeyboardActive = false,
}) {
  const id = getJobId(job);
  const url = getJobUrl(job);
  const rawFitScore = job?.fit_score ?? job?.fit?.score;
  const inferredFitAssessed = Number.isFinite(Number(rawFitScore))
    && (Number(rawFitScore) > 0 || Object.keys(job?.fit?.components || {}).length > 0);
  const fitAssessed = job?.fit_assessed ?? inferredFitAssessed;
  const score = fitAssessed ? Math.max(0, Math.min(100, Number(rawFitScore))) : null;
  const rawStatus = job?.application_status === 'not_interested' ? 'archived' : job?.application_status;
  const currentStatus = rawStatus || 'not_applied';
  const roleDisposition = String(job?.role_disposition || 'ACTIVE').toUpperCase();
  const statusSelectOptions = [
    {
      group: 'Role validity',
      items: [
        ...(roleDisposition !== 'EXPIRED' ? [{ value: ROLE_DISPOSITION_ACTIONS.expired, label: 'Mark as expired' }] : []),
        ...(roleDisposition !== 'INVALID' ? [{ value: ROLE_DISPOSITION_ACTIONS.invalid, label: 'Mark as invalid' }] : []),
        ...(roleDisposition !== 'ACTIVE' ? [{ value: ROLE_DISPOSITION_ACTIONS.active, label: 'Restore to active' }] : []),
      ],
    },
    ...APPLICATION_STATUSES,
  ].filter((item) => !item.group || item.items.length > 0);
  const isShortlisted = currentStatus === 'shortlisted';
  const isRejected = currentStatus === 'rejected';
  const isArchived = currentStatus === 'archived';
  const isPassed = isRejected || isArchived;
  const isSubmitted = currentStatus === 'applied' || currentStatus === 'submitted';
  const alreadyApplied = isSubmitted || ['interviewing', 'offer'].includes(currentStatus);
  const hasRecordedApplication = ['applied', 'submitted', 'interviewing', 'offer'].includes(currentStatus);
  const canPrepare = roleDisposition === 'ACTIVE' && hasUsableApplicationUrl(job) && (!job?.preparation_block_reason || (job?.source?.manual_import && job?.posting_status === 'UNVERIFIED')) && !job?.fictional_demo;
  const importedUnverified = !canPrepare && (job?.posting_status === 'UNVERIFIED' || Boolean(job?.source?.manual_import));
  const primaryAction = hasRecordedApplication
    ? { label: 'Track response', color: JOB_ACTION_COLORS.track, icon: <ClipboardList size={14} />, run: (event) => onTrackApplication?.(job, event.currentTarget) }
    : canPrepare && !alreadyApplied
      ? { label: defaultAutofillLabel, color: JOB_ACTION_COLORS.prepare, icon: <Zap size={14} />, run: () => onPrepareDefault?.(job), loading: preparationLoading, disabled: preparationDisabled || !onPrepareDefault }
      : importedUnverified
        ? { label: 'Verify role', color: JOB_ACTION_COLORS.verify, icon: <ShieldCheck size={14} />, run: () => onInspect?.(job) }
        : { label: 'Review role', color: JOB_ACTION_COLORS.review, icon: <ClipboardList size={14} />, run: () => onInspect?.(job) };
  const statusMeta = getApplicationStatusMeta(currentStatus);
  const remote = job?.track === 'GLOBAL_REMOTE' || job?.country_code === 'REMOTE';
  const needsPostingRecheck = shortlistMode && !alreadyApplied && job?.application_eligible === true && !postingCheckIsFresh(job);
  const location = formatJobLocation(job, remote ? 'Global remote' : 'Location unverified');
  const compensation = formatJobPay(job);
  const displayDate = getJobDisplayDate(job);
  const pipelineDate = displayDate
    ? new Date(displayDate.value).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })
    : null;

  if (shortlistMode) {
    return (
      <PipelineRoleRow
        job={job} id={id} url={url} score={score} fitAssessed={fitAssessed} currentStatus={currentStatus}
        statusMeta={statusMeta} roleDisposition={roleDisposition} alreadyApplied={alreadyApplied}
        hasRecordedApplication={hasRecordedApplication} canPrepare={canPrepare}
        remote={remote} location={location} compensation={compensation} pipelineDate={pipelineDate} displayDate={displayDate}
        needsPostingRecheck={needsPostingRecheck} selected={selected} inspected={inspected} selectable={selectable}
        isKeyboardActive={isKeyboardActive} onToggleSelect={onToggleSelect} onInspect={onInspect}
        onSignalFilter={onSignalFilter} onStatusChange={onStatusChange} onRoleDispositionChange={onRoleDispositionChange}
        onOutreach={onOutreach} onPrepareAlternate={onPrepareAlternate} onPrepareDefault={onPrepareDefault}
        defaultAutofillLabel={defaultAutofillLabel} alternateAutofillOptions={alternateAutofillOptions}
        onTrackApplication={onTrackApplication} preparationLoading={preparationLoading}
        preparationDisabled={preparationDisabled} onMarkSubmitted={onMarkSubmitted}
      />
    );
  }

  return (
    <Card withBorder padding="md"
      bg={selected ? 'var(--mantine-primary-color-light)' : undefined}
      style={isKeyboardActive ? { outline: '2px solid var(--mantine-primary-color-filled)', outlineOffset: -2 } : undefined}>
      <Flex align="center" gap="md" wrap="wrap">
        <Group gap="xs" wrap="nowrap">
          {selectable && (
            <Checkbox
              checked={selected}
              onChange={() => onToggleSelect?.(id)}
              aria-label={`Select ${job?.title || 'role'} at ${job?.company || 'company'}`}
              size="xs"
            />
          )}
          <Stack gap={2} align="center" aria-label={fitAssessed ? `Fit score ${score} out of 100` : 'Fit not assessed'}>
            <Text fw={700} c={fitAssessed ? (score >= 80 ? 'gray' : score >= 65 ? 'yellow' : 'dimmed') : 'dimmed'}>{fitAssessed ? score : '—'}</Text>
            <Text size="xs" c="dimmed">{fitAssessed ? 'FIT' : 'NOT ASSESSED'}</Text>
          </Stack>
        </Group>

        <Stack gap={4} flex="1 1 280px" miw={0}>
          <Group gap="xs" wrap="nowrap">
            <Anchor component="button" type="button" fw={600} ta="left" aria-label={`View details: ${job?.title || 'Untitled role'}`} onClick={() => onInspect?.(job)}>
              {job?.title || 'Untitled role'}
            </Anchor>
            {url && (
              <Tooltip label="Open exact job posting">
                <ActionIcon component="a" href={url} target="_blank" rel="noreferrer" variant="subtle" color="gray" size="sm" aria-label="Open exact job posting">
                  <ExternalLink size={15} />
                </ActionIcon>
              </Tooltip>
            )}
          </Group>

          <Group c="dimmed" fz="sm" gap="sm" wrap="wrap">
            <Group gap={4}><Building2 size={13} />{job?.company || 'Employer unlisted'}</Group>
            <Group gap={4}><MapPin size={13} />{location}</Group>
            {compensation && <Group gap={4}><Wallet size={13} />{compensation}</Group>}
            {job?.work_mode && !compensation && <span>{job.work_mode}</span>}
          </Group>
        </Stack>

        <Stack gap={4} align="flex-start" maw="100%">
          <Badge color={sponsorshipColor(job)} variant="light" size="sm"
            component={onSignalFilter ? 'button' : 'span'} type={onSignalFilter ? 'button' : undefined}
            onClick={onSignalFilter ? () => onSignalFilter(getJobSignal(job)) : undefined}
            aria-label={onSignalFilter ? `Filter by signal: ${jobSignalLabel(job)}` : undefined}
            style={onSignalFilter ? { cursor: 'pointer' } : undefined}
          >
            {jobSignalLabel(job)}
          </Badge>
          <Group gap={5} wrap="wrap">
            {job?.level && <Badge variant="outline" color="gray" size="xs">{getSeniorityLabel(job.level)}</Badge>}
            {job?.required_years_experience && job.required_years_experience !== 'Missing / unstated' && (
              <Badge variant="outline" color="gray" size="xs">{job.required_years_experience} YOE req</Badge>
            )}
            {job?.delta && <Badge variant="light" color={DELTA_COLORS[job.delta] || 'gray'} size="xs">{job.delta.replaceAll('_', ' ')}</Badge>}
            {needsPostingRecheck && <Badge variant="light" color="orange" size="xs">Posting check needed</Badge>}
            {roleDisposition !== 'ACTIVE' && <Badge variant="light" color={roleDisposition === 'EXPIRED' ? 'gray' : 'red'} size="xs">{roleDisposition === 'EXPIRED' ? 'Expired' : 'Invalid'}</Badge>}
            {currentStatus !== 'not_applied' && !shortlistMode && (
              <Badge variant="light" color={statusMeta.color} size="xs">
                {statusMeta.label}
              </Badge>
            )}
          </Group>
        </Stack>

        {shortlistMode && (
          <Stack gap={4}>
            <Group gap={4}><CalendarDays size={12} /><Text size="xs" c="dimmed">{job?.pipeline_date_label || 'Date'}</Text></Group>
            <Text size="sm" fw={600}>{pipelineDate || '—'}</Text>
          </Stack>
        )}

        <Group gap="xs" wrap="wrap">
          {shortlistMode ? (
            <>
              <Button size="xs" variant="filled" color={primaryAction.color} leftSection={primaryAction.icon} loading={primaryAction.loading} disabled={primaryAction.disabled} onClick={primaryAction.run}>
                {primaryAction.loading ? 'Preparing…' : primaryAction.label}
              </Button>
                {alreadyApplied ? (
                <Badge variant="light" color={statusMeta.color} leftSection={<BadgeCheck size={13} />}>
                  {statusMeta.label}
                </Badge>
              ) : (
                <Select
                  aria-label="Application status and role validity"
                  size="xs"
                  w={142}
                  data={statusSelectOptions}
                  value={currentStatus}
                  onChange={(value) => {
                    if (value === ROLE_DISPOSITION_ACTIONS.expired) onRoleDispositionChange?.(job, 'EXPIRED');
                    else if (value === ROLE_DISPOSITION_ACTIONS.invalid) onRoleDispositionChange?.(job, 'INVALID');
                    else if (value === ROLE_DISPOSITION_ACTIONS.active) onRoleDispositionChange?.(job, 'ACTIVE');
                    else if (value) onStatusChange?.(id, value, job);
                  }}
                  allowDeselect={false}
                  comboboxProps={{ withinPortal: true }}
                />
              )}
              <Menu position="bottom-end" withinPortal>
                <Menu.Target>
                  <Button size="xs" variant="default" leftSection={<MoreHorizontal size={14} />}>Actions</Button>
                </Menu.Target>
                <Menu.Dropdown>
                  {roleDisposition !== 'EXPIRED' && <Menu.Item leftSection={<Clock size={15} />} onClick={() => onRoleDispositionChange?.(job, 'EXPIRED')}>Mark expired</Menu.Item>}
                  {roleDisposition !== 'INVALID' && <Menu.Item leftSection={<Ban size={15} />} onClick={() => onRoleDispositionChange?.(job, 'INVALID')}>Mark invalid</Menu.Item>}
                  {roleDisposition !== 'ACTIVE' && <Menu.Item leftSection={<RotateCcw size={15} />} onClick={() => onRoleDispositionChange?.(job, 'ACTIVE')}>Restore to active roles</Menu.Item>}
                  {(onPrepareAlternate || onMarkSubmitted || onTrackApplication || onOutreach) && <Menu.Divider />}
                  {!alreadyApplied && onPrepareAlternate && alternateAutofillOptions.map(({ engine, label }) => (
                    <Menu.Item key={engine} leftSection={<Terminal size={15} />} disabled={preparationDisabled} onClick={() => onPrepareAlternate(job, engine)}>
                      {preparationLoading ? 'Preparing…' : label}
                    </Menu.Item>
                  ))}
                  {!alreadyApplied && onMarkSubmitted && (
                    <Menu.Item leftSection={<BadgeCheck size={15} />} onClick={() => onMarkSubmitted(job)}>Mark as applied</Menu.Item>
                  )}
                  {onTrackApplication && (
                    <Menu.Item leftSection={<ClipboardList size={15} />} onClick={(event) => {
                      onTrackApplication(job, menuTriggerFromEvent(event));
                    }}>Notes & follow-up</Menu.Item>
                  )}
                  {onOutreach && (
                    <Menu.Item leftSection={<MessageSquareText size={15} />} onClick={() => onOutreach(job)}>Draft outreach</Menu.Item>
                  )}
                </Menu.Dropdown>
              </Menu>
            </>
          ) : (
            <>
              <Tooltip label={isShortlisted ? 'Remove from saved roles' : 'Save this role'}>
                <ActionIcon
                  variant={isShortlisted ? 'light' : 'subtle'}
                  color="yellow"
                  size="md"
                  onClick={() => onStatusChange?.(id, isShortlisted ? 'not_applied' : 'shortlisted', job)}
                  aria-label={isShortlisted ? 'Remove from saved roles' : 'Save this role'}
                >
                  <Star size={16} fill={isShortlisted ? 'currentColor' : 'none'} />
                </ActionIcon>
              </Tooltip>
              <Tooltip label={isArchived ? 'Restore role' : isRejected ? 'Rejected by employer' : 'Archive role'}>
                <ActionIcon
                  variant={isPassed ? 'light' : 'subtle'}
                  color="orange"
                  size="md"
                  disabled={isRejected}
                  onClick={() => onStatusChange?.(id, isArchived ? 'not_applied' : 'archived', job)}
                  aria-label={isArchived ? 'Restore role' : isRejected ? 'Rejected by employer' : 'Archive role'}
                >
                  <ThumbsDown size={16} />
                </ActionIcon>
              </Tooltip>
              <Menu position="bottom-end" withinPortal>
                <Menu.Target>
                  <ActionIcon variant="subtle" color="gray" size="md" aria-label="Role validity actions"><MoreHorizontal size={16} /></ActionIcon>
                </Menu.Target>
                <Menu.Dropdown>
                  {roleDisposition !== 'EXPIRED' && <Menu.Item leftSection={<Clock size={15} />} onClick={() => onRoleDispositionChange?.(job, 'EXPIRED')}>Mark expired</Menu.Item>}
                  {roleDisposition !== 'INVALID' && <Menu.Item leftSection={<Ban size={15} />} onClick={() => onRoleDispositionChange?.(job, 'INVALID')}>Mark invalid</Menu.Item>}
                  {roleDisposition !== 'ACTIVE' && <Menu.Item leftSection={<RotateCcw size={15} />} onClick={() => onRoleDispositionChange?.(job, 'ACTIVE')}>Restore to active roles</Menu.Item>}
                </Menu.Dropdown>
              </Menu>
            </>
          )}
        </Group>
      </Flex>
    </Card>
  );
}

function PipelineRoleRow({
  job, id, url, score, fitAssessed, currentStatus, statusMeta, roleDisposition, alreadyApplied,
  hasRecordedApplication, canPrepare, location, compensation, pipelineDate, displayDate,
  needsPostingRecheck, selected, inspected, selectable, isKeyboardActive, onToggleSelect, onInspect,
  onSignalFilter, onStatusChange, onRoleDispositionChange, onOutreach, onPrepareAlternate,
  onPrepareDefault, onTrackApplication, preparationLoading, preparationDisabled,
  onMarkSubmitted, defaultAutofillLabel, alternateAutofillOptions,
}) {
  const primary = hasRecordedApplication
    ? { label: 'Track application', color: JOB_ACTION_COLORS.track, run: (event) => onTrackApplication?.(job, event.currentTarget) }
    : canPrepare && !alreadyApplied
      ? { label: preparationLoading ? 'Preparing…' : defaultAutofillLabel, color: JOB_ACTION_COLORS.prepare, run: () => onPrepareDefault?.(job), loading: preparationLoading, disabled: preparationDisabled || !onPrepareDefault }
      : { label: 'Review role', color: JOB_ACTION_COLORS.review, run: () => onInspect?.(job) };

  return (
    <div role="row" className={`pipeline-role-row${selected ? ' is-selected' : ''}${inspected ? ' is-inspected' : ''}${isKeyboardActive ? ' is-keyboard-active' : ''}`}>
      <div className="pipeline-role-identity" role="cell">
        {selectable && <Checkbox size="xs" checked={selected} onChange={() => onToggleSelect?.(id)} aria-label={`Select ${job.title || 'role'} at ${job.company || 'company'}`} />}
        <div className="pipeline-role-copy">
          <Group gap={5} wrap="nowrap" className="pipeline-role-title-line">
            <Anchor id={`pipeline-role-title-${encodeURIComponent(id)}`} component="button" type="button" aria-current={inspected || undefined} onClick={() => onInspect?.(job)} className="pipeline-role-title">{job.title || 'Untitled role'}</Anchor>
            {url && <Tooltip label="Open exact job posting"><ActionIcon component="a" href={url} target="_blank" rel="noreferrer" variant="subtle" color="gray" size="xs" aria-label="Open exact job posting"><ExternalLink size={13} /></ActionIcon></Tooltip>}
          </Group>
          <Text size="xs" className="pipeline-role-meta">
            <strong>{job.company || 'Employer unlisted'}</strong>
            {` · ${location}`}
            {compensation ? ` · ${compensation}` : ''}
          </Text>
        </div>
      </div>
      <div className="pipeline-fit-cell" role="cell" aria-label={fitAssessed ? `Fit score ${score} out of 100` : 'Fit not assessed'}>
        <span className="pipeline-fit-label" aria-hidden="true">Fit </span><strong data-high-fit={fitAssessed && score >= 80}>{fitAssessed ? score : '—'}</strong>
      </div>
      <div className="pipeline-signal-cell" role="cell">
        <Badge color={sponsorshipColor(job)} variant="light" size="sm" className="pipeline-signal"
          component={onSignalFilter ? 'button' : 'span'} type={onSignalFilter ? 'button' : undefined}
          onClick={onSignalFilter ? () => onSignalFilter(getJobSignal(job)) : undefined}
          aria-label={onSignalFilter ? `Filter by signal: ${jobSignalLabel(job)}` : undefined}>
          {jobSignalLabel(job)}
        </Badge>
        {needsPostingRecheck && <Text size="xs" className="pipeline-check-needed">Check posting</Text>}
        {roleDisposition !== 'ACTIVE' && <Badge size="xs" variant="light" color={roleDisposition === 'EXPIRED' ? JOB_ACTION_COLORS.review : JOB_ACTION_COLORS.verify}>{roleDisposition === 'EXPIRED' ? 'Expired role' : 'Invalid role'}</Badge>}
      </div>
      <div className="pipeline-stage-cell" role="cell">
        <Menu position="bottom-start" withinPortal>
          <Menu.Target><Button variant="subtle" size="compact-xs" color={statusMeta.color} rightSection={<ChevronDown size={12} />} aria-label={`Change stage, currently ${statusMeta.label}`}>{statusMeta.label}</Button></Menu.Target>
          <Menu.Dropdown>
            {APPLICATION_STATUSES.map((status) => <Menu.Item key={status.value} onClick={() => status.value !== currentStatus && onStatusChange?.(id, status.value, job)}>{status.label}</Menu.Item>)}
          </Menu.Dropdown>
        </Menu>
      </div>
      <div className="pipeline-date-cell" role="cell" aria-label={displayDate ? `${displayDate.label}: ${pipelineDate}` : 'Date not recorded'}>
        {displayDate ? <>
          <Text component="time" dateTime={displayDate.value} size="xs">{pipelineDate}</Text>
          <Text size="xs" c="dimmed">{displayDate.label}</Text>
        </> : <Text size="xs" title="No saved, applied, discovery or check date recorded">Unknown</Text>}
      </div>
      <Group gap={5} wrap="nowrap" className="pipeline-row-actions" role="cell">
        <Button size="xs" variant="filled" color={primary.color} loading={primary.loading} disabled={primary.disabled} onClick={primary.run}>{primary.label}</Button>
        <Menu position="bottom-end" withinPortal>
          <Menu.Target><ActionIcon variant="default" size="sm" aria-label={`More actions for ${job.title || 'role'}`}><MoreHorizontal size={15} /></ActionIcon></Menu.Target>
          <Menu.Dropdown>
            {roleDisposition !== 'EXPIRED' && <Menu.Item leftSection={<Clock size={14} />} onClick={() => onRoleDispositionChange?.(job, 'EXPIRED')}>Mark expired</Menu.Item>}
            {roleDisposition !== 'INVALID' && <Menu.Item leftSection={<Ban size={14} />} onClick={() => onRoleDispositionChange?.(job, 'INVALID')}>Mark invalid</Menu.Item>}
            {roleDisposition !== 'ACTIVE' && <Menu.Item leftSection={<RotateCcw size={14} />} onClick={() => onRoleDispositionChange?.(job, 'ACTIVE')}>Restore active role</Menu.Item>}
            {(onPrepareAlternate || onMarkSubmitted || onTrackApplication || onOutreach) && <Menu.Divider />}
            {!alreadyApplied && onPrepareAlternate && alternateAutofillOptions.map(({ engine, label }) => (
              <Menu.Item key={engine} leftSection={<Terminal size={14} />} disabled={preparationDisabled} onClick={() => onPrepareAlternate(job, engine)}>{preparationLoading ? 'Preparing…' : label}</Menu.Item>
            ))}
            {!alreadyApplied && onMarkSubmitted && <Menu.Item leftSection={<BadgeCheck size={14} />} onClick={() => onMarkSubmitted(job)}>Mark as applied</Menu.Item>}
            {onTrackApplication && <Menu.Item leftSection={<ClipboardList size={14} />} onClick={(event) => {
              onTrackApplication(job, menuTriggerFromEvent(event));
            }}>Notes & follow-up</Menu.Item>}
            {onOutreach && <Menu.Item leftSection={<MessageSquareText size={14} />} onClick={() => onOutreach(job)}>Draft outreach</Menu.Item>}
          </Menu.Dropdown>
        </Menu>
      </Group>
    </div>
  );
}
