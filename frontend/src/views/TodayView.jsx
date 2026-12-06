import { useState } from 'react';
import { Alert, Button, Loader } from '@mantine/core';
import { ArrowDown, ArrowRight, ArrowUpRight, CalendarDays, FileText, ShieldCheck } from 'lucide-react';
import { useResourceQuery } from '../hooks/useRequests';
import FollowUpQueue from '../components/FollowUpQueue';
import './today.css';

const OPEN_PREPARATION_STATES = new Set(['STARTING', 'INSPECTING', 'READY_FOR_REVIEW', 'FILLING', 'NEEDS_USER', 'REVIEW_REQUIRED']);
const CLOSEABLE_PREPARATION_STATES = new Set(['READY_FOR_REVIEW', 'NEEDS_USER', 'REVIEW_REQUIRED']);

function TodaySection({ id, title, icon: Icon, count, children }) {
  return (
    <section id={id} className="daily-section" aria-labelledby={`${id}-heading`} tabIndex={-1}>
      <header className="daily-section-heading">
        <Icon size={17} aria-hidden="true" />
        <h2 id={`${id}-heading`}>{title}</h2>
        <span className="daily-section-count">{count}</span>
      </header>
      {children}
    </section>
  );
}

function RoleRow({ title, detail, children }) {
  return (
    <li className="daily-role">
      <div>
        <h3>{title}</h3>
        <p>{detail}</p>
      </div>
      <div className="daily-role-actions">{children}</div>
    </li>
  );
}

