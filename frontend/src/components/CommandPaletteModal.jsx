import { useEffect, useRef, useState } from 'react';
import {
  Badge,
  Group,
  Kbd,
  Loader,
  Modal,
  Stack,
  Text,
  TextInput,
  NavLink,
  ScrollArea,
} from '@mantine/core';
import {
  Activity,
  Briefcase,
  CalendarCheck,
  Compass,
  History,
  Search,
  SlidersHorizontal,
  UserRound,
} from 'lucide-react';
import { getApplicationStatusMeta } from '../utils/jobPresentation';
import { PRESETS } from '../utils/shortlistUrlState';
import { useQueryRequest } from '../hooks/useRequests';

const NAVIGATION_ACTIONS = [
  { id: 'nav-today', title: 'Today', subtitle: 'View follow-ups and priorities', icon: CalendarCheck, view: 'today' },
  { id: 'nav-pipeline', title: 'My jobs', subtitle: 'View saved jobs and application stages', icon: Briefcase, view: 'jobs', tab: 'pipeline' },
  { id: 'nav-scout', title: 'Find jobs', subtitle: 'Search for new roles', icon: Compass, view: 'find' },
  { id: 'nav-activity', title: 'Run status', subtitle: 'See progress and results for the latest search', icon: Activity, view: 'find', tab: 'activity' },
  { id: 'nav-history', title: 'Search history', subtitle: 'Review jobs from previous searches', icon: History, view: 'find', tab: 'history' },
  { id: 'nav-profile', title: 'Settings', subtitle: 'Manage your profile and preferences', icon: UserRound, view: 'settings' },
];

const presetAction = (preset) => ({
  id: `preset-${preset.id}`,
  title: preset.label,
  subtitle: 'Switch pipeline filters to this preset',
  icon: SlidersHorizontal,
  view: 'jobs',
  tab: 'pipeline',
  preset,
});

