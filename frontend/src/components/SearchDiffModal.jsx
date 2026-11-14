import { useState } from 'react';
import {
  Modal,
  Stack,
  Group,
  Text,
  Badge,
  Button,
  Card,
  Loader,
  Alert,
  Tabs,
  ScrollArea,
} from '@mantine/core';
import {
  Sparkles,
  RefreshCw,
  CheckCircle2,
  ArrowRight,
  Info,
} from 'lucide-react';
import { useResourceQuery, useRequestMutation } from '../hooks/useRequests';
import { ModalError } from '../hooks/useModal';

export default function SearchDiffModal({
  opened,
  onClose,
  searchKey = 'DEFAULT',
  presetLabel = 'Current search',
  country = 'ALL',
  onInspectRole,
  onMarkedReviewed,
}) {
  const [marking, setMarking] = useState(false);
  const [mutationError, setMutationError] = useState('');
  const { mutate } = useRequestMutation();
  const { data, loading, error: queryError, refresh: fetchDiff } = useResourceQuery('Could not load search diff.',
    `/api/search/diff?search_key=${encodeURIComponent(searchKey)}&country=${encodeURIComponent(country)}`,
    { enabled: opened, retainPrevious: false });
  const error = mutationError || queryError;
  const handleMarkReviewed = () => mutate((status) => `Failed to mark as reviewed. (${status})`, '/api/search/diff/mark-reviewed', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ search_key: searchKey, country }),
  }, { setBusy: setMarking, setError: setMutationError,
    onSuccess: () => { onMarkedReviewed?.(); return fetchDiff(); },
  });

  const newRoles = data?.new_roles || [];
  const updatedRoles = data?.updated_roles || [];
  const newCount = data?.new_count || 0;
  const updatedCount = data?.updated_count || 0;
  const unchangedCount = data?.unchanged_count || 0;
  const lastReviewedAt = data?.last_reviewed_at;

  return (
    <Modal
      opened={opened}
      onClose={onClose}
      title={
        <Group gap="xs">
          <Sparkles size={20} color="var(--mantine-color-blue-6)" />
          <Text fw={700} size="lg">New Since Your Last Search</Text>
        </Group>
      }
      size="lg"
      centered
    >
      <Stack gap="md">
        <Group justify="space-between" align="center" wrap="wrap">
          <div>
            <Text size="sm" fw={600}>{presetLabel}</Text>
            <Text size="xs" c="dimmed">
              {lastReviewedAt
                ? `Last reviewed: ${new Date(lastReviewedAt).toLocaleString()}`
                : 'Initial baseline: stored roles in the selected market are shown'}
            </Text>
          </div>
          <Group gap="xs">
            <Button
              size="xs"
              variant="default"
              leftSection={<RefreshCw size={13} />}
              onClick={fetchDiff}
              loading={loading}
            >
              Refresh
            </Button>
            <Button
              size="xs"
              color="blue"
              leftSection={<CheckCircle2 size={13} />}
              onClick={handleMarkReviewed}
              loading={marking}
              disabled={loading || Boolean(error) || (newCount === 0 && updatedCount === 0)}
            >
              Mark all reviewed
            </Button>
          </Group>
        </Group>

        <Alert color="blue" icon={<Info size={16} />} p="xs">
          <Text size="xs">
            Review cursors are per saved search preset. Re-auditing an unchanged role never increments the "New" count. Only novel role identities appear under New, while changes to location, sponsorship, or title are isolated under Updated.
          </Text>
        </Alert>

        <ModalError error={error} title="Search diff unavailable" />

        {loading && !data && (
          <Group justify="center" py="xl">
            <Loader size="md" />
          </Group>
        )}

        {data && (
          <>
            <Group gap="sm">
              <Badge color={newCount > 0 ? 'blue' : 'gray'} variant="light" size="lg">
                {newCount} New
              </Badge>
              <Badge color={updatedCount > 0 ? 'blue' : 'gray'} variant="light" size="lg">
                {updatedCount} Updated
              </Badge>
              <Badge color="gray" variant="subtle" size="lg">
                {unchangedCount} Unchanged
              </Badge>
            </Group>

            <Tabs defaultValue={newCount > 0 ? 'new' : updatedCount > 0 ? 'updated' : 'new'}>
              <Tabs.List>
                <Tabs.Tab value="new">
                  New Roles ({newCount})
                </Tabs.Tab>
                <Tabs.Tab value="updated">
                  Material Updates ({updatedCount})
                </Tabs.Tab>
              </Tabs.List>

              <Tabs.Panel value="new" pt="sm">
                {newRoles.length === 0 ? (
                  <Text size="sm" c="dimmed" py="md" ta="center">
                    No new roles discovered since your last search review cursor.
                  </Text>
                ) : (
                  <ScrollArea h={320}>
                    <Stack gap="xs">
                      {newRoles.map((role, idx) => (
                        <Card key={role.job_id || idx} withBorder p="xs" radius="sm">
                          <Group justify="space-between" align="flex-start" wrap="nowrap">
                            <Stack gap={2}>
                              <Text size="sm" fw={600}>{role.title}</Text>
                              <Text size="xs" c="dimmed">
                                {role.company} • {role.location || role.country_code || 'Location unstated'}
                              </Text>
                              <Group gap={4} mt={4}>
                                <Badge size="xs" color="blue" variant="outline">
                                  {role.sponsorship_status || (role.sponsorship && role.sponsorship.status) || 'UNKNOWN'}
                                </Badge>
                                {role.posting_status && (
                                  <Badge size="xs" color="blue" variant="light">
                                    {role.posting_status}
                                  </Badge>
                                )}
                              </Group>
                            </Stack>
                            {onInspectRole && (
                              <Button
                                size="compact-xs"
                                variant="light"
                                onClick={() => {
                                  onInspectRole(role);
                                  onClose();
                                }}
                              >
                                View
                              </Button>
                            )}
                          </Group>
                        </Card>
                      ))}
                    </Stack>
                  </ScrollArea>
                )}
              </Tabs.Panel>

              <Tabs.Panel value="updated" pt="sm">
                {updatedRoles.length === 0 ? (
                  <Text size="sm" c="dimmed" py="md" ta="center">
                    No roles with material updates (location, sponsorship, status) since last review.
                  </Text>
                ) : (
                  <ScrollArea h={320}>
                    <Stack gap="xs">
                      {updatedRoles.map((role, idx) => (
                        <Card key={role.job_id || idx} withBorder p="xs" radius="sm">
                          <Group justify="space-between" align="flex-start" wrap="nowrap">
                            <Stack gap={2}>
                              <Text size="sm" fw={600}>{role.title}</Text>
                              <Text size="xs" c="dimmed">{role.company}</Text>
                              <Stack gap={2} mt={4}>
                                {(role.changed_fields || []).map((cf, cIdx) => (
                                  <Group key={cIdx} gap={4} wrap="nowrap">
                                    <Badge size="xs" color="yellow" variant="light">
                                      {cf.field}
                                    </Badge>
                                    <Text size="xs" c="dimmed">{cf.old || 'none'}</Text>
                                    <ArrowRight size={10} />
                                    <Text size="xs" fw={600}>{cf.new || 'none'}</Text>
                                  </Group>
                                ))}
                              </Stack>
                            </Stack>
                            {onInspectRole && (
                              <Button
                                size="compact-xs"
                                variant="light"
                                onClick={() => {
                                  onInspectRole(role);
                                  onClose();
                                }}
                              >
                                View
                              </Button>
                            )}
                          </Group>
                        </Card>
                      ))}
                    </Stack>
                  </ScrollArea>
                )}
              </Tabs.Panel>
            </Tabs>
          </>
        )}
      </Stack>
    </Modal>
  );
}
