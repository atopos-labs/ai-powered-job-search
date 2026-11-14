import {
  Accordion,
  Alert,
  Badge,
  Code,
  Button,
  Card,
  Group,
  Menu,
  Progress,
  ScrollArea,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Text,
  Textarea,
  Title,
} from '@mantine/core';
import {
  Activity,
  ArrowRight,
  Check,
  CircleDashed,
  Database,
  Eye,
  FileSearch,
  LoaderCircle,
  Play,
  ShieldCheck,
  Terminal,
  X,
} from 'lucide-react';

const SENIORITY_GUIDE = [
  {
    title: 'SDE 1 · under 2 YOE',
    description: 'Roles requiring less than 2 years. Junior, graduate, and Engineer I titles are fallback signals when the posting does not state a years requirement.',
  },
  {
    title: 'SDE 2 · 2 to under 5 YOE',
    description: 'Roles requiring at least 2 but less than 5 years. Engineer II and mid-level titles are fallback signals.',
  },
  {
    title: 'Senior Engineer · 5 to under 8 YOE',
    description: 'Roles requiring at least 5 but less than 8 years. Senior/Sr. Engineer titles are fallback signals.',
  },
  {
    title: 'Lead / Staff · 8 to under 12 YOE',
    description: 'Roles requiring at least 8 but less than 12 years. Lead and Staff titles are fallback signals.',
  },
  {
    title: 'Principal · 12+ YOE',
    description: 'Roles requiring at least 12 years. Principal and Distinguished Engineer titles are fallback signals.',
  },
  {
    title: 'All levels',
    description: 'Applies no seniority filter.',
  },
];

const GUIDANCE_PRESETS = [
  { label: 'Senior backend', text: 'Prioritize senior backend/platform roles using distributed systems, Go or Java, Kafka, or AWS.' },
  { label: 'Explicit sponsorship', text: 'Only include roles whose posting explicitly confirms visa sponsorship.' },
  { label: 'Location clarity', text: 'Prefer London or remote-friendly roles; call out office and relocation requirements.' },
];

const MARKET_GUIDANCE_PRESETS = [
  {
    country: 'UK',
    label: 'United Kingdom',
    text: 'For United Kingdom roles, state the exact work location, office attendance, relocation requirements, and whether sponsorship is confirmed for the specific role or only the employer.',
  },
  {
    country: 'CA',
    label: 'Canada',
    text: 'For Canada roles, state the exact work location, onsite or hybrid requirements, relocation expectations, and any role-specific work-authorization support in the posting.',
  },
  {
    country: 'DE',
    label: 'Germany',
    text: 'For Germany roles, state the city, work arrangement, language requirements, relocation expectations, and any role-specific work-authorization support in the posting.',
  },
  {
    country: 'NL',
    label: 'Netherlands',
    text: 'For Netherlands roles, state the city, work arrangement, language requirements, relocation expectations, and any role-specific work-authorization support in the posting.',
  },
  {
    country: 'IE',
    label: 'Ireland',
    text: 'For Ireland roles, state the exact work location, office attendance, relocation requirements, and any role-specific work-authorization support in the posting.',
  },
  {
    country: 'AU',
    label: 'Australia',
    text: 'For Australia roles, state the city, onsite or hybrid requirements, relocation expectations, and any role-specific work-authorization support in the posting.',
  },
  {
    country: 'REMOTE',
    label: 'Global Remote',
    text: 'For global remote roles, verify that hiring from the configured residence is allowed. State eligible countries, employment or contract type, compensation currency and period, and time-zone overlap.',
  },
];

const STAGE_ICONS = {
  collect: Database,
  gate: ShieldCheck,
  audit: FileSearch,
  agent: Activity,
  finalize: Check,
};

const STAGE_COLORS = {
  collect: 'blue',
  gate: 'indigo',
  audit: 'yellow',
  agent: 'blue',
  finalize: 'orange',
};

function appendGuidance(current, text) {
  const existing = current.trim();
  if (existing.includes(text)) return current;
  return existing ? `${existing}\n${text}` : text;
}