export default function CommandPaletteModal({
  opened,
  presets = PRESETS,
  onClose,
  onSelectJob,
  onNavigate,
}) {
  const [query, setQuery] = useState('');
  const [roleResults, setRoleResults] = useState([]);
  const [loading, setLoading] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef(null);
  const previousFocusRef = useRef(null);
  const { run, cancel } = useQueryRequest();

  // Store previously focused element on open and restore on close
  useEffect(() => {
    if (opened) {
      previousFocusRef.current = document.activeElement;
      setQuery('');
      setRoleResults([]);
      setActiveIndex(0);
      setTimeout(() => inputRef.current?.focus(), 50);
    } else if (previousFocusRef.current && typeof previousFocusRef.current.focus === 'function') {
      previousFocusRef.current.focus();
    }
  }, [opened]);

  // Search roles from backend when query is typed
  useEffect(() => {
    const q = query.trim();
    if (!q) {
      setRoleResults([]);
      setLoading(false);
      return undefined;
    }
    setLoading(true);
    const timer = setTimeout(() => {
      void run('Could not search roles', {
        url: `/api/jobs?country=ALL&is_shortlist_view=false&status=ALL&search=${encodeURIComponent(q)}&limit=12`,
      }, {
        strictJson: true, ignoreHttpError: true, setLoading,
        onSuccess: (data) => { setRoleResults(Array.isArray(data?.jobs) ? data.jobs : []); setActiveIndex(0); },
        onError: () => setRoleResults([]),
      });
    }, 180);

    return () => {
      clearTimeout(timer);
      cancel();
    };
  }, [query, run, cancel]);

  // Filter navigation actions
  const filteredNav = NAVIGATION_ACTIONS.filter((item) => {
    if (!query.trim()) return true;
    const q = query.toLowerCase();
    return item.title.toLowerCase().includes(q) || item.subtitle.toLowerCase().includes(q);
  });

  const filteredPresets = presets.map(presetAction).filter((item) => {
    if (!query.trim()) return true;
    const q = query.toLowerCase();
    return item.title.toLowerCase().includes(q) || item.subtitle.toLowerCase().includes(q);
  });

  // Flat list of selectable items
  const combinedItems = [
    ...filteredNav.map((item) => ({ type: 'nav', data: item })),
    ...filteredPresets.map((item) => ({ type: 'preset', data: item })),
    ...roleResults.map((job) => ({ type: 'job', data: job })),
  ];

  const handleSelectItem = (item) => {
    if (!item) return;
    onClose();
    if (item.type === 'job') {
      onSelectJob?.(item.data);
    } else if (item.type === 'nav') {
      onNavigate?.(item.data.view, item.data.tab, null);
    } else if (item.type === 'preset') {
      onNavigate?.(item.data.view, item.data.tab, item.data.preset);
    }
  };

  const handleKeyDown = (e) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      if (!combinedItems.length) return;
      const change = e.key === 'ArrowDown' ? 1 : -1;
      const next = (activeIndex + change + combinedItems.length) % combinedItems.length;
      setActiveIndex(next);
      document.getElementById(`workspace-result-${next}`)?.scrollIntoView({ block: 'nearest' });
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (combinedItems[activeIndex]) {
        handleSelectItem(combinedItems[activeIndex]);
      }
    } else if (e.key === 'Escape') {
      onClose();
    }
  };

  return (
    <Modal opened={opened} onClose={onClose} size="lg" centered title="Search workspace" classNames={{ content: 'workspace-command-dialog' }}>
      <Stack gap="sm">
        <TextInput
          ref={inputRef}
          value={query}
          onChange={(event) => { setQuery(event.currentTarget.value); setActiveIndex(0); }}
          onKeyDown={handleKeyDown}
          placeholder="Search role, company, or jump to a view…"
          leftSection={loading ? <Loader size={16} /> : <Search size={16} />}
          rightSection={<Kbd size="xs">Esc</Kbd>}
          autoComplete="off"
          aria-label="Search roles and views"
          role="combobox" aria-autocomplete="list" aria-expanded="true" aria-controls="workspace-search-results"
          aria-activedescendant={combinedItems[activeIndex] ? `workspace-result-${activeIndex}` : undefined}
        />
        <ScrollArea.Autosize mah={420} type="auto" offsetScrollbars>
          <Stack gap={4} id="workspace-search-results" role="listbox" aria-label="Matching commands and roles">
            {combinedItems.map((item, index) => {
              const { type, data } = item;
              const isJob = type === 'job';
              const Icon = isJob ? Briefcase : data.icon;
              const status = isJob ? getApplicationStatusMeta(data.application_status) : null;
              const heading = type === 'nav' ? 'Navigation' : type === 'preset' ? 'View presets' : `Roles & companies (${roleResults.length})`;
              return (
                <Stack key={isJob ? data.job_id || data.id || data.canonical_key : data.id} gap={4}>
                  {(index === 0 || combinedItems[index - 1].type !== type) && <Text size="xs" c="dimmed" fw={600}>{heading}</Text>}
                  <NavLink component="button" type="button" active={index === activeIndex}
                    onClick={() => handleSelectItem(item)} onMouseEnter={() => setActiveIndex(index)}
                    id={`workspace-result-${index}`} role="option" tabIndex={-1} aria-selected={index === activeIndex}
                    leftSection={<Icon size={16} />}
                    label={isJob ? data.title || 'Untitled role' : data.title}
                    description={isJob ? `${data.company || 'Unknown company'} · ${data.location || data.country_code || 'Market'}` : data.subtitle}
                    rightSection={isJob && <Group gap={4} wrap="nowrap">
                      <Badge size="xs" variant="outline" color="gray">{data.country_code || 'ALL'}</Badge>
                      <Badge size="xs" variant="light" color={status.color}>{status.label}</Badge>
                    </Group>} />
                </Stack>
              );
            })}
            {query.trim() && !loading && combinedItems.length === 0 && (
              <Stack align="center" gap="xs" py="xl">
                <Text size="sm" fw={600}>No matching roles or commands</Text>
                <Text size="xs" c="dimmed">Try searching for a different company or job title.</Text>
              </Stack>
            )}
          </Stack>
        </ScrollArea.Autosize>
        <Group gap="xs" c="dimmed">
          <Text size="xs"><Kbd size="xs">↑</Kbd> <Kbd size="xs">↓</Kbd> Move</Text>
          <Text size="xs"><Kbd size="xs">↵</Kbd> Select</Text>
          <Text size="xs"><Kbd size="xs">Esc</Kbd> Close</Text>
        </Group>
      </Stack>
    </Modal>
  );
}
