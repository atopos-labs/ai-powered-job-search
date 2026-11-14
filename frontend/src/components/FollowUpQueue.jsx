import { useState } from 'react';
import { ActionIcon, Badge, Button, Group, Loader, SegmentedControl, Stack, Text, Menu, Accordion } from '@mantine/core';
import { Check, Clock, ExternalLink, ListTodo } from 'lucide-react';

const DEFAULT_ACTIONS = new Set([
  'Review the job and record the next concrete application step.',
  'Track employer response and update the application stage when it changes.',
]);

function formatLocalDateTime(dueStr) {
  if (!dueStr) return 'Unscheduled';
  const clean = String(dueStr).slice(0, 10);
  const dateObj = new Date(`${clean}T00:00:00`);
  return dateObj.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
}

function queueDueLabel(item) {
  if (!item.next_action_due_at) return 'Unscheduled';
  const due = String(item.next_action_due_at).slice(0, 10);
  const now = new Date();
  const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
  if (due < today) return `Overdue · ${formatLocalDateTime(due)}`;
  if (due === today) return 'Due today';
  return `Due ${formatLocalDateTime(due)}`;
}

function dueColor(item) {
  if (!item.next_action_due_at) return 'gray';
  const due = String(item.next_action_due_at).slice(0, 10);
  const now = new Date();
  const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
  return due < today ? 'red' : due === today ? 'orange' : 'blue';
}

export default function FollowUpQueue({ queue, loading, onEdit, onComplete, onSnooze, defaultOpen = false }) {
  const [showAll, setShowAll] = useState(false);
  const [filter, setFilter] = useState('all');

  const now = new Date();
  const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
  const allItems = Array.isArray(queue?.items) ? queue.items : [];

  const filteredItems = allItems.filter((item) => {
    if (filter === 'all') return true;
    const due = item.next_action_due_at ? String(item.next_action_due_at).slice(0, 10) : null;
    if (filter === 'overdue') return due && due < today;
    if (filter === 'today') return due && due === today;
    if (filter === 'upcoming') return due && due > today;
    if (filter === 'unscheduled') return !due;
    return true;
  });

  const visibleItems = showAll ? filteredItems : filteredItems.slice(0, 5);

  return (
    <Accordion variant="separated" defaultValue={defaultOpen ? 'follow-ups' : undefined}>
      <Accordion.Item value="follow-ups">
        <Accordion.Control>
          <Group justify="space-between" wrap="wrap">
            <Group gap="sm">
              <ListTodo size={18} aria-hidden="true" />
              <Stack gap={2}>
                <Text fw={600}>Follow-ups</Text>
                <Text size="xs" c="dimmed">Due dates and next steps</Text>
              </Stack>
            </Group>
            <Group gap="xs">
              {queue?.overdue_count > 0 && <Badge color="red" variant="light">{queue.overdue_count} overdue</Badge>}
              {queue?.due_today_count > 0 && <Badge color="orange" variant="light">{queue.due_today_count} due today</Badge>}
              {queue?.upcoming_count > 0 && <Badge color="blue" variant="light">{queue.upcoming_count} upcoming</Badge>}
              <Badge color="gray" variant="light">{loading ? 'Loading' : `${allItems.length} open`}</Badge>
            </Group>
          </Group>
        </Accordion.Control>
        <Accordion.Panel>
        {loading ? (
          <Group py="sm"><Loader size="xs" /><Text size="sm" c="dimmed">Loading follow-ups…</Text></Group>
        ) : allItems.length === 0 ? (
          <Text size="sm" c="dimmed">No open follow-ups. Add a next action from a saved role.</Text>
        ) : (
          <Stack gap="xs">
            <Group justify="space-between" align="center" wrap="wrap" gap="xs">
              <SegmentedControl
                size="xs"
                value={filter}
                onChange={setFilter}
                data={[
                  { label: `All (${allItems.length})`, value: 'all' },
                  { label: `Overdue (${queue?.overdue_count || 0})`, value: 'overdue' },
                  { label: `Today (${queue?.due_today_count || 0})`, value: 'today' },
                  { label: `Upcoming (${queue?.upcoming_count || 0})`, value: 'upcoming' },
                ]}
              />
            </Group>

            {filteredItems.length === 0 ? (
              <Text size="sm" c="dimmed" py="xs">No follow-ups matching “{filter}”.</Text>
            ) : (
              <div className="follow-up-list" role="list" aria-label="Open follow-ups">
                {visibleItems.map((item) => {
                  const action = String(item.next_action || '').trim();
                  const showAction = action && !DEFAULT_ACTIONS.has(action);
                  return (
                    <div className="follow-up-row" key={item.job_id} role="listitem">
                      <div className="follow-up-copy">
                        <Stack gap={2}>
                          <Group className="follow-up-title" gap={4} wrap="nowrap">
                            <Text size="sm" fw={600} lineClamp={2}>{item.title || item.job_id}</Text>
                            {item.apply_url && (
                              <ActionIcon component="a" href={item.apply_url} target="_blank" rel="noreferrer" variant="subtle" size="md" aria-label="Open job posting">
                                <ExternalLink size={14} />
                              </ActionIcon>
                            )}
                          </Group>
                          <Text size="xs" c="dimmed">
                            {[item.company, item.country_code].filter(Boolean).join(' · ')}
                          </Text>
                          {showAction && <Text size="xs" mt={4}>{action}</Text>}
                        </Stack>
                      </div>
                      <Group className="follow-up-actions" gap="xs" wrap="nowrap">
                        <Badge color={dueColor(item)} variant="light">{queueDueLabel(item)}</Badge>
                        <Button size="xs" variant="default" onClick={(event) => onEdit(item, event.currentTarget)}>Edit</Button>
                        <Menu shadow="md" width={140}>
                          <Menu.Target>
                            <Button size="xs" variant="subtle" leftSection={<Clock size={12} />}>Snooze</Button>
                          </Menu.Target>
                          <Menu.Dropdown>
                            <Menu.Item onClick={() => onSnooze(item, 1)}>+1 day</Menu.Item>
                            <Menu.Item onClick={() => onSnooze(item, 3)}>+3 days</Menu.Item>
                            <Menu.Item onClick={() => onSnooze(item, 7)}>+7 days</Menu.Item>
                            <Menu.Item onClick={() => onSnooze(item, 14)}>+14 days</Menu.Item>
                          </Menu.Dropdown>
                        </Menu>
                        <Button size="xs" color="blue" variant="light" leftSection={<Check size={13} />} onClick={() => onComplete(item)}>Done</Button>
                      </Group>
                    </div>
                  );
                })}
              </div>
            )}

            {filteredItems.length > 5 && (
              <Group justify="space-between" align="center">
                <Text size="xs" c="dimmed">{showAll ? `Showing all ${filteredItems.length}` : `Showing 5 of ${filteredItems.length}`}</Text>
                <Button size="xs" variant="subtle" onClick={() => setShowAll((value) => !value)}>
                  {showAll ? 'Show fewer' : `Show all ${filteredItems.length}`}
                </Button>
              </Group>
            )}
          </Stack>
        )}
        </Accordion.Panel>
      </Accordion.Item>
    </Accordion>
  );
}