export default function ScoutView({
  countries,
  options,
  onOptionsChange,
  isRunning,
  runStatus,
  onLaunch,
  onStop,
  logs,
  progress,
  completedBatch,
  onReview,
  traceEvents,
  traceAgent,
}) {
  const { country, engine, guidance, level, dryRun, auditDrops, useJevBrowser } = options;
  const countryOptions = countries.map((item) => ({ value: item.code, label: `${item.name} · ${item.code}` }));

  return (
    <Stack gap="md">
      <Card withBorder padding="sm">
        <Stack gap="sm">
          <Group justify="flex-end" align="center">
            <Badge color={isRunning ? 'yellow' : 'gray'} variant="light" leftSection={isRunning ? <LoaderCircle size={12} /> : <CircleDashed size={12} />}>
              {isRunning ? 'Search running' : 'Ready to search'}
            </Badge>
            {isRunning && <Button size="xs" color="orange" variant="light" leftSection={<X size={14} />} onClick={onStop}>Stop search</Button>}
          </Group>

          <SimpleGrid cols={{ base: 1, sm: 2 }}>
            <Select label="Market" data={countryOptions} value={country} onChange={(value) => value && onOptionsChange({ country: value })} searchable />
            <Select
              label="Seniority"
              value={level}
              onChange={(value) => value && onOptionsChange({ level: value })}
              data={[
                { value: 'SDE_I', label: 'SDE 1 · <2 YOE' },
                { value: 'SDE_II', label: 'SDE 2 · 2–<5 YOE' },
                { value: 'SENIOR', label: 'Senior Engineer · 5–<8 YOE' },
                { value: 'STAFF', label: 'Lead / Staff · 8–<12 YOE' },
                { value: 'PRINCIPAL', label: 'Principal · 12+ YOE' },
                { value: 'ALL', label: 'All levels' },
              ]}
            />
          </SimpleGrid>

          <Accordion variant="separated">
              <Accordion.Item value="seniority-guide">
                <Accordion.Control>What do these seniority levels mean?</Accordion.Control>
                <Accordion.Panel>
                  <Stack gap="xs">
                    {SENIORITY_GUIDE.map(({ title, description }) => (
                      <Text key={title} size="sm">
                        <Text component="span" fw={700}>{title}: </Text>
                        {description}
                      </Text>
                    ))}
                    <Text size="xs" c="dimmed">A posting’s explicit required years take precedence over its title. For a range, the minimum required years determine the band; if years are absent, the title is used as a fallback.</Text>
                  </Stack>
                </Accordion.Panel>
              </Accordion.Item>
              <Accordion.Item value="advanced-options">
                <Accordion.Control>Advanced options</Accordion.Control>
                <Accordion.Panel>
                  <Stack gap="md">
                    <Stack gap={6}>
                      <Text size="xs" fw={700} tt="uppercase">Discovery engine</Text>
                      <SegmentedControl
                        fullWidth
                        value={engine}
                        onChange={(engine) => onOptionsChange({ engine })}
                        data={[
                          { label: 'Gemini CLI', value: 'gemini' },
                          { label: 'Codex CLI', value: 'codex' },
                          { label: 'ATS only', value: 'direct' },
                        ]}
                      />
                    </Stack>
                    <SimpleGrid cols={{ base: 1, sm: 2 }}>
                      <Switch
                        label="Role-by-role audit"
                        description="Save inclusion and drop decisions for debugging."
                        checked={auditDrops}
                        onChange={(event) => onOptionsChange({ auditDrops: event.currentTarget.checked })}
                      />
                      <Switch
                        label="Dry run"
                        description="Do not save scout results."
                        checked={dryRun}
                        onChange={(event) => onOptionsChange({ dryRun: event.currentTarget.checked })}
                      />
                      <Switch
                        label="AI browser discovery"
                        description="Run the slower browser stage after collection."
                        checked={useJevBrowser}
                        onChange={(event) => onOptionsChange({ useJevBrowser: event.currentTarget.checked })}
                      />
                    </SimpleGrid>
                    <Text size="xs" c="dimmed">The model can assist discovery; only evidence checks mark a posting verified. A sponsor register alone does not confirm sponsorship for a specific role.</Text>
                  </Stack>
                </Accordion.Panel>
              </Accordion.Item>
          </Accordion>

          <Stack gap="xs">
            <Textarea
              label="Additional guidance"
              description="Optional. Add a constraint or preference; leave blank to use your saved search policy."
              placeholder="For example: London or remote-first; no employer-capable-only sponsorship claims."
              minRows={2}
              maxRows={4}
              autosize
              value={guidance}
              onChange={(event) => onOptionsChange({ guidance: event.currentTarget.value })}
            />
            <Menu position="bottom-start" withinPortal>
              <Menu.Target><Button type="button" size="xs" variant="default">Add a guidance preset</Button></Menu.Target>
              <Menu.Dropdown>
                <Menu.Label>Search guidance</Menu.Label>
                {GUIDANCE_PRESETS.map(({ label, text }) => <Menu.Item key={label} onClick={() => onOptionsChange((current) => ({ guidance: appendGuidance(current.guidance, text) }))}>{label}</Menu.Item>)}
                <Menu.Divider />
                <Menu.Label>Market guidance</Menu.Label>
                {MARKET_GUIDANCE_PRESETS.map(({ country: marketCode, label, text }) => <Menu.Item key={marketCode} onClick={() => onOptionsChange((current) => ({ country: marketCode, guidance: appendGuidance(current.guidance, text) }))}>{label}</Menu.Item>)}
              </Menu.Dropdown>
            </Menu>
          </Stack>

          <Group justify="space-between" align="center" wrap="wrap">
            <Text size="xs" c="dimmed">No result is marked verified just because a model says so.</Text>
            {isRunning ? (
              <Text size="sm" c="dimmed">Search is running.</Text>
            ) : (
              <Button size="md" leftSection={<Play size={16} />} onClick={onLaunch}>Search jobs</Button>
            )}
          </Group>
        </Stack>
      </Card>

      {(isRunning || logs.length > 0 || completedBatch) && (
        <RunPanel
          progress={progress}
          isRunning={isRunning}
          runStatus={runStatus}
          completedBatch={completedBatch}
          onReview={onReview}
        />
      )}
      {(traceEvents.length > 0 || logs.length > 0) && (
        <Accordion variant="default">
          <Accordion.Item value="diagnostics">
            <Accordion.Control>Diagnostics · technical trace and run logs</Accordion.Control>
            <Accordion.Panel>
              <Stack gap="sm">
                {traceEvents.length > 0 && <TracePanel events={traceEvents} agent={traceAgent} isRunning={isRunning} />}
                {logs.length > 0 && <ScrollArea h={280} type="auto"><Code block>{logs.slice(-250).join('\n')}</Code></ScrollArea>}
              </Stack>
            </Accordion.Panel>
          </Accordion.Item>
        </Accordion>
      )}
    </Stack>
  );
}

