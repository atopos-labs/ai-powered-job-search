import { useEffect, useRef } from 'react';
import { Button, Code, ScrollArea, Text, Title } from '@mantine/core';
import { Activity, ChevronDown, Terminal } from 'lucide-react';
import SearchActivity from '../components/discovery/SearchActivity';

export default function ScoutView({
  isRunning, runStatus, onStop, canStop, stopRequest, logs, progress, completedBatch,
  onReview, traceEvents, traceAgent, onSetup, countryName, focusRunHeading, dryRun, reconnecting,
}) {
  const activityTitle = useRef(null);
  useEffect(() => {
    if (focusRunHeading.current && activityTitle.current) {
      focusRunHeading.current = false;
      activityTitle.current.focus({ preventScroll: true });
    }
  }, [focusRunHeading]);
  const hasRun = Boolean(isRunning || runStatus || completedBatch || logs.length || progress);
  if (!hasRun) return <section className="find-run-empty">
    <Activity size={26} aria-hidden="true" />
    <h2>No search activity yet</h2>
    <p>Start a search to see which sources were checked and which roles matched.</p>
    <Button variant="default" onClick={onSetup}>Set up a search</Button>
  </section>;

  return <div className="find-run-panel">
    <SearchActivity titleRef={activityTitle} progress={progress} isRunning={isRunning} status={runStatus}
      batch={completedBatch} onReview={onReview} onStop={onStop} canStop={canStop} stopRequest={stopRequest}
      countryName={countryName} dryRun={dryRun} reconnecting={reconnecting} recovered={logs.some(line => line.startsWith('[RECOVERY]'))}
      errorMessage={logs.findLast(line => line.startsWith('[ERROR]'))?.slice(7).trim()} />
    {(traceEvents.length > 0 || logs.length > 0) && <details className="find-diagnostics">
      <summary><Terminal size={16} aria-hidden="true" />Diagnostics and run logs<ChevronDown size={16} aria-hidden="true" /></summary>
      {traceEvents.length > 0 && <section aria-label="Call trace">
        <Title order={3} size="h4">Call trace</Title>
        <Text size="sm" c="dimmed">{traceAgent.cli} · {traceAgent.model} · {traceEvents.length} events</Text>
        {traceAgent.analysis && <Text size="sm" c="dimmed">{traceAgent.analysis}</Text>}
        <ScrollArea.Autosize mah={330}><ol className="trace-list">
          {traceEvents.slice(-60).reverse().map(event => <li key={event.id}>
            <time>{event.time}</time><div><strong>{event.title}</strong><small>{event.source} · {event.state || 'Info'}</small>
              {event.detail && <p>{event.detail}</p>}</div>
          </li>)}
        </ol></ScrollArea.Autosize>
      </section>}
      {logs.length > 0 && <ScrollArea h={240} type="auto" aria-label="Run log"><Code block>{logs.slice(-250).join('\n')}</Code></ScrollArea>}
    </details>}
  </div>;
}
