import { Anchor, Badge, Button, Card, CopyButton, Group, Select, Stack, Text, Title } from '@mantine/core';
import { Download } from 'lucide-react';

const storeId = import.meta.env.VITE_MISSION_CONTROL_CHROME_STORE_ID ?? '';
const storeUrl = /^[a-p]{32}$/.test(storeId) ? `https://chromewebstore.google.com/detail/${storeId}` : '';

const providers = {
  gemini: { label: 'Google Antigravity (AGY)', docs: 'https://antigravity.google/docs/cli-install',
    command: 'agy', signIn: 'Open Windows Terminal, run agy, and follow the Google sign-in prompts.' },
  codex: { label: 'OpenAI Codex', docs: 'https://learn.chatgpt.com/docs/codex/cli',
    command: 'codex login', signIn: 'Open Windows Terminal, run codex login, and sign in with ChatGPT in the browser.' },
  opencode: { label: 'OpenCode', docs: 'https://opencode.ai/docs/',
    command: 'opencode auth login', signIn: 'Open Windows Terminal, run opencode auth login, and follow the prompts for your provider.' },
};

function CopyValue({ value, label }) {
  return <CopyButton value={value}>{({ copied, copy }) =>
    <Button size="compact-sm" variant="default" onClick={copy}>{copied ? 'Copied' : label}</Button>
  }</CopyButton>;
}

export default function AutofillSetup({ engine, onEngineChange, pairingCount, pairingError, onRefreshPairings,
  onOpenProfile, onOpenProviders }) {
  const provider = providers[engine] ?? providers.gemini;
  return <Stack gap="md">
    <Card withBorder>
      <Stack gap="sm">
        <Group justify="space-between" align="center">
          <Title order={2} size="h4">1. Connect Chrome Companion</Title>
          {pairingCount > 0 && <Badge variant="light" color="green">{pairingCount} paired {pairingCount === 1 ? 'browser' : 'browsers'}</Badge>}
        </Group>
        {storeUrl ? (
          <Button component="a" href={storeUrl} target="_blank" rel="noreferrer" size="xs" w="fit-content" variant="light">
            Open Chrome Web Store
          </Button>
        ) : <>
          <Text size="sm">Download and extract the ZIP to a folder you can keep. In Chrome, paste the extension settings address into the address bar.</Text>
          <Group gap="xs">
            <Button component="a" href="/api/extension/download" download size="xs" variant="light"
              leftSection={<Download size={14} />}>Download Companion</Button>
            <CopyValue value="chrome://extensions" label="Copy Chrome settings address" />
          </Group>
          <Text size="sm">Turn on Developer mode. Click <strong>Load unpacked</strong> and select the extracted folder.</Text>
        </>}
        <Text size="sm">Open <strong>Job Search Companion</strong> from Chrome’s Extensions menu. Review the data-use notice and click <strong>Connect</strong>, then <strong>Allow</strong> in the Job Search tab.</Text>
        <Button size="compact-sm" variant="default" w="fit-content" onClick={onRefreshPairings}>Refresh pairings</Button>
        {pairingError && <Text size="sm" c="red" role="alert">{pairingError}</Text>}
      </Stack>
    </Card>
    <Card withBorder>
      <Stack gap="sm">
        <Title order={2} size="h4">2. Sign in to an AI provider</Title>
        <Select label="Provider for autofill" value={engine} allowDeselect={false} onChange={onEngineChange}
          data={Object.entries(providers).map(([value, entry]) => ({ value, label: entry.label }))} />
        <Text size="sm">Follow the provider’s Windows installation guide first.</Text>
        <Anchor href={provider.docs} target="_blank" rel="noreferrer" size="sm">
          {provider.label} installation guide
        </Anchor>
        <Text size="sm">{provider.signIn}</Text>
        <Group gap="xs">
          <CopyValue value={provider.command} label="Copy sign-in command" />
          <Button variant="subtle" size="compact-sm" onClick={onOpenProviders}>Model and provider settings</Button>
        </Group>
        <Text size="sm">After signing in, return here and click <strong>Save changes</strong> if you changed the provider.</Text>
      </Stack>
    </Card>
    <Card withBorder>
      <Stack gap="sm">
        <Title order={2} size="h4">3. Add your profile and review each application</Title>
        <Text size="sm">Add your experience, work authorization, and other details you want autofill to use. Open a job posting in Chrome and start Companion there.</Text>
        <Text size="sm">Check the filled answers and complete any questions that need your input. Submit the application yourself on the employer’s site.</Text>
        <Button variant="light" size="xs" w="fit-content" onClick={onOpenProfile}>Open profile</Button>
      </Stack>
    </Card>
  </Stack>;
}