function TracePanel({ events, agent, isRunning }) {
  const trace = [...events].reverse().slice(0, 60);
  return (
    <Card withBorder radius="lg" padding="md">
      <Group justify="space-between" align="flex-start">
        <div>
          <Group gap="xs"><Badge color={isRunning ? 'gray' : 'gray'} variant="light">{isRunning ? 'LIVE' : 'TRACE'}</Badge><Title order={3} size="h4">Call trace</Title></Group>
          <Text size="sm" c="dimmed" mt={5}>A compact timeline of actual runtime handoffs.</Text>
        </div>
        <Badge variant="outline" color="gray">{events.length} events</Badge>
      </Group>
      <Group gap="xs" mt="md" mb="md" wrap="wrap">
        {["Browser", "Backend API", `${agent.cli} · ${agent.model}`, "Jev Browser MCP"].map((label) => <Badge key={label} variant="light" color="gray">{label}</Badge>)}
      </Group>
      {trace.length === 0 ? (
        <Alert color="gray" variant="light" icon={<Eye size={16} />}>Start a search to see service and tool events here.</Alert>
      ) : (
        <ScrollArea h={280} type="auto">
          <Stack gap="xs">
            {trace.map((event) => (
              <Card key={event.id} withBorder radius="md" padding="sm">
                <Group justify="space-between" align="flex-start" wrap="nowrap">
                  <Stack gap={3}>
                    <Group gap="xs" wrap="wrap">
                      <Badge size="xs" color={traceTone(event.source)} variant="light">{event.source}</Badge>
                      <Text size="sm" fw={600}>{event.title}</Text>
                    </Group>
                    {event.detail && <Text size="xs" c="dimmed">{event.detail}</Text>}
                  </Stack>
                  <Stack gap={3} align="flex-end">
                    <Badge size="xs" color={traceStateTone(event.state)} variant="outline">{event.state || 'INFO'}</Badge>
                    <Text size="xs" c="dimmed" ff="monospace">{event.time}</Text>
                  </Stack>
                </Group>
              </Card>
            ))}
          </Stack>
        </ScrollArea>
      )}
    </Card>
  );
}

