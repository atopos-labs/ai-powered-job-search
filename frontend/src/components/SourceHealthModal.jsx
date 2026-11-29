import {
  Modal,
  Stack,
  Group,
  Text,
  Badge,
  Button,
  Card,
  Table,
  SimpleGrid,
  Loader,
  Tooltip,
} from '@mantine/core';
import {
  CheckCircle,
  AlertTriangle,
  XCircle,
  RefreshCw,
} from 'lucide-react';
import { useResourceQuery } from '../hooks/useRequests';
import { ModalError } from '../hooks/useModal';

export default function SourceHealthModal({ opened, onClose }) {
  const { data, loading, error, refresh: fetchHealth } = useResourceQuery(
    'Could not load source health.', '/api/sources/health', { enabled: opened },
  );

  const summary = data?.summary || {};
  const sources = data?.sources || [];

  return (
    <Modal
      opened={opened}
      onClose={onClose}
      title="Source health"
      classNames={{ content: 'workspace-report' }}
      size="xl"
      centered
    >
      <Stack gap="md">
        <Text size="sm" c="dimmed">
          Check which employers’ job sites responded and when they were last checked.
        </Text>

        <ModalError error={error} title="Error loading health report" />

        <SimpleGrid className="report-totals" cols={{ base: 2, sm: 4 }} spacing={0}>
          <Card withBorder radius="md" padding="xs">
            <Text size="xs" c="dimmed">Monitored Sources</Text>
            <Text fw={700} size="xl">{summary.total_sources ?? '—'}</Text>
          </Card>
          <Card withBorder radius="md" padding="xs">
            <Group justify="space-between" align="center">
              <Text size="xs" c="dimmed">Healthy</Text>
              <CheckCircle size={14} color="var(--mantine-color-indigo-6)" />
            </Group>
            <Text fw={700} size="xl" c="indigo">{summary.healthy_sources ?? '—'}</Text>
          </Card>
          <Card withBorder radius="md" padding="xs">
            <Group justify="space-between" align="center">
              <Text size="xs" c="dimmed">Degraded</Text>
              <AlertTriangle size={14} color="orange" />
            </Group>
            <Text fw={700} size="xl" c="orange">{summary.degraded_sources ?? '—'}</Text>
          </Card>
          <Card withBorder radius="md" padding="xs">
            <Group justify="space-between" align="center">
              <Text size="xs" c="dimmed">Unreachable</Text>
              <XCircle size={14} color="red" />
            </Group>
            <Text fw={700} size="xl" c={summary.unreachable_sources > 0 ? 'red' : 'dimmed'}>
              {summary.unreachable_sources ?? '—'}
            </Text>
          </Card>
        </SimpleGrid>

        <Group justify="space-between" align="center">
          <Text fw={650} size="sm">Sources</Text>
          <Button
            size="xs"
            variant="default"
            leftSection={<RefreshCw size={12} />}
            onClick={fetchHealth}
            loading={loading}
          >
            Refresh
          </Button>
        </Group>

        {loading && !data ? (
          <Group justify="center" py="xl">
            <Loader size="sm" />
          </Group>
        ) : (
          <Table.ScrollContainer minWidth={820}><Table highlightOnHover fz="sm">
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Source / Host</Table.Th>
                <Table.Th>Status</Table.Th>
                <Table.Th>Total Roles</Table.Th>
                <Table.Th>Unique Yield</Table.Th>
                <Table.Th>Open / Closed</Table.Th>
                <Table.Th>Unreachable</Table.Th>
                <Table.Th>Manual link previews</Table.Th>
                <Table.Th>Verified Yield</Table.Th>
                <Table.Th>Last Checked</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {sources.length === 0 ? (
                <Table.Tr>
                  <Table.Td colSpan={9} ta="center">
                    <Text size="sm" c="dimmed">No sources recorded yet.</Text>
                  </Table.Td>
                </Table.Tr>
              ) : (
                sources.map((src) => {
                  const statusColor =
                    src.health_status === 'HEALTHY'
                      ? 'indigo'
                      : src.health_status === 'DEGRADED'
                      ? 'orange'
                      : 'red';

                  return (
                    <Table.Tr key={src.source_host}>
                      <Table.Td>
                        <Stack gap={1}>
                          <Text fw={600} size="xs">{src.display_name}</Text>
                          <Text size="xs" c="dimmed">{src.source_host}</Text>
                        </Stack>
                      </Table.Td>
                      <Table.Td>
                        <Badge size="xs" color={statusColor} variant="light">
                          {src.health_status}
                        </Badge>
                      </Table.Td>
                      <Table.Td>{src.total_roles}</Table.Td>
                      <Table.Td>
                        <Tooltip label="Unique usable roles after deduplication">
                          <Text size="xs" fw={600}>{src.unique_yield}</Text>
                        </Tooltip>
                      </Table.Td>
                      <Table.Td>
                        <Text size="xs">
                          {src.open_roles} open / <Text component="span" c="dimmed">{src.closed_roles} closed</Text>
                        </Text>
                      </Table.Td>
                      <Table.Td>
                        <Tooltip label="Network timeouts or DNS failures, not 404s">
                          <Text size="xs" c={src.unreachable_count > 0 ? 'red' : 'dimmed'}>
                            {src.unreachable_count}
                          </Text>
                        </Tooltip>
                      </Table.Td>
                      <Table.Td>
                        <Text size="xs" c="dimmed">
                          {src.manual_link_previews
                            ? `${src.manual_link_previews.complete} complete · ${src.manual_link_previews.partial} partial · ${src.manual_link_previews.failed} manual`
                            : '0 previews'}
                        </Text>
                      </Table.Td>
                      <Table.Td>
                        <Text size="xs" fw={600}>
                          {src.verified_yield_pct}% ({src.verified_yield_count})
                        </Text>
                      </Table.Td>
                      <Table.Td>
                        <Text size="xs" c="dimmed">
                          {src.last_checked_at ? new Date(src.last_checked_at).toLocaleDateString() : '—'}
                        </Text>
                      </Table.Td>
                    </Table.Tr>
                  );
                })
              )}
            </Table.Tbody>
          </Table></Table.ScrollContainer>
        )}

        <details className="report-note">
          <summary>How source health is measured</summary>
          <p>Closed roles include inactive postings and 404 responses. Repeated connection failures, timeouts and server errors count as unreachable.</p>
        </details>
        <Group justify="flex-end">
          <Button variant="default" size="sm" onClick={onClose}>Close</Button>
        </Group>
      </Stack>
    </Modal>
  );
}
