import { useEffect, useState } from 'react';
import { Accordion, Alert, Button, Group, Modal, MultiSelect, Select, SimpleGrid, Stack, TagsInput, Text, TextInput } from '@mantine/core';
import { FlaskConical, HardDrive, MapPin, SlidersHorizontal, WandSparkles } from 'lucide-react';
import { useQueryRequest, useRequestMutation } from '../hooks/useRequests';
import './WorkspaceSetup.css';

const levels = [
  ['SDE_I', 'Entry level'], ['SDE_II', 'Mid-level'], ['SENIOR', 'Senior'],
  ['STAFF', 'Staff or lead'], ['PRINCIPAL', 'Principal'],
].map(([value, label]) => ({ value, label }));
const workModes = [
  { value: 'remote', label: 'Remote' }, { value: 'hybrid', label: 'Hybrid' }, { value: 'onsite', label: 'On-site' },
];
const yesNo = [{ value: 'unknown', label: 'Unspecified' }, { value: 'yes', label: 'Yes' }, { value: 'no', label: 'No' }];
const boolValue = value => value === true ? 'yes' : value === false ? 'no' : 'unknown';
const parseBool = value => value === 'yes' ? true : value === 'no' ? false : null;

export default function WorkspaceSetup({ workspace, markets, settingsDirty, onOpenAutofillSetup }) {
  const [openChoice, setOpened] = useState(null);
  const [busy, setBusy] = useState(false);
  const info = workspace.data;
  const opened = openChoice ?? Boolean(info?.setup_required && !info.demo);

  if (!info) return workspace.error ? <Alert color="red" title="Workspace details unavailable">
    <Group><Text size="sm">{workspace.error}</Text><Button variant="default" onClick={workspace.refresh}>Retry</Button></Group>
  </Alert> : null;

  const close = () => { if (!busy) setOpened(false); };
  return <>
    <div className="workspace-context">
      <span>{info.demo ? <FlaskConical size={15} /> : <HardDrive size={15} />}
        {info.demo ? 'Offline demo · fictional jobs' : 'Local workspace'}
      </span>
      {!info.demo && <Button size="compact-sm" variant="subtle" leftSection={<SlidersHorizontal size={14} />}
        aria-label="Search preferences" disabled={settingsDirty} onClick={() => setOpened(true)}>Search preferences</Button>}
      {!info.demo && onOpenAutofillSetup && <Button size="compact-sm" variant="subtle" leftSection={<WandSparkles size={14} />}
        aria-label="Set up autofill" onClick={onOpenAutofillSetup}>Set up autofill</Button>}
      {!info.demo && settingsDirty && <Text size="xs">Save your settings to edit search preferences.</Text>}
    </div>
    <Modal
      opened={opened}
      onClose={close}
      title="Search preferences"
      size={660}
      centered
      classNames={{ content: 'preferences-modal', body: 'preferences-modal-body' }}
    >
      {opened && <PreferencesForm onClose={close} onBusy={setBusy} firstRun={info.setup_required} markets={markets} />}
    </Modal>
  </>;
}