function RunPanel({ progress, isRunning, runStatus, completedBatch, onReview }) {
  const stages = progress?.stages || [];
  const overall = progress?.overall;
  const pct = Number(overall?.pct || 0);
  const statusLabel = isRunning ? 'Running' : runStatus === 'INTERRUPTED' ? 'Interrupted' : runStatus === 'STOPPED' ? 'Stopped' : runStatus === 'PARTIAL' ? 'Partially complete' : runStatus?.startsWith('FAILED') || runStatus?.startsWith('ERROR') ? 'Failed' : completedBatch ? 'Complete' : 'Output';
  const statusColor = isRunning ? 'yellow' : runStatus === 'INTERRUPTED' || statusLabel === 'Failed' ? 'red' : runStatus === 'PARTIAL' ? 'orange' : completedBatch ? 'gray' : 'gray';

  return (
    <Card withBorder radius="lg" padding="md">
      <Stack gap="md">
        <Group justify="space-between" align="center" wrap="wrap">
          <Group gap="sm">
            <Terminal size={17} />
            <Text fw={700}>Run console</Text>
            <Badge color={statusColor} variant="light">{statusLabel}</Badge>
          </Group>
          {completedBatch && (
            <Group gap="xs">
              <Text size="sm" fw={600}>{completedBatch.count} {completedBatch.status === 'PARTIAL' ? 'eligible roles retained' : 'eligible roles saved'}</Text>
              <Button size="xs" variant="light" rightSection={<ArrowRight size={14} />} onClick={onReview}>Review saved roles</Button>
            </Group>
          )}
        </Group>

        {runStatus === 'INTERRUPTED' && (
          <Text size="sm" c="orange" role="status" aria-live="polite">
            This discovery stopped when the backend restarted. Any roles already saved remain in Pipeline and Search history.
          </Text>
        )}

        {completedBatch?.sourceCoverage && (
          <Text size="sm" c={completedBatch.status === 'PARTIAL' ? 'orange' : 'dimmed'} role="status" aria-live="polite">
            Coverage: {completedBatch.sourceCoverage}
          </Text>
        )}
        {completedBatch?.failedStages?.length > 0 && (
          <Text size="sm" c="orange" role="status" aria-live="polite">
            Failed stages: {completedBatch.failedStages.join(', ')}. Results from successful stages are retained.
          </Text>
        )}

        {completedBatch?.metrics && (
          <SimpleGrid cols={{ base: 2, sm: 3, lg: 6 }} spacing="xs" aria-label="Discovery run totals">
            <RunMetric label="Total target" value={completedBatch.metrics.requested_total ?? 'No total target'} detail={`Collection cap: ${completedBatch.metrics.request_limit_per_source ?? '—'} per source`} />
            <RunMetric label="Inspected" value={completedBatch.metrics.inspected_count ?? '—'} detail="Records in run batch" />
            <RunMetric label="Unique" value={completedBatch.metrics.unique_count ?? '—'} detail="After identity dedupe" />
            <RunMetric label="Verified" value={completedBatch.metrics.verified_count ?? '—'} detail="Exact-link check returned a known status" />
            <RunMetric label="Saved eligible" value={completedBatch.metrics.saved_count ?? completedBatch.count} detail="Passed eligibility gates" />
            <RunMetric label="Duration" value={formatDuration(completedBatch.metrics.duration_seconds)} detail={formatUsage(completedBatch.metrics.usage_metadata)} />
          </SimpleGrid>
        )}

        {overall && (
          <Stack gap="xs">
            <Group justify="space-between" align="center">
              <Text size="sm" c="dimmed">{stages.find((stage) => stage.status === 'running')?.label || 'Run progress'}</Text>
              <Text size="sm" fw={700}>{pct}% · {overall.eta_seconds == null ? 'ETA varies' : formatEta(overall.eta_seconds)}</Text>
            </Group>
            <Progress value={pct} color="blue" size="md" animated={isRunning} />
            <SimpleGrid cols={{ base: 1, sm: 2, lg: 5 }}>
              {stages.map((stage) => {
                const Icon = STAGE_ICONS[stage.key] || CircleDashed;
                const accent = STAGE_COLORS[stage.key] || 'blue';
                const value = stage.status === 'complete' ? 100 : stage.total ? Math.min(100, Math.round(stage.done / stage.total * 100)) : 0;
                return (
                  <Card key={stage.key} withBorder radius="md" padding="sm">
                    <Group justify="space-between" align="center" mb={6}>
                      <Group gap={6}><Icon size={14} /><Text size="xs" fw={700}>{stage.label}</Text></Group>
                      <Text size="xs" c="dimmed">{stage.status === 'complete' ? 'Done' : stage.status || 'Queued'}</Text>
                    </Group>
                    <Progress value={value} color={accent} size="xs" animated={stage.status === 'running' && !stage.total} />
                    <Group justify="space-between" mt={6}>
                      <Text size="xs" c="dimmed">{stage.total == null ? `${stage.done || 0} events` : `${stage.done || 0}/${stage.total}`}</Text>
                      <Text size="xs" c="dimmed">{stage.status === 'complete' ? 'Complete' : stage.key === 'agent' && stage.status === 'running' ? `${formatElapsed(stage.elapsed_seconds)} elapsed` : stage.eta_seconds == null ? '—' : formatEta(stage.eta_seconds)}</Text>
                    </Group>
                  </Card>
                );
              })}
            </SimpleGrid>
          </Stack>
        )}

        {completedBatch && !overall && <Progress value={100} color="blue" size="sm" />}

      </Stack>
    </Card>
  );
}

