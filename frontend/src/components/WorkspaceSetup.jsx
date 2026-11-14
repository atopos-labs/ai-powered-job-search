import { useEffect, useState } from 'react';
import { Alert, Button, Group, Modal, MultiSelect, Select, Stack, Text, TextInput } from '@mantine/core';

const markets = ['UK', 'CA', 'DE', 'NL', 'IE', 'AU', 'REMOTE'];
const yesNo = [{ value: 'unknown', label: 'Unknown / not provided' }, { value: 'yes', label: 'Yes' }, { value: 'no', label: 'No' }];
const boolValue = value => value === true ? 'yes' : value === false ? 'no' : 'unknown';
const parseBool = value => value === 'yes' ? true : value === 'no' ? false : null;

export default function WorkspaceSetup() {
  const [info, setInfo] = useState(null);
  const [config, setConfig] = useState(null);
  const [opened, setOpened] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let active = true;
    Promise.all([fetch('/api/workspace').then(r => { if (!r.ok) throw Error('Workspace setup could not load.'); return r.json(); }), fetch('/api/configuration').then(r => { if (!r.ok) throw Error('Configuration could not load.'); return r.json(); })])
      .then(([workspace, documents]) => { if (active) { setInfo(workspace); setConfig(documents); setOpened(workspace.setup_required && !workspace.demo); } })
      .catch(e => { if (active) setError(e.message); });
    return () => { active = false; };
  }, []);
  if (!config) return error ? <Alert color="red">{error}</Alert> : null;
  const candidate = config.candidate_profile.candidate;
  const prefs = candidate.search_preferences;
  const identity = candidate.identity;
  const assertions = candidate.ats_screening_assertions;
  const update = (section, key, value) => setConfig(current => ({ ...current, candidate_profile: { ...current.candidate_profile, candidate: { ...current.candidate_profile.candidate, [section]: { ...current.candidate_profile.candidate[section], [key]: value } } } }));
  async function save() {
    setBusy(true); setError('');
    try {
      const profile = structuredClone(config.candidate_profile);
      profile.candidate.search_preferences.setup_completed = true;
      const response = await fetch('/api/configuration', { method: 'PUT', headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'Mission-Control' }, body: JSON.stringify({ candidate_profile: profile, app_settings: { ...config.app_settings, default_country: profile.candidate.search_preferences.target_markets?.[0] || config.app_settings.default_country, default_level: profile.candidate.employment.target_levels?.length === 1 ? profile.candidate.employment.target_levels[0] : 'ALL' } }) });
      if (!response.ok) { const data = await response.json(); throw Error(typeof data.detail === 'string' ? data.detail : 'Could not save setup.'); }
      window.location.reload();
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  return <>
    <Group mb="md" justify="space-between">
      <Text size="sm" c="dimmed">{info?.demo ? 'Fictional offline demo · all postings unverified · preparation disabled' : 'Your workspace stays on this device. Discovery and optional AI contact external services.'}</Text>
      {!info?.demo && <Button size="compact-xs" variant="subtle" onClick={() => setOpened(true)}>Search preferences</Button>}
    </Group>
    <Modal opened={opened} onClose={() => setOpened(false)} title="Set up Job Search Workspace" size="lg">
      <Stack>
        <Text size="sm">Start with your search preferences. Name, contact details, resume and AI keys are optional. Unknown answers stay unknown. You can browse now and return later.</Text>
        {error && <Alert color="red">{error}</Alert>}
        <TextInput label="Residence country" description="Country code, for example CA or DE. Remote eligibility uses this country." value={identity.current_country || ''} onChange={e => update('identity', 'current_country', e.currentTarget.value.toUpperCase())} />
        <TextInput label="Desired roles" description="Comma-separated; discovery currently focuses on software, platform and data engineering." value={(prefs.desired_roles || []).join(',')} onChange={e => update('search_preferences', 'desired_roles', e.currentTarget.value.split(','))} />
        <MultiSelect label="Target markets" data={markets} value={prefs.target_markets || []} onChange={v => update('search_preferences', 'target_markets', v)} />
        <MultiSelect label="Seniority" data={['SDE_I', 'SDE_II', 'SENIOR', 'STAFF', 'PRINCIPAL']} value={candidate.employment.target_levels || []} onChange={v => update('employment', 'target_levels', v)} />
        <MultiSelect label="Work modes" data={['remote', 'hybrid', 'onsite']} value={prefs.work_modes || []} onChange={v => update('search_preferences', 'work_modes', v)} />
        <Select label="Willing to relocate" data={yesNo} value={boolValue(identity.willing_to_relocate)} onChange={v => update('identity', 'willing_to_relocate', parseBool(v))} />
        <Select label="Default sponsorship need" data={yesNo} value={boolValue(assertions.requires_visa_sponsorship)} onChange={v => update('ats_screening_assertions', 'requires_visa_sponsorship', parseBool(v))} />
        {(prefs.target_markets || []).filter(m => m !== 'REMOTE').map(m => <Select key={m} label={`Authorized to work in ${m} without sponsorship`} data={yesNo} value={boolValue(assertions.work_authorization_by_country?.[m]?.authorized)} onChange={v => update('ats_screening_assertions', 'work_authorization_by_country', { ...assertions.work_authorization_by_country, [m]: { ...assertions.work_authorization_by_country?.[m], authorized: parseBool(v) } })} />)}
        <Text size="xs" c="dimmed">Skills, compensation currency/range, country-specific sponsorship needs and optional employer channels can be edited in Settings → Advanced → Candidate profile. No application is submitted automatically.</Text>
        <Group justify="flex-end"><Button variant="subtle" onClick={() => setOpened(false)}>Browse now</Button><Button loading={busy} onClick={save}>Save preferences</Button></Group>
      </Stack>
    </Modal>
  </>;
}
