import { useEffect, useState } from 'react';
import {
  Alert,
  Loader,
  Modal,
  Select,
  SimpleGrid,
  Stack,
  Table,
  Tabs,
  Text,
  Card,
  Group,
} from '@mantine/core';
import { TrendingUp } from 'lucide-react';
import { useQueryRequest } from '../hooks/useRequests';
import { ModalError } from '../hooks/useModal';

const WINDOW_OPTIONS = [
  { value: '30', label: 'Last 30 days' },
  { value: '90', label: 'Last 90 days' },
  { value: '180', label: 'Last 180 days' },
  { value: '365', label: 'Last 12 months' },
];
const MARKET_OPTIONS = ['ALL', 'UK', 'CA', 'DE', 'NL', 'IE', 'AU', 'REMOTE'].map((value) => ({
  value,
  label: value === 'ALL' ? 'All markets' : value,
}));

export default function OutcomeFunnelModal({ opened, onClose }) {
  const [days, setDays] = useState('90');
  const [country, setCountry] = useState('ALL');
  const [activeTab, setActiveTab] = useState('market');
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const { run, cancel } = useQueryRequest();

  useEffect(() => {
    if (!opened) return undefined;
    setResult(null);
    const query = new URLSearchParams({ days, country });
    void run('Could not load outcomes.', { url: `/api/application-outcomes?${query}` }, {
      setLoading, setError, onSuccess: setResult,
    });
    return cancel;
  }, [opened, days, country, run, cancel]);

  const summary = result?.summary;
  const segmentMap = {
    market: result?.by_market || [],
    source: result?.by_source || [],
    resume: result?.by_resume || [],
  };
  const segmentLabel = { market: 'Market', source: 'Job source', resume: 'Resume variant' }[activeTab];

  return (
    <Modal opened={opened} onClose={onClose} centered size="xl" title={<Group gap="xs"><TrendingUp size={18} /><Text fw={700}>Application outcomes</Text></Group>}>
      <Stack gap="md">
        <Text size="sm" c="dimmed">
          Distinct roles submitted in the selected period. Later status events are counted only when they remain valid after corrections.
        </Text>
        <Group grow align="end">
          <Select label="Submission window" data={WINDOW_OPTIONS} value={days} onChange={(value) => value && setDays(value)} />
          <Select label="Market" data={MARKET_OPTIONS} value={country} onChange={(value) => value && setCountry(value)} />
        </Group>
        <ModalError error={error} title="Outcome data unavailable" />
        {loading && !result ? <Group justify="center" py="xl"><Loader /></Group> : summary && (
          <>
            <SimpleGrid cols={{ base: 2, sm: 4 }}>
              <SummaryCard label="Submitted" value={summary.submitted} />
              <SummaryCard label="Responses logged" value={summary.response_count} />
              <SummaryCard label="Interviews logged" value={summary.interview_count} />
              <SummaryCard label="Offers logged" value={summary.offer_count} />
            </SimpleGrid>
            {summary.counts_only && summary.sample_size > 0 && (
              <Alert color="blue" title="Small sample">
                Only {summary.sample_size} confirmed submission(s) are in this window. Counts are shown; conversion rates are hidden until the sample reaches {result.rate_minimum_sample_size}.
              </Alert>
            )}
            {summary.sample_size === 0 && (
              <Alert color="gray">No explicitly confirmed submissions were recorded in this window. Unconfirmed or corrected submissions are excluded.</Alert>
            )}
            <Tabs value={activeTab} onChange={(value) => value && setActiveTab(value)}>
              <Tabs.List>
                <Tabs.Tab value="market">By market</Tabs.Tab>
                <Tabs.Tab value="source">By job source</Tabs.Tab>
                <Tabs.Tab value="resume">By resume</Tabs.Tab>
              </Tabs.List>
            </Tabs>
            <SegmentTable rows={segmentMap[activeTab]} dimension={segmentLabel} minimum={result.rate_minimum_sample_size} />
            <Text size="xs" c="dimmed">
              Sample size is the number of distinct confirmed submissions. Rates show the share with a milestone logged in this app. A missing event does not prove there was no response, interview, or offer. “Unknown” groups lack recorded attribution. This is descriptive tracking, not a forecast.
            </Text>
          </>
        )}
      </Stack>
    </Modal>
  );
}

function SummaryCard({ label, value }) {
  return <Card withBorder padding="sm" radius="md"><Text size="xs" c="dimmed">{label}</Text><Text fw={700} size="lg">{Number(value || 0).toLocaleString()}</Text></Card>;
}

function SegmentTable({ rows, dimension, minimum }) {
  if (!rows?.length) return <Text size="sm" c="dimmed">No submitted applications in this segment yet.</Text>;
  return (
    <Table.ScrollContainer minWidth={650}>
      <Table striped highlightOnHover withTableBorder>
        <Table.Thead><Table.Tr>
      <Table.Th>{dimension}</Table.Th><Table.Th>n</Table.Th><Table.Th>Responses logged</Table.Th><Table.Th>Interviews logged</Table.Th><Table.Th>Offers logged</Table.Th><Table.Th>Recorded response</Table.Th><Table.Th>Recorded interview</Table.Th><Table.Th>Recorded offer</Table.Th>
        </Table.Tr></Table.Thead>
        <Table.Tbody>{rows.map((row) => (
          <Table.Tr key={row[dimension === 'Market' ? 'market' : dimension === 'Job source' ? 'source' : 'resume']}>
            <Table.Td>{row[dimension === 'Market' ? 'market' : dimension === 'Job source' ? 'source' : 'resume']}</Table.Td>
            <Table.Td>{row.sample_size}</Table.Td><Table.Td>{row.response_count}</Table.Td><Table.Td>{row.interview_count}</Table.Td><Table.Td>{row.offer_count}</Table.Td>
            {['response', 'interview', 'offer'].map((stage) => (
              <Table.Td key={stage}>{row.sample_size < minimum || row.rates[stage] == null ? 'Counts only' : `${(row.rates[stage] * 100).toFixed(1)}%`}</Table.Td>
            ))}
          </Table.Tr>
        ))}</Table.Tbody>
      </Table>
    </Table.ScrollContainer>
  );
}