function RunMetric({ label, value, detail }) {
  return (
    <Card withBorder radius="md" padding="xs">
      <Text size="xs" c="dimmed">{label}</Text>
      <Text size="sm" fw={700}>{value}</Text>
      <Text size="xs" c="dimmed" lineClamp={2}>{detail}</Text>
    </Card>
  );
}

function formatDuration(seconds) {
  if (seconds == null || !Number.isFinite(Number(seconds))) return '—';
  const total = Math.max(0, Math.round(Number(seconds)));
  return total < 60 ? `${total}s` : `${Math.floor(total / 60)}m ${total % 60}s`;
}

function formatUsage(usage) {
  if (!usage) return 'Usage metadata not reported';
  if (usage.source?.includes('no LLM')) return '0 LLM tokens · ATS only';
  if (usage.total_tokens == null) return 'Token usage not available';
  return `${Number(usage.total_tokens).toLocaleString()} tokens · ${usage.source || 'engine metadata'}`;
}

function formatEta(seconds) {
  const value = Math.max(0, Math.round(Number(seconds) || 0));
  return value < 60 ? `~${value}s` : `~${Math.floor(value / 60)}m ${value % 60}s`;
}

function formatElapsed(seconds) {
  const value = Math.max(0, Math.round(Number(seconds) || 0));
  return value < 60 ? `${value}s` : `${Math.floor(value / 60)}m ${value % 60}s`;
}

function traceTone(source = '') {
  const value = source.toLowerCase();
  return value.includes('jev') ? 'yellow' : value.includes('backend') ? 'blue' : value.includes('gemini') || value.includes('codex') ? 'cyan' : 'gray';
}

function traceStateTone(state = '') {
  return ({ ACTIVE: 'blue', DONE: 'gray', ERROR: 'red', QUEUED: 'yellow' })[String(state).toUpperCase()] || 'gray';
}
