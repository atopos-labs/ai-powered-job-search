import { Tabs } from '@mantine/core';
import { Activity, Archive, SlidersHorizontal } from 'lucide-react';
import './find-jobs.css';

export default function FindJobsHeader({ isRunning }) {
  return <header className="find-masthead" data-enter>
    <h1>Find jobs</h1>
    <Tabs.List className="find-navigation" aria-label="Job discovery">
      <Tabs.Tab value="pipeline" leftSection={<SlidersHorizontal size={16} />}>Search setup</Tabs.Tab>
      <Tabs.Tab value="activity" leftSection={<Activity size={16} />}>Run status{isRunning && <span className="find-live-marker" aria-label="Running" />}</Tabs.Tab>
      <Tabs.Tab value="history" leftSection={<Archive size={16} />}>History</Tabs.Tab>
    </Tabs.List>
  </header>;
}