function PreferencesForm({ onClose, onBusy, firstRun, markets }) {
  const [config, setConfig] = useState(null);
  const [roles, setRoles] = useState('');
  const [loadError, setLoadError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const { run, cancel } = useQueryRequest();
  const { mutate, busy, error } = useRequestMutation();
  useEffect(() => {
    void run('Could not load search preferences', { url: '/api/configuration' }, {
      setError: setLoadError,
      onSuccess: data => {
        setConfig(data);
        setRoles((data.candidate_profile.candidate.search_preferences.desired_roles || []).join(', '));
      },
    });
    return cancel;
  }, [run, cancel, attempt]);

  if (!config) return loadError ? <Alert title="Preferences unavailable" color="red">{loadError}
    <Button variant="subtle" onClick={() => setAttempt(value => value + 1)}>Retry</Button>
  </Alert> : <Text role="status">Loading preferences…</Text>;

  const candidate = config.candidate_profile.candidate;
  const prefs = candidate.search_preferences;
  function update(section, key, value) {
    setConfig(current => {
      const profile = current.candidate_profile;
      const data = profile.candidate;
      return { ...current, candidate_profile: { ...profile, candidate: {
        ...data, [section]: { ...data[section], [key]: value },
      } } };
    });
  }

  function save(event) {
    event.preventDefault();
    const profile = structuredClone(config.candidate_profile);
    profile.candidate.search_preferences.desired_roles = roles.split(',').map(role => role.trim()).filter(Boolean);
    profile.candidate.search_preferences.setup_completed = true;
    const selectedLevels = candidate.employment.target_levels || [];
    const appSettings = { ...config.app_settings, default_country: prefs.target_markets?.[0] || config.app_settings.default_country,
      default_level: selectedLevels.length === 1 ? selectedLevels[0] : 'ALL' };
    void mutate('Could not save search preferences', '/api/configuration', {
      method: 'PUT', headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'Mission-Control' },
      body: JSON.stringify({ candidate_profile: profile, app_settings: appSettings }),
    }, { setBusy: onBusy, onSuccess: () => window.location.reload() });
  }

  return <form onSubmit={save} className="preferences-form">
    <Text size="sm" c="dimmed" className="preferences-intro">Set a starting point for your search. All fields are optional.</Text>
    <SearchPreferenceFields candidate={candidate} markets={markets} onChange={update} roleField={(
      <TextInput label="Desired roles" description="Separate job titles with commas."
        placeholder="Platform engineer, Data engineer"
        value={roles} onChange={event => setRoles(event.currentTarget.value)} />
    )} />
    {error && <Alert color="red" role="alert" title="Preferences could not be saved">{error}</Alert>}
    <Group justify="flex-end" className="preferences-actions">
      <Button variant="default" onClick={onClose} disabled={busy}>{firstRun ? 'Browse now' : 'Cancel'}</Button>
      <Button type="submit" loading={busy}>Save preferences</Button>
    </Group>
  </form>;
}

export function SearchPreferenceFields({ candidate, markets, onChange: update, roleField }) {
  const prefs = candidate.search_preferences || {};
  const identity = candidate.identity || {};
  const assertions = candidate.ats_screening_assertions || {};

  return <Stack gap="lg" className="search-preference-fields">
    <div className="preferences-targets">
      {roleField ?? (
        <TagsInput label="Desired roles" description="Press Enter after each job title."
          placeholder="Add a job title" value={prefs.desired_roles || []}
          onChange={value => update('search_preferences', 'desired_roles', value)} />
      )}
      <MultiSelect label="Target markets" placeholder="Choose markets" data={markets} value={prefs.target_markets || []} onChange={v => update('search_preferences', 'target_markets', v)} />
      <SimpleGrid cols={{ base: 1, xs: 2 }}>
        <MultiSelect label="Seniority" placeholder="Choose levels" data={levels} value={candidate.employment?.target_levels || []} onChange={v => update('employment', 'target_levels', v)} />
        <MultiSelect label="Work arrangements" placeholder="Choose arrangements" data={workModes} value={prefs.work_modes || []} onChange={v => update('search_preferences', 'work_modes', v)} />
      </SimpleGrid>
    </div>
    <Accordion variant="separated" className="preferences-eligibility">
      <Accordion.Item value="eligibility">
        <Accordion.Control icon={<MapPin size={17} />}>Location and work authorization</Accordion.Control>
        <Accordion.Panel><Stack gap="sm">
          <TextInput label="Country of residence" description="Enter your country code for remote eligibility checks." placeholder="e.g. CA"
            value={identity.current_country || ''} onChange={e => update('identity', 'current_country', e.currentTarget.value.toUpperCase())} />
          <Select label="Willing to relocate" data={yesNo} value={boolValue(identity.willing_to_relocate)} onChange={v => update('identity', 'willing_to_relocate', parseBool(v))} />
          <Select label="Do you generally need visa sponsorship?" data={yesNo} value={boolValue(assertions.requires_visa_sponsorship)} onChange={v => update('ats_screening_assertions', 'requires_visa_sponsorship', parseBool(v))} />
          {(prefs.target_markets || []).filter(m => m !== 'REMOTE').map(m => <Select key={m}
            label={`Authorized to work in ${markets.find(option => option.value === m)?.label || m} without sponsorship?`}
            data={yesNo} value={boolValue(assertions.work_authorization_by_country?.[m]?.authorized)}
            onChange={v => update('ats_screening_assertions', 'work_authorization_by_country', {
              ...assertions.work_authorization_by_country,
              [m]: { ...assertions.work_authorization_by_country?.[m], authorized: parseBool(v) },
            })} />)}
        </Stack></Accordion.Panel>
      </Accordion.Item>
    </Accordion>
  </Stack>;
}