export default function TodayView({
  demo,
  queueError,
  onRetryQueue,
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
  const [queueOpen, setQueueOpen] = useState(true);
  const [queueFilter, setQueueFilter] = useState('all');
  const summary = data?.summary || {};
  const needsVerification = data?.needs_verification?.items || [];
  const readyToPrepare = data?.ready_to_prepare?.items || [];
  const sessions = preparationSessions.filter((item) => OPEN_PREPARATION_STATES.has(String(item.state || '').toUpperCase()));
  const verificationCount = summary.needs_verification_count ?? needsVerification.length;
  const preparationCount = summary.ready_to_prepare_count ?? readyToPrepare.length;
  const queueReady = !queueError && !followUpQueueLoading;
  const overdueCount = followUpQueue?.overdue_count ?? 0;
  const dueTodayCount = followUpQueue?.due_today_count ?? 0;
  const urgentCount = overdueCount + dueTodayCount;
  const openCount = followUpQueue?.items?.length ?? 0;
  const upcomingCount = followUpQueue?.upcoming_count ?? 0;
  const queueGroups = [
    { label: 'Overdue', key: 'overdue', count: overdueCount },
    { label: 'Due today', key: 'today', count: dueTodayCount },
    { label: 'Upcoming', key: 'upcoming', count: upcomingCount },
    { label: 'Unscheduled', key: 'unscheduled', count: Math.max(0, openCount - urgentCount - upcomingCount) },
  ];
  const asOf = followUpQueue?.as_of || data?.as_of;
  const date = asOf ? new Date(`${asOf}T00:00:00`) : new Date();

  function goToSection(id) {
    const section = document.getElementById(id);
    section?.focus({ preventScroll: true });
    section?.scrollIntoView({ block: 'start' });
  }

  function showFollowUps(filter = 'all') {
    setQueueOpen(true);
    setQueueFilter(filter);
    goToSection('today-follow-ups');
  }

  const metrics = [
    { label: 'Overdue', count: queueReady ? overdueCount : null, action: () => showFollowUps('overdue'), urgent: overdueCount > 0 },
    { label: 'Due today', count: queueReady ? dueTodayCount : null, action: () => showFollowUps('today') },
    { label: 'Need verification', count: loading || error ? null : verificationCount, action: () => goToSection('today-verification') },
    ...(!demo ? [{ label: 'Ready to prepare', count: loading || error ? null : preparationCount, action: () => goToSection('today-preparation') }] : []),
  ];

  let priorityTitle = 'You’re caught up on follow-ups';
  let priorityAction = <Button variant="default" onClick={() => onNavigateView?.('jobs')} rightSection={<ArrowUpRight size={16} />}>Open My jobs</Button>;
  let priorityCount = openCount;
  let priorityCountLabel = 'Open follow-ups';

  if (!queueReady) {
    priorityTitle = queueError ? 'Follow-ups are unavailable' : 'Loading follow-ups';
    priorityAction = queueError ? <Button variant="default" onClick={onRetryQueue}>Retry follow-ups</Button> : null;
  } else if (urgentCount > 0 || openCount > 0) {
    priorityTitle = urgentCount > 0 ? 'Follow-ups need attention' : 'Open follow-ups';
    priorityAction = <Button variant="default" onClick={() => showFollowUps()} rightSection={<ArrowDown size={16} />}>Review follow-ups</Button>;
    if (urgentCount > 0) {
      priorityCount = urgentCount;
      priorityCountLabel = 'Due now';
    }
  } else if (!loading && !error && verificationCount > 0) {
    priorityTitle = 'Saved roles need verification';
    priorityAction = <Button variant="default" onClick={() => goToSection('today-verification')} rightSection={<ArrowDown size={16} />}>Review roles</Button>;
    priorityCount = verificationCount;
    priorityCountLabel = 'Saved roles';
  } else if (!demo && !loading && !error && preparationCount > 0) {
    priorityTitle = 'Saved roles are ready to prepare';
    priorityAction = <Button variant="default" onClick={() => goToSection('today-preparation')} rightSection={<ArrowDown size={16} />}>Review roles</Button>;
    priorityCount = preparationCount;
    priorityCountLabel = 'Saved roles';
  }

  return (
    <section className="today-workspace daily-workspace" aria-labelledby="today-heading">
      <header className="daily-header">
        <div>
          <p className="daily-date"><CalendarDays size={14} aria-hidden="true" />{date.toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' })}</p>
          <h1 id="today-heading">Today</h1>
        </div>
        <div className="daily-nav-actions">
          <Button variant="default" onClick={() => onNavigateView?.('jobs')}>My jobs</Button>
          <Button onClick={() => onNavigateView?.('find')} rightSection={<ArrowUpRight size={16} />}>Find jobs</Button>
        </div>
      </header>

      <section className="daily-priority" aria-labelledby="today-priority-heading" aria-busy={followUpQueueLoading}>
        <div className="daily-priority-copy">
          <h2 id="today-priority-heading">{priorityTitle}</h2>
          {priorityAction}
        </div>
        <div className="daily-priority-count" aria-hidden={!queueReady || undefined}>
          <strong>{queueReady ? priorityCount : '—'}</strong>
          <span>{queueReady ? priorityCountLabel : 'Open follow-ups'}</span>
          {queueReady && openCount > 0 && (
            <div className="daily-distribution">
              <div className="daily-distribution-bar" aria-hidden="true">
                {queueGroups.filter(({ count }) => count > 0).map(({ key, count }) => (
                  <span key={key} data-due-group={key} style={{ flexGrow: count }} />
                ))}
              </div>
              <ul aria-label="Open follow-ups by due date">
                {queueGroups.map(({ label, key, count }) => (
                  <li key={key} data-due-group={key}><strong>{count}</strong> {label.toLowerCase()}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </section>

      <div className="daily-metrics" role="group" aria-label="Workload summary">
        {metrics.map(({ label, count, action, urgent }) => (
          <button key={label} className="daily-metric" type="button" onClick={action} disabled={count == null} data-urgent={urgent || undefined}>
            <span className="daily-metric-label">{label}</span>
            <strong>{count ?? '—'}</strong>
            <ArrowUpRight size={16} aria-hidden="true" />
          </button>
        ))}
      </div>

      <div className="daily-content">
        <section id="today-follow-ups" className="daily-section" aria-label="Follow-ups" tabIndex={-1}>
          {queueError ? (
            <Alert color="red" title="Follow-ups could not load">
              {queueError} <Button variant="default" size="xs" onClick={onRetryQueue}>Retry</Button>
            </Alert>
          ) : (
            <FollowUpQueue
              queue={followUpQueue}
              asOf={asOf}
              loading={followUpQueueLoading}
              open={queueOpen}
              onOpenChange={setQueueOpen}
              filter={queueFilter}
              onFilterChange={setQueueFilter}
              onEdit={onEditFollowUp}
              onComplete={onCompleteFollowUp}
              onSnooze={onSnoozeQueueItem}
            />
          )}
        </section>

        <div className="daily-role-sections">
          {loading && <p className="daily-empty daily-loading" role="status"><Loader size="xs" /> Loading posting checks and preparation…</p>}
          {error && <Alert color="red" title="Today did not load">{error} <Button size="xs" variant="default" onClick={refresh}>Retry</Button></Alert>}

          {sessions.length > 0 && (
            <TodaySection id="today-sessions" title="Application sessions" icon={FileText} count={sessions.length}>
              <ul className="daily-role-list">
                {sessions.map((session) => (
                  <RoleRow key={session.session_id} title={session.title || 'Application preparation'} detail={[session.company || 'Employer', session.state?.replaceAll('_', ' ').toLowerCase(), session.review_counts && `${session.review_counts.verified} of ${session.review_counts.discovered} verified · ${session.review_counts.unresolved} unresolved`].filter(Boolean).join(' · ')}>
                    <Button size="xs" variant="default" onClick={() => onInspectJob?.(session.job_id)}>Open role</Button>
                    {CLOSEABLE_PREPARATION_STATES.has(String(session.state || '').toUpperCase()) && <Button size="xs" variant="light" onClick={() => onClosePreparation?.(session)}>Complete session</Button>}
                  </RoleRow>
                ))}
              </ul>
            </TodaySection>
          )}

          {!loading && !error && (
            <TodaySection id="today-verification" title="Needs verification" icon={ShieldCheck} count={verificationCount}>
              {needsVerification.length === 0 ? <p className="daily-empty">No imported roles need verification.</p> : (
                <ul className="daily-role-list">
                  {needsVerification.map((role) => (
                    <RoleRow key={role.job_id} title={role.title || 'Untitled role'} detail={`${role.company || 'Employer'} · ${role.country_code || 'Market'} · ${role.source_site || 'Imported'}`}>
                      <Button size="xs" variant="default" onClick={() => onInspectJob?.(role.job_id)}>Review evidence</Button>
                      {role.exact_apply_url && <Button component="a" href={role.exact_apply_url} target="_blank" rel="noreferrer" size="xs" variant="subtle" aria-label={`Open exact requisition for ${role.title || 'untitled role'}`}><ArrowUpRight size={16} /></Button>}
                    </RoleRow>
                  ))}
                </ul>
              )}
              {verificationCount > needsVerification.length && <Button className="daily-section-link" size="xs" variant="subtle" onClick={() => onApplyPreset?.('needs_verification')} rightSection={<ArrowRight size={15} />}>View all in My jobs</Button>}
            </TodaySection>
          )}

          {!demo && !loading && !error && (
            <TodaySection id="today-preparation" title="Ready to prepare" icon={FileText} count={preparationCount}>
              {readyToPrepare.length === 0 ? (
                <>
                  <p className="daily-empty">No roles have an application link yet.</p>
                  <Button className="daily-section-link" size="xs" variant="subtle" onClick={() => onNavigateView?.('find')} rightSection={<ArrowRight size={15} />}>Find jobs</Button>
                </>
              ) : (
                <>
                  <p className="daily-section-note">Review fit and eligibility before applying.</p>
                  <ul className="daily-role-list">
                    {readyToPrepare.map((role) => (
                      <RoleRow key={role.job_id} title={role.title || 'Untitled role'} detail={`${role.company || 'Employer'}${role.fit_score != null ? ` · Fit ${role.fit_score}` : ''}${role.is_drafting ? ' · preparation in progress' : ''}`}>
                        <Button size="xs" variant="light" onClick={() => onStartAutofill?.(role.job_id)}>{role.is_drafting ? 'Resume preparation' : 'Prepare application'}</Button>
                        <Button size="xs" variant="default" onClick={() => onInspectJob?.(role.job_id)}>Review</Button>
                      </RoleRow>
                    ))}
                  </ul>
                </>
              )}
            </TodaySection>
          )}
        </div>
      </div>
    </section>
  );
}
