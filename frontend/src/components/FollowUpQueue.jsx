import { useState } from 'react';
import { Accordion, ActionIcon, Button, Loader, Menu } from '@mantine/core';
import { ArrowUpRight, Check, Clock, ListTodo } from 'lucide-react';

const DEFAULT_ACTIONS = new Set([
  'Review the job and record the next concrete application step.',
  'Track employer response and update the application stage when it changes.',
]);

const PAGE_SIZE = 5;

function dateKey(value) {
  return value ? String(value).slice(0, 10) : '';
}

function getDueCategory(item, today) {
  const due = dateKey(item.next_action_due_at);
  if (!due) return 'unscheduled';
  if (due < today) return 'overdue';
  return due === today ? 'today' : 'upcoming';
}

function dueLabel(item, category) {
  if (category === 'unscheduled') return 'Unscheduled';
  if (category === 'today') return 'Due today';
  const date = new Date(`${dateKey(item.next_action_due_at)}T00:00:00`)
    .toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
  return category === 'overdue' ? `Overdue · ${date}` : `Due ${date}`;
}

export default function FollowUpQueue({ queue, asOf, loading, open, onOpenChange, filter, onFilterChange, onEdit, onComplete, onSnooze }) {
  const [showAll, setShowAll] = useState(false);
  const now = new Date();
  const today = asOf || `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
  const items = Array.isArray(queue?.items) ? queue.items : [];
  const categories = { overdue: [], today: [], upcoming: [], unscheduled: [] };
  const taggedItems = items.map((item) => {
    const category = getDueCategory(item, today);
    const entry = { item, category };
    categories[category].push(entry);
    return entry;
  });
  const filters = [
    { key: 'all', label: 'All', count: items.length },
    { key: 'overdue', label: 'Overdue', count: categories.overdue.length },
    { key: 'today', label: 'Today', count: categories.today.length },
    { key: 'upcoming', label: 'Upcoming', count: categories.upcoming.length },
    { key: 'unscheduled', label: 'Unscheduled', count: categories.unscheduled.length },
  ];
  const filteredItems = filter === 'all' ? taggedItems : categories[filter];
  const visibleItems = showAll ? filteredItems : filteredItems.slice(0, PAGE_SIZE);

  return (
    <Accordion className="daily-agenda" variant="default" order={2} value={open ? 'follow-ups' : null} onChange={(value) => onOpenChange(value === 'follow-ups')}>
      <Accordion.Item value="follow-ups">
        <Accordion.Control icon={<ListTodo size={18} aria-hidden="true" />}>
          <span className="daily-agenda-title">Follow-ups</span>
          <span className="daily-section-count">{loading ? 'Loading' : `${items.length} open`}</span>
        </Accordion.Control>
        <Accordion.Panel>
          {loading ? (
            <p className="daily-empty daily-loading" role="status"><Loader size="xs" /> Loading follow-ups…</p>
          ) : items.length === 0 ? (
            <p className="daily-empty">No open follow-ups. Add a next action from a saved role.</p>
          ) : (
            <>
              <div className="daily-filters" role="group" aria-label="Filter follow-ups by due date">
                {filters.map(({ key, label, count }) => (
                  <button key={key} type="button" aria-pressed={filter === key} onClick={() => onFilterChange(key)}>
                    {label} <span>{count}</span>
                  </button>
                ))}
              </div>

              {filteredItems.length === 0 ? (
                <p className="daily-empty" role="status">No follow-ups match this filter.</p>
              ) : (
                <ul className="daily-follow-ups" aria-label="Open follow-ups">
                  {visibleItems.map(({ item, category }) => {
                    const action = String(item.next_action || '').trim();
                    const showAction = action && !DEFAULT_ACTIONS.has(action);
                    const roleTitle = item.title || item.job_id;
                    return (
                      <li className="daily-follow-up" key={item.job_id}>
                        <div className="daily-follow-up-heading">
                          <span className="daily-due" data-category={category}>{dueLabel(item, category)}</span>
                          {item.apply_url && (
                            <ActionIcon component="a" href={item.apply_url} target="_blank" rel="noreferrer" variant="subtle" aria-label={`Open job posting for ${roleTitle}`}>
                              <ArrowUpRight size={16} />
                            </ActionIcon>
                          )}
                        </div>
                        <h3>{roleTitle}</h3>
                        <p className="daily-follow-up-meta">{[item.company, item.country_code].filter(Boolean).join(' · ')}</p>
                        {showAction && <p className="daily-follow-up-action">{action}</p>}
                        <div className="daily-follow-up-buttons">
                          <Button size="xs" variant="default" onClick={(event) => onEdit(item, event.currentTarget)}>Edit</Button>
                          <Menu shadow="md" width={140}>
                            <Menu.Target>
                              <Button size="xs" variant="subtle" leftSection={<Clock size={13} />}>Snooze</Button>
                            </Menu.Target>
                            <Menu.Dropdown>
                              {[1, 3, 7, 14].map((days) => <Menu.Item key={days} onClick={() => onSnooze(item, days)}>+{days} {days === 1 ? 'day' : 'days'}</Menu.Item>)}
                            </Menu.Dropdown>
                          </Menu>
                          <Button size="xs" variant="light" leftSection={<Check size={15} />} onClick={() => onComplete(item)}>Done</Button>
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}

              {filteredItems.length > PAGE_SIZE && (
                <div className="daily-queue-footer">
                  <span>{showAll ? `Showing all ${filteredItems.length}` : `Showing ${PAGE_SIZE} of ${filteredItems.length}`}</span>
                  <Button size="xs" variant="subtle" onClick={() => setShowAll((value) => !value)}>
                    {showAll ? 'Show fewer' : `Show all ${filteredItems.length}`}
                  </Button>
                </div>
              )}
            </>
          )}
        </Accordion.Panel>
      </Accordion.Item>
    </Accordion>
  );
}
