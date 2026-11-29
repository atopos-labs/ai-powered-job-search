import { useCallback, useEffect, useState, useRef } from 'react';
import { useQueryRequest, useRequestMutation, useResourceQuery } from '../hooks/useRequests';
import ProviderModelField from '../components/ProviderModelField';
import { SearchPreferenceFields } from '../components/WorkspaceSetup';
import { useMediaQuery } from '@mantine/hooks';
import './ConfigView.css';
import { browserDiscoveryOptions, postingAnalysisOptions } from '../utils/discoveryPresentation';
import {
  Accordion,
  Alert,
  Anchor,
  Paper,
  ThemeIcon,
  Badge,
  Button,
  Card,
  Group,
  Loader,
  Menu,
  NativeSelect,
  NumberInput,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Tabs,
  Text,
  Textarea,
  TextInput,
  Title,
} from '@mantine/core';
import {
  Activity,
  AlertCircle,
  Check,
  ChevronDown,
  Download,
  FileCode2,
  FileText,
  FileUp,
  Save,
  ShieldCheck,
  Search,
  SlidersHorizontal,
  Workflow,
  Trash2,
  UploadCloud,
  UserRound,
} from 'lucide-react';

const CONFIG_DOCS = [
  ['candidate_profile', 'Candidate profile'],
  ['work_preferences', 'Work preferences'],
  ['search_policy', 'Relocation search policy'],
  ['remote_search_policy', 'Remote-work policy'],
  ['visa_rules', 'Visa rules'],
];

const LEVELS = [
  { value: 'SDE_I', label: 'SDE 1 · <2 YOE' },
  { value: 'SDE_II', label: 'SDE 2 · 2–<5 YOE' },
  { value: 'SENIOR', label: 'Senior Engineer · 5–<8 YOE' },
  { value: 'STAFF', label: 'Lead / Staff · 8–<12 YOE' },
  { value: 'PRINCIPAL', label: 'Principal · 12+ YOE' },
  { value: 'ALL', label: 'All levels' },
];

const PROFILE_LISTS = [
  ['coding_languages', 'Languages'],
  ['frameworks', 'Frameworks & tools'],
  ['cloud_infrastructure', 'Cloud & infrastructure'],
  ['architecture', 'Architecture'],
  ['ai_genai', 'AI / GenAI'],
  ['leadership', 'Leadership strengths'],
];

const SEARCH_LISTS = [
  ['primary_levels', 'Primary levels'],
  ['secondary_volume_levels', 'Secondary levels'],
  ['selective_stretch_levels', 'Stretch levels'],
  ['deprioritized_levels', 'Deprioritized levels'],
  ['priority_domains', 'Priority domains'],
  ['priority_languages', 'Priority languages'],
  ['exclude_unless_explicitly_transferable', 'Exclude unless transferable'],
  ['priority_channels', 'Preferred channels'],
];

const AI_PROVIDER_TASKS = [
  {
    key: 'default_analysis_engine',
    label: 'Posting analysis',
    description: 'Assess collected postings for fit, eligibility and sponsorship.',
    options: postingAnalysisOptions,
    defaultValue: 'jev',
  },
  {
    key: 'default_engine',
    label: 'Additional web discovery',
    description: 'Look beyond employer listings. Codex and OpenCode use Chrome DevTools. Antigravity uses JEV Browser.',
    options: browserDiscoveryOptions,
    defaultValue: 'direct',
  },
  {
    key: 'default_url_audit_engine',
    label: 'Saved link checks',
    description: 'Assess imported link previews and recheck saved postings. Off still checks whether links open.',
    options: postingAnalysisOptions,
    defaultValue: 'jev',
  },
  {
    key: 'repost_matching_engine',
    label: 'Repost matching',
    description: 'Compare similar postings when you choose Match likely reposts. Off keeps exact matching.',
    options: postingAnalysisOptions,
    defaultValue: 'jev',
  },
  {
    key: 'default_autofill_engine',
    label: 'Application preparation',
    description: 'Draft missing answers and fill forms in Chrome for your review. You submit the application yourself.',
    options: browserDiscoveryOptions.filter(({ value }) => value !== 'direct'),
    defaultValue: 'gemini',
  },
];

export default function ConfigView({ demo, markets, onSaved, onDirtyChange, onOpenSourceHealth, onOpenOutcomeFunnel, onOpenPreferenceFeedback }) {
  const compactLayout = useMediaQuery('(max-width: 70em)');
  const [section, setSection] = useState('candidate');
  const [advancedItems, setAdvancedItems] = useState([]);
  const workPreferencesControl = useRef(null);
  const [documents, setDocuments] = useState(null);
  const [jsonDrafts, setJsonDrafts] = useState({});
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [savedSnapshot, setSavedSnapshot] = useState('');
  const [extensionPairings, setExtensionPairings] = useState([]);
  const [extensionPairingCode, setExtensionPairingCode] = useState(null);
  const [extensionPairingError, setExtensionPairingError] = useState('');
  const [extensionPairingBusy, setExtensionPairingBusy] = useState(false);
  const { run, cancel } = useQueryRequest();
  const { mutate } = useRequestMutation();

  useEffect(() => {
    void run('Configuration request failed', { url: '/api/configuration' }, {
      strictJson: true, rawDetail: true, startLoading: false, setLoading, setError,
      onSuccess: (data) => {
        const drafts = Object.fromEntries(CONFIG_DOCS.map(([key]) => [key, stringify(data[key])]));
        setDocuments(data);
        setJsonDrafts(drafts);
        setSavedSnapshot(JSON.stringify({ documents: data, drafts }));
      },
    });
    return cancel;
  }, [run, cancel]);

  const refreshExtensionPairings = useCallback(async () => {
    try {
      const response = await fetch('/api/extension/pairings');
      const body = await response.json().catch(() => []);
      if (!response.ok) throw new Error(typeof body.detail === 'string' ? body.detail : 'Could not load paired extensions.');
      setExtensionPairings(Array.isArray(body) ? body : []);
    } catch (pairingLoadError) {
      setExtensionPairingError(pairingLoadError.message || 'Could not load paired extensions.');
    }
  }, []);

  useEffect(() => { if (!demo) void refreshExtensionPairings(); }, [demo, refreshExtensionPairings]);

  const createExtensionPairingCode = async () => {
    setExtensionPairingBusy(true);
    setExtensionPairingError('');
    try {
      const response = await fetch('/api/extension/pairing-codes', {
        method: 'POST',
        headers: { 'X-Requested-With': 'Mission-Control' },
      });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(typeof body.detail === 'string' ? body.detail : body.detail?.message || 'Could not create a pairing code.');
      setExtensionPairingCode(body);
    } catch (pairingError) {
      setExtensionPairingError(pairingError.message || 'Could not create a pairing code.');
    } finally { setExtensionPairingBusy(false); }
  };

  const revokeExtensionPairing = async (pairingId) => {
    setExtensionPairingBusy(true);
    setExtensionPairingError('');
    try {
      const response = await fetch(`/api/extension/pairings/${encodeURIComponent(pairingId)}`, {
        method: 'DELETE',
        headers: { 'X-Requested-With': 'Mission-Control' },
      });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(typeof body.detail === 'string' ? body.detail : 'Could not revoke the pairing.');
      setExtensionPairings((current) => current.filter((item) => item.id !== pairingId));
      setExtensionPairingCode(null);
    } catch (pairingError) {
      setExtensionPairingError(pairingError.message || 'Could not revoke the pairing.');
    } finally { setExtensionPairingBusy(false); }
  };

  const updateDocument = (key, value) => {
    setDocuments((current) => ({ ...current, [key]: value }));
    setJsonDrafts((current) => ({ ...current, [key]: stringify(value) }));
    setNotice('');
  };

  const updateProfile = (path, value) => {
    if (!documents) return;
    const next = structuredClone(documents.candidate_profile);
    let cursor = next;
    path.slice(0, -1).forEach((part) => {
      if (!cursor[part] || typeof cursor[part] !== 'object' || Array.isArray(cursor[part])) {
        cursor[part] = {};
      }
      cursor = cursor[part];
    });
    cursor[path.at(-1)] = value;
    updateDocument('candidate_profile', next);
  };

  const updateSettings = (key, value) => {
    const changes = key === 'default_engine'
      ? { default_engine: value, use_jev_browser: value !== 'direct' }
      : { [key]: value };
    setDocuments((current) => ({ ...current, app_settings: { ...current.app_settings, ...changes } }));
    setNotice('');
  };

  const applyJsonDraft = (key) => {
    try {
      const parsed = JSON.parse(jsonDrafts[key]);
      if (!parsed || Array.isArray(parsed) || typeof parsed !== 'object') {
        throw new Error('The document root must be a JSON object.');
      }
      updateDocument(key, parsed);
      setNotice(`${labelFor(key)} JSON applied.`);
      setError('');
    } catch (parseError) {
      setError(`${labelFor(key)}: ${parseError.message}`);
    }
  };

  const save = async () => {
    setError('');
    setNotice('');
    let nextDocuments;
    try {
      nextDocuments = { ...documents };
      for (const [key] of CONFIG_DOCS) {
        const parsed = JSON.parse(jsonDrafts[key]);
        if (!parsed || Array.isArray(parsed) || typeof parsed !== 'object') {
          throw new Error(`${labelFor(key)} must be a JSON object.`);
        }
        nextDocuments[key] = parsed;
      }
    } catch (parseError) {
      setError(`Fix the JSON before saving: ${parseError.message}`);
      return;
    }

    await mutate((status) => `Save failed (${status})`, '/api/configuration', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(nextDocuments),
    }, {
      strictJson: true, rawDetail: true, setBusy: setSaving, setError,
      onSuccess: (result) => {
        const saved = result.configuration;
        const drafts = Object.fromEntries(CONFIG_DOCS.map(([key]) => [key, stringify(saved[key])]));
        setDocuments(saved);
        setJsonDrafts(drafts);
        setSavedSnapshot(JSON.stringify({ documents: saved, drafts }));
        onSaved?.(result);
        setNotice('Settings saved.');
      },
    });
  };

  const candidate = documents?.candidate_profile?.candidate || {};
  const identity = candidate.identity || {};
  const links = candidate.links || {};
  const employment = candidate.employment || {};
  const education = candidate.education || {};
  const stack = candidate.technical_stack || {};
  const search = candidate.search_preferences || {};
  const screening = candidate.ats_screening_assertions || {};
  const settings = documents?.app_settings || {};
  const currentSnapshot = JSON.stringify({ documents, drafts: jsonDrafts });
  const hasUnsavedChanges = Boolean(savedSnapshot && currentSnapshot !== savedSnapshot);

  useEffect(() => {
    onDirtyChange?.(hasUnsavedChanges);
  }, [hasUnsavedChanges, onDirtyChange]);

  useEffect(() => {
    const warnBeforeLeave = (event) => {
      if (!hasUnsavedChanges) return;
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', warnBeforeLeave);
    return () => window.removeEventListener('beforeunload', warnBeforeLeave);
  }, [hasUnsavedChanges]);

  if (loading) return <Card withBorder><Text size="sm">Loading local configuration…</Text></Card>;
  if (!documents) {
    return <Alert color="red" title="Could not load configuration" icon={<AlertCircle size={16} />}>{error || 'The config API did not return any settings.'}</Alert>;
  }

  return (
    <Stack gap="lg" className="config-workspace">
      <header className="settings-header">
        <div>
          <Title order={1}>Settings</Title>
          <Text c="dimmed">Manage your profile, job search, and AI providers.</Text>
        </div>
      </header>

      <Group component="section" aria-label="Settings actions" justify="space-between" className="config-save-bar">
        <Text size="sm" role="status" className="settings-save-status" data-dirty={hasUnsavedChanges}>
          <span aria-hidden="true" />{hasUnsavedChanges ? 'Unsaved changes' : 'All changes saved'}
        </Text>
        <Group gap="xs">
          <Menu position="bottom-end" withinPortal>
            <Menu.Target><Button variant="default" leftSection={<Activity size={15} />}>Diagnostics & feedback</Button></Menu.Target>
            <Menu.Dropdown>
              <Menu.Item onClick={onOpenSourceHealth}>Source health</Menu.Item>
              <Menu.Item onClick={onOpenOutcomeFunnel}>Application outcomes</Menu.Item>
              <Menu.Item onClick={onOpenPreferenceFeedback}>Preference feedback</Menu.Item>
            </Menu.Dropdown>
          </Menu>
          <Button onClick={save} disabled={!hasUnsavedChanges} loading={saving} leftSection={<Save size={15} />}>Save changes</Button>
        </Group>
      </Group>

      {error && <Alert color="red" title="Could not save settings" icon={<AlertCircle size={16} />} withCloseButton onClose={() => setError('')}>{error}</Alert>}
      {notice && <Alert color="blue" icon={<Check size={16} />} withCloseButton onClose={() => setNotice('')}>{notice}</Alert>}

      <Tabs
        value={section}
        onChange={setSection}
        orientation={compactLayout ? 'horizontal' : 'vertical'}
        keepMounted={false}
        variant="unstyled"
        className="settings-layout"
      >
        <Tabs.List aria-label="Settings sections" className="settings-nav">
          <Tabs.Tab value="candidate" leftSection={<UserRound size={17} />}>Profile & resume</Tabs.Tab>
          <Tabs.Tab value="scout" leftSection={<Search size={17} />}>Search defaults</Tabs.Tab>
          <Tabs.Tab value="preferences" leftSection={<SlidersHorizontal size={17} />}>Preferences</Tabs.Tab>
          <Tabs.Tab value="ai-providers" leftSection={<Workflow size={17} />}>AI providers</Tabs.Tab>
          <Tabs.Tab value="advanced" leftSection={<FileCode2 size={17} />}>Advanced</Tabs.Tab>
        </Tabs.List>

        <Tabs.Panel value="candidate" className="settings-panel">
          <Stack gap="md">
            <Card withBorder>
              <Stack gap="md">
                <SectionTitle title="Personal details" detail="Used to assess location eligibility and personalize application material." />
                <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }}>
                  <TextInput label="Full name" value={identity.full_name || ''} onChange={(event) => updateProfile(['candidate', 'identity', 'full_name'], event.currentTarget.value)} />
                  <TextInput type="email" label="Email" value={identity.email || ''} onChange={(event) => updateProfile(['candidate', 'identity', 'email'], event.currentTarget.value)} />
                  <TextInput type="tel" label="Phone" value={identity.phone || ''} onChange={(event) => updateProfile(['candidate', 'identity', 'phone'], event.currentTarget.value)} />
                  <TextInput label="Current city" value={identity.current_city || ''} onChange={(event) => updateProfile(['candidate', 'identity', 'current_city'], event.currentTarget.value)} />
                  <TextInput label="Current country" value={identity.current_country || ''} onChange={(event) => updateProfile(['candidate', 'identity', 'current_country'], event.currentTarget.value)} />
                  <Select label="Willing to relocate" data={[{ value: 'unknown', label: 'Unknown' }, { value: 'yes', label: 'Yes' }, { value: 'no', label: 'No' }]} value={identity.willing_to_relocate === true ? 'yes' : identity.willing_to_relocate === false ? 'no' : 'unknown'} onChange={value => updateProfile(['candidate', 'identity', 'willing_to_relocate'], value === 'yes' ? true : value === 'no' ? false : null)} />
                </SimpleGrid>
                <details className="profile-extra">
                  <summary>Additional details for application forms</summary>
                  <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }}>
                      <TextInput label="First name" value={identity.first_name || ''} onChange={(event) => updateProfile(['candidate', 'identity', 'first_name'], event.currentTarget.value)} />
                      <TextInput label="Last name" value={identity.last_name || ''} onChange={(event) => updateProfile(['candidate', 'identity', 'last_name'], event.currentTarget.value)} />
                      <TextInput label="Citizenship" value={identity.citizenship || ''} onChange={(event) => updateProfile(['candidate', 'identity', 'citizenship'], event.currentTarget.value)} />
                      <TextInput label="Street address" value={identity.address_line1 || ''} onChange={(event) => updateProfile(['candidate', 'identity', 'address_line1'], event.currentTarget.value)} />
                      <TextInput label="City" value={identity.city || ''} onChange={(event) => updateProfile(['candidate', 'identity', 'city'], event.currentTarget.value)} />
                      <TextInput label="Postcode / ZIP" value={identity.postcode || ''} onChange={(event) => updateProfile(['candidate', 'identity', 'postcode'], event.currentTarget.value)} />
                      <TextInput label="Country of residence" value={identity.country || ''} onChange={(event) => updateProfile(['candidate', 'identity', 'country'], event.currentTarget.value)} />
                      <TextInput label="Date of birth" description="YYYY-MM-DD. Only filled when the form asks." value={identity.dob || ''} onChange={(event) => updateProfile(['candidate', 'identity', 'dob'], event.currentTarget.value)} />
                      <TextInput label="Gender" value={identity.gender || ''} onChange={(event) => updateProfile(['candidate', 'identity', 'gender'], event.currentTarget.value)} />
                  </SimpleGrid>
                </details>
                <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }}>
                  <TextInput label="LinkedIn" value={links.linkedin || ''} onChange={(event) => updateProfile(['candidate', 'links', 'linkedin'], event.currentTarget.value)} />
                  <TextInput label="GitHub" value={links.github || ''} onChange={(event) => updateProfile(['candidate', 'links', 'github'], event.currentTarget.value)} />
                  <TextInput label="Portfolio" value={links.portfolio || ''} onChange={(event) => updateProfile(['candidate', 'links', 'portfolio'], event.currentTarget.value)} />
                </SimpleGrid>
              </Stack>
            </Card>

            <Card withBorder>
              <Stack gap="md">
                <SectionTitle title="Resume" detail="Keep a local PDF ready for application preparation." />
                {demo ? <Text size="sm" c="dimmed">Resume uploads are available in your personal workspace.</Text> : <ResumeDropzone
                  resumePath={identity.resume_path || ''}
                  onPathChange={(val) => updateProfile(['candidate', 'identity', 'resume_path'], val)}
                />}
              </Stack>
            </Card>

            <Card withBorder>
              <Stack gap="sm">
                <SectionTitle title="Experience & education" detail="These facts influence seniority matching and the candidate summary." />
                <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }}>
                  <TextInput label="Current role" value={employment.current_role || ''} onChange={(event) => updateProfile(['candidate', 'employment', 'current_role'], event.currentTarget.value)} />
                  <TextInput label="Current company" value={employment.current_company || ''} onChange={(event) => updateProfile(['candidate', 'employment', 'current_company'], event.currentTarget.value)} />
                  <TextInput label="Current location" value={employment.current_location || ''} onChange={(event) => updateProfile(['candidate', 'employment', 'current_location'], event.currentTarget.value)} />
                  <NumberInput label="Years of experience" min={0} max={80} decimalScale={1} value={employment.total_years_experience ?? 0} onChange={(value) => updateProfile(['candidate', 'employment', 'total_years_experience'], Number(value) || 0)} />
                  <NumberInput label="Notice period (days)" min={0} max={730} value={employment.notice_period_days ?? 0} onChange={(value) => updateProfile(['candidate', 'employment', 'notice_period_days'], Number(value) || 0)} />
                  <Textarea label="Target levels" description="One per line" minRows={2} autosize maxRows={4} value={listText(employment.target_levels)} onChange={(event) => updateProfile(['candidate', 'employment', 'target_levels'], splitList(event.currentTarget.value))} />
                  <TextInput label="Degree" value={education.degree || ''} onChange={(event) => updateProfile(['candidate', 'education', 'degree'], event.currentTarget.value)} />
                  <TextInput label="Field of study" value={education.field_of_study || ''} onChange={(event) => updateProfile(['candidate', 'education', 'field_of_study'], event.currentTarget.value)} />
                  <TextInput label="Institution" value={education.institution || ''} onChange={(event) => updateProfile(['candidate', 'education', 'institution'], event.currentTarget.value)} />
                  <NumberInput label="Graduation year" min={1950} max={2100} value={education.graduation_year ?? ''} onChange={(value) => updateProfile(['candidate', 'education', 'graduation_year'], value === '' ? null : Number(value))} />
                </SimpleGrid>
              </Stack>
            </Card>

            <Accordion variant="separated">
              <Accordion.Item value="technical-profile">
                <Accordion.Control>
                  <Stack gap={2}>
                    <Text fw={700}>Technical profile</Text>
                    <Text size="xs" c="dimmed">Skills, search preferences, and application answers</Text>
                  </Stack>
                </Accordion.Control>
                <Accordion.Panel>
                  <Card withBorder>
                    <Stack gap="sm">
                      <SectionTitle title="Skills and matching" detail="One item per line. Detailed evidence and career history remain editable in the full JSON." />
                      <SimpleGrid cols={{ base: 1, md: 2 }}>
                        {PROFILE_LISTS.map(([key, label]) => (
                          <Textarea key={key} label={label} minRows={2} autosize maxRows={6} value={listText(stack[key])} onChange={(event) => updateProfile(['candidate', 'technical_stack', key], splitList(event.currentTarget.value))} />
                        ))}
                      </SimpleGrid>
                      <SimpleGrid cols={{ base: 1, sm: 2 }}>
                        {SEARCH_LISTS.map(([key, label]) => (
                          <Textarea key={key} label={label} minRows={2} autosize maxRows={5} value={listText(search[key])} onChange={(event) => updateProfile(['candidate', 'search_preferences', key], splitList(event.currentTarget.value))} />
                        ))}
                      </SimpleGrid>
                      <SectionTitle title="Application answers" detail="Defaults used only when an application asks for these details." />
                      <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }}>
                        <Select label="Requires visa sponsorship" data={[{ value: 'unknown', label: 'Unknown' }, { value: 'yes', label: 'Yes' }, { value: 'no', label: 'No' }]} value={screening.requires_visa_sponsorship === true ? 'yes' : screening.requires_visa_sponsorship === false ? 'no' : 'unknown'} onChange={value => updateProfile(['candidate', 'ats_screening_assertions', 'requires_visa_sponsorship'], value === 'yes' ? true : value === 'no' ? false : null)} />
                        <Select label="Has domestic work authorization" data={[{ value: 'unknown', label: 'Unknown' }, { value: 'yes', label: 'Yes' }, { value: 'no', label: 'No' }]} value={screening.has_domestic_work_authorization_without_sponsorship === true ? 'yes' : screening.has_domestic_work_authorization_without_sponsorship === false ? 'no' : 'unknown'} onChange={value => updateProfile(['candidate', 'ats_screening_assertions', 'has_domestic_work_authorization_without_sponsorship'], value === 'yes' ? true : value === 'no' ? false : null)} />
                        <TextInput label="Salary expectation" description="Used for Salary / Compensation ATS fields." value={String(screening.salary_expectation?.preferred_display ?? screening.salary_expectation?.target ?? screening.salary_expectation?.amount ?? '')} onChange={(event) => updateProfile(['candidate', 'ats_screening_assertions', 'salary_expectation'], { ...(screening.salary_expectation || {}), amount: event.currentTarget.value === '' ? '' : Number(event.currentTarget.value) || event.currentTarget.value, preferred_display: event.currentTarget.value })} />
                      </SimpleGrid>
                      <SectionTitle title="Equal Employment Opportunity (EEO)" detail="Optional answers for employer demographic questionnaires. Leave any field blank to keep it unspecified." />
                      <SimpleGrid cols={{ base: 1, sm: 2 }}>
                        <TextInput label="Gender for EEO questions" value={screening.eeo_choices?.gender ?? screening.eeo_demographic_preference ?? ''} onChange={(event) => updateProfile(['candidate', 'ats_screening_assertions', 'eeo_choices'], { ...(screening.eeo_choices || {}), gender: event.currentTarget.value })} />
                        <TextInput label="Race or ethnicity" value={screening.eeo_choices?.race_ethnicity ?? ''} onChange={(event) => updateProfile(['candidate', 'ats_screening_assertions', 'eeo_choices'], { ...(screening.eeo_choices || {}), race_ethnicity: event.currentTarget.value })} />
                        <TextInput label="Veteran status" value={screening.eeo_choices?.veteran_status ?? ''} onChange={(event) => updateProfile(['candidate', 'ats_screening_assertions', 'eeo_choices'], { ...(screening.eeo_choices || {}), veteran_status: event.currentTarget.value })} />
                        <TextInput label="Disability status" value={screening.eeo_choices?.disability_status ?? ''} onChange={(event) => updateProfile(['candidate', 'ats_screening_assertions', 'eeo_choices'], { ...(screening.eeo_choices || {}), disability_status: event.currentTarget.value })} />
                      </SimpleGrid>
                    </Stack>
                  </Card>
                </Accordion.Panel>
              </Accordion.Item>
            </Accordion>

          </Stack>
        </Tabs.Panel>

        <Tabs.Panel value="preferences" className="settings-panel">
          <Stack gap="md">
            <Card withBorder>
              <Stack gap="md">
                <SectionTitle title="Work preferences" detail="Choose the jobs, locations, and arrangements you want to pursue." />
                <SearchPreferenceFields candidate={candidate} markets={markets} onChange={(group, key, value) => updateProfile(['candidate', group, key], value)} />
              </Stack>
            </Card>
            <Card withBorder>
              <Group justify="space-between" align="center">
                <SectionTitle title="Detailed work preferences" detail="Edit relocation timing and the full work-preferences document." />
                <Button variant="default" onClick={() => {
                  setAdvancedItems((items) => items.includes('work-preferences-json') ? items : [...items, 'work-preferences-json']);
                  setSection('advanced');
                  requestAnimationFrame(() => workPreferencesControl.current?.focus());
                }}>Open work preferences JSON</Button>
              </Group>
            </Card>
          </Stack>
        </Tabs.Panel>

        <Tabs.Panel value="scout" className="settings-panel">
          <Card withBorder>
            <Stack gap="md">
              <SectionTitle title="Search defaults" detail="Used by Find jobs unless you change a setting for one run." />
              <SimpleGrid cols={{ base: 1, sm: 2 }}>
                <Select label="Default market" data={markets} value={settings.default_country} onChange={(value) => value && updateSettings('default_country', value)} searchable />
                <Select label="Default seniority" data={LEVELS} value={settings.default_level} onChange={(value) => value && updateSettings('default_level', value)} />
                <NumberInput label="Max roles per source" description="Collection cap per employer/source, not a total-result cap." min={1} max={100} value={settings.max_per_source} onChange={(value) => updateSettings('max_per_source', Number(value) || 1)} />
              </SimpleGrid>
              <Textarea label="Default search guidance" description="Optional; can still be changed for one search." minRows={2} autosize maxRows={5} maxLength={4000} value={settings.default_guidance || ''} onChange={(event) => updateSettings('default_guidance', event.currentTarget.value)} />
              <SimpleGrid cols={{ base: 1, sm: 2 }}>
                <Switch label="Dry run by default" description="Do not save search results unless changed for a run." checked={Boolean(settings.dry_run)} onChange={(event) => updateSettings('dry_run', event.currentTarget.checked)} />
                <Switch label="Role audit by default" description="Write per-role include/drop decisions to a local audit file." checked={Boolean(settings.audit_rejections)} onChange={(event) => updateSettings('audit_rejections', event.currentTarget.checked)} />
              </SimpleGrid>
            </Stack>
          </Card>
        </Tabs.Panel>

        <Tabs.Panel value="ai-providers" className="settings-panel">
          <AIProviderSettings settings={settings} onChange={updateSettings} />
        </Tabs.Panel>

        <Tabs.Panel value="advanced" className="settings-panel">
          <Stack gap="md">
            <Accordion variant="separated" multiple value={advancedItems} onChange={setAdvancedItems}>
              <Accordion.Item value="chrome-preparation">
                <Accordion.Control>Chrome extension pairing</Accordion.Control>
                <Accordion.Panel>
                  {demo ? <Text size="sm">Pairing is available in your personal workspace.</Text> : (
                    <Stack gap="sm">
                      <Button component="a" href="/api/extension/download" download size="xs" w="fit-content" variant="light" leftSection={<Download size={14} />}>Download extension ZIP</Button>
                      <Text size="sm" c="dimmed">Extract the ZIP. Open <code>chrome://extensions</code>, enable Developer mode, and choose Load unpacked. Select the folder containing <code>manifest.json</code>.</Text>
                      <Text size="sm" c="dimmed">Open Job Search Companion from Chrome's Extensions menu and enter the pairing code below. Keep the local app running while you use the extension.</Text>
                      <Text size="sm" c="dimmed">Current Chrome tab mode uses Chrome DevTools MCP. In Chrome 144+, enable remote debugging at <code>chrome://inspect/#remote-debugging</code> and approve the agent connection. No companion extension or browser token is required.</Text>
                      {extensionPairingError && <Alert color="red" title="Extension pairing" icon={<AlertCircle size={16} />}>{extensionPairingError}</Alert>}
                      {extensionPairingCode ? (
                        <Alert color="blue" title="Enter this code in the extension popup" icon={<ShieldCheck size={16} />}>
                          <Text size="xl" fw={700} ff="monospace">{extensionPairingCode.code}</Text>
                          <Text size="xs">Expires {new Date(extensionPairingCode.expires_at).toLocaleTimeString()} · one use</Text>
                          <Button mt="xs" size="compact-xs" variant="subtle" onClick={createExtensionPairingCode} loading={extensionPairingBusy}>Generate a new code</Button>
                        </Alert>
                      ) : (
                        <Button size="xs" w="fit-content" onClick={createExtensionPairingCode} loading={extensionPairingBusy}>Generate pairing code</Button>
                      )}
                      {extensionPairings.length > 0 && <Stack gap={6}>
                        <Group justify="space-between">
                          <Text size="sm" fw={600}>Paired extensions</Text>
                          <Button size="compact-xs" variant="subtle" onClick={refreshExtensionPairings}>Refresh</Button>
                        </Group>
                        {extensionPairings.map((pairing) => <Group key={pairing.id} justify="space-between" gap="xs">
                          <Text size="xs">Chrome extension · paired {new Date(pairing.created_at).toLocaleString()}</Text>
                          <Button size="compact-xs" variant="subtle" color="red" onClick={() => revokeExtensionPairing(pairing.id)} loading={extensionPairingBusy}>Revoke</Button>
                        </Group>)}
                      </Stack>}
                    </Stack>
                  )}
                </Accordion.Panel>
              </Accordion.Item>
              <Accordion.Item value="candidate-json">
                <Accordion.Control>Complete candidate profile JSON</Accordion.Control>
                <Accordion.Panel><JsonEditor title="Complete candidate profile" description="Edit candidate_profile.json. Keep verified claims evidence-backed." value={jsonDrafts.candidate_profile} onChange={(value) => setJsonDrafts((current) => ({ ...current, candidate_profile: value }))} onApply={() => applyJsonDraft('candidate_profile')} /></Accordion.Panel>
              </Accordion.Item>
              <Accordion.Item value="work-preferences-json">
                <Accordion.Control ref={workPreferencesControl}>Detailed work preferences JSON</Accordion.Control>
                <Accordion.Panel><JsonEditor title="Complete work preferences" description="Edit work_preferences.json. Arrays are JSON arrays; booleans must be true or false." value={jsonDrafts.work_preferences} onChange={(value) => setJsonDrafts((current) => ({ ...current, work_preferences: value }))} onApply={() => applyJsonDraft('work_preferences')} /></Accordion.Panel>
              </Accordion.Item>
            </Accordion>
            <Alert color="cyan" title="Policies are advanced configuration" icon={<FileCode2 size={16} />}>
              Policy and rule files change eligibility decisions. Edit only when you understand their effect.
            </Alert>
            <Accordion variant="separated" multiple defaultValue={[]}>
              {[
                ['search_policy', 'Relocation search policy', 'Sponsor gates, ranking weights, application thresholds, and reporting.'],
                ['remote_search_policy', 'Remote-work policy', 'Remote geography, engagement, compensation, and eligibility rules.'],
                ['visa_rules', 'Visa rules', 'Jurisdiction requirements, official sources, and sponsor disqualifiers.'],
              ].map(([key, title, description]) => (
                <Accordion.Item key={key} value={key}>
                  <Accordion.Control>{title}</Accordion.Control>
                  <Accordion.Panel><JsonEditor title={title} description={description} value={jsonDrafts[key]} onChange={(value) => setJsonDrafts((current) => ({ ...current, [key]: value }))} onApply={() => applyJsonDraft(key)} /></Accordion.Panel>
                </Accordion.Item>
              ))}
            </Accordion>
          </Stack>
        </Tabs.Panel>
      </Tabs>
      <p className="settings-privacy"><ShieldCheck size={16} />Your profile is stored on this device. AI tasks may send relevant posting or profile details to your chosen provider.</p>
    </Stack>
  );
}

function SectionTitle({ id, title, detail }) {
  return <div className="settings-section-title"><Title id={id} order={2} size="h4">{title}</Title><Text size="sm" c="dimmed" mt={3}>{detail}</Text></div>;
}

function AIProviderSettings({ settings, onChange }) {
  const [setupOpened, setSetupOpened] = useState(false);
  const { data: modelOptions } = useResourceQuery('Could not load provider models', '/api/settings/model-options', {
    enabled: setupOpened,
  });

  return (
    <section className="ai-provider-settings" aria-labelledby="ai-provider-heading">
      <SectionTitle id="ai-provider-heading" title="Default providers by task" detail="Choose which provider each job search task uses." />
      <div className="ai-provider-list">
        {AI_PROVIDER_TASKS.map(({ key, label, description, options, defaultValue }) => (
          <div className="ai-provider-row" key={key}>
            <div>
              <Text component="label" htmlFor={key} size="sm" fw={650}>{label}</Text>
              <Text id={`${key}-description`} size="sm" c="dimmed">{description}</Text>
            </div>
            <NativeSelect
              id={key}
              aria-describedby={`${key}-description`}
              data={options}
              value={key === 'default_engine' && settings.use_jev_browser === false ? 'direct' : settings[key] || defaultValue}
              onChange={(event) => onChange(key, event.currentTarget.value)}
            />
          </div>
        ))}
      </div>

      <details className="ai-provider-setup" onToggle={(event) => {
        if (event.currentTarget.open) setSetupOpened(true);
      }}>
        <summary>Provider setup <ChevronDown size={16} aria-hidden="true" /></summary>
        <Stack gap="md" pb="md">
          <Text size="sm" c="dimmed">Sign in to the selected CLI on the computer running Job Search. Leave executable paths blank for automatic detection.</Text>
          <div>
            <Title order={3} size="h5">Google Gemini CLI</Title>
            <Text size="sm" c="dimmed">Uses the <code>gemini</code> command for posting analysis, saved link checks and repost matching.</Text>
            <SimpleGrid cols={{ base: 1, sm: 2 }} mt="xs">
              <ProviderModelField label="Google Gemini model" options={modelOptions?.gemini} value={settings.gemini_analysis_model} allowDefault onChange={(value) => onChange('gemini_analysis_model', value)} />
              <TextInput label="Google Gemini executable path" placeholder="Auto-detect" value={settings.gemini_analysis_cli_path || ''} onChange={(event) => onChange('gemini_analysis_cli_path', event.currentTarget.value)} />
            </SimpleGrid>
          </div>
          <div>
            <Title order={3} size="h5">Gemini Antigravity</Title>
            <Text size="sm" c="dimmed">Uses the <code>agy</code> command for additional web discovery and application preparation.</Text>
            <SimpleGrid cols={{ base: 1, sm: 2 }} mt="xs">
              <ProviderModelField label="Antigravity model" options={modelOptions?.antigravity} value={settings.gemini_model} onChange={(value) => onChange('gemini_model', value)} />
              <TextInput label="Antigravity executable path" placeholder="Auto-detect" value={settings.gemini_cli_path || ''} onChange={(event) => onChange('gemini_cli_path', event.currentTarget.value)} />
              <NativeSelect
                label="Antigravity reasoning effort"
                data={[
                  { value: 'low', label: 'Low' },
                  { value: 'medium', label: 'Medium' },
                  { value: 'high', label: 'High' },
                ]}
                value={settings.gemini_effort || 'medium'}
                onChange={(event) => onChange('gemini_effort', event.currentTarget.value)}
              />
            </SimpleGrid>
          </div>
          <div>
            <Title order={3} size="h5">Codex CLI</Title>
            <Text size="sm" c="dimmed">These settings apply to every task that uses Codex.</Text>
            <SimpleGrid cols={{ base: 1, sm: 2 }} mt="xs">
              <ProviderModelField label="Codex model" options={modelOptions?.codex} value={settings.codex_model} onChange={(value) => onChange('codex_model', value)} />
              <TextInput label="Codex executable path" placeholder="Auto-detect" value={settings.codex_cli_path || ''} onChange={(event) => onChange('codex_cli_path', event.currentTarget.value)} />
            </SimpleGrid>
          </div>
          <div>
            <Title order={3} size="h5">OpenCode CLI</Title>
            <Text size="sm" c="dimmed">Connect a provider in OpenCode, then choose a model ID from <code>opencode models</code>. These settings apply to all five tasks.</Text>
            <SimpleGrid cols={{ base: 1, sm: 2 }} mt="xs">
              <TextInput label="OpenCode model ID" placeholder="Use CLI default" value={settings.opencode_model || ''} onChange={(event) => onChange('opencode_model', event.currentTarget.value)} />
              <TextInput label="OpenCode executable path" placeholder="Auto-detect" value={settings.opencode_cli_path || ''} onChange={(event) => onChange('opencode_cli_path', event.currentTarget.value)} />
            </SimpleGrid>
          </div>
          <div>
            <Title order={3} size="h5">JEV (Typesafe)</Title>
            <Text size="sm" c="dimmed">Set <code>TYPESAFE_API_KEY</code> in the environment that starts Job Search for posting analysis, saved link checks and repost matching.</Text>
            {Object.hasOwn(settings, 'jev_model') && (
              <SimpleGrid cols={{ base: 1, sm: 2 }} mt="xs">
                <ProviderModelField label="JEV model" options={modelOptions?.jev} value={settings.jev_model} onChange={(value) => onChange('jev_model', value)} />
              </SimpleGrid>
            )}
          </div>
          <div>
            <Title order={3} size="h5">Browser discovery</Title>
            <Text size="sm" c="dimmed">Codex and OpenCode use their selected model with Chrome DevTools. Antigravity uses JEV Browser MCP.</Text>
          </div>
        </Stack>
      </details>
    </section>
  );
}

function JsonEditor({ title, description, value, onChange, onApply }) {
  return (
    <Stack gap="xs">
      <Group justify="space-between" align="center" wrap="wrap">
        <div><Text size="sm" fw={700}>{title}</Text><Text size="xs" c="dimmed" mt={2}>{description}</Text></div>
        <Badge variant="light" color="gray">JSON</Badge>
      </Group>
      <Textarea
        aria-label={`${title} JSON`}

        minRows={14}
        autosize
        maxRows={34}
        value={value || ''}
        onChange={(event) => onChange(event.currentTarget.value)}
        ff="monospace"
        spellCheck={false}
      />
      <Group justify="flex-end"><Button size="xs" variant="default" onClick={onApply}>Apply JSON to form</Button></Group>
    </Stack>
  );
}

function stringify(value) {
  return JSON.stringify(value ?? {}, null, 2);
}

function labelFor(key) {
  return CONFIG_DOCS.find(([docKey]) => docKey === key)?.[1] || key.replaceAll('_', ' ');
}

function listText(value) {
  return Array.isArray(value) ? value.join('\n') : '';
}

function splitList(value) {
  return value.split(/\r?\n|,/).map((item) => item.trim()).filter(Boolean);
}

function ResumeDropzone({ resumePath, onPathChange }) {
  const [resumeInfo, setResumeInfo] = useState(null);
  const [initialLoading, setInitialLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [copyingLocal, setCopyingLocal] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [isDragging, setIsDragging] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');
  const [manualInputPath, setManualInputPath] = useState(resumePath || '');
  const [showCustomPath, setShowCustomPath] = useState(Boolean(resumePath && !resumePath.startsWith('workspace/resumes/')));
  const inputRef = useRef(null);
  const dragCounterRef = useRef(0);
  const { run, cancel } = useQueryRequest();
  const { mutate } = useRequestMutation();

  // Prevent browser from navigating to the PDF if dropped outside the dropzone
  useEffect(() => {
    const handleDragOver = (e) => e.preventDefault();
    const handleDrop = (e) => e.preventDefault();
    window.addEventListener('dragover', handleDragOver);
    window.addEventListener('drop', handleDrop);
    return () => {
      window.removeEventListener('dragover', handleDragOver);
      window.removeEventListener('drop', handleDrop);
    };
  }, []);

  useEffect(() => {
    void run('Could not load resume', { url: '/api/candidate/resume' }, {
      strictJson: true, ignoreHttpError: true, startLoading: false, setLoading: setInitialLoading,
      onSuccess: (data) => {
        if (!data) return;
        setResumeInfo(data);
        if (data.exists && !resumePath) {
          onPathChange(data.path);
        }
      },
    });
    return cancel;
  }, [resumePath, onPathChange, run, cancel]);

  const handleUploadFile = async (file) => {
    if (!file) return;
    if (!file.name.toLowerCase().endsWith('.pdf') && file.type !== 'application/pdf') {
      setError('Please upload a valid PDF file (.pdf).');
      return;
    }
    setError('');
    setSuccess('');
    try {
      await mutate('Failed to upload and copy resume file.', `/api/candidate/resume?filename=${encodeURIComponent(file.name)}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/pdf' },
        body: file,
      }, {
        strictJson: true, rawDetail: true, setBusy: setUploading, setError,
        onSuccess: (data) => {
          setResumeInfo(data);
          onPathChange(data.path || 'workspace/resumes/Resume.pdf');
          setManualInputPath(data.path || '');
          setSuccess(`Copied "${file.name}" into application folder (${data.path}, ${data.size_formatted}). Ready for autofill.`);
        },
      });
    } finally {
      if (inputRef.current) inputRef.current.value = '';
    }
  };

  const handleCopyFromLocalPath = async () => {
    if (!manualInputPath || !manualInputPath.trim()) {
      setError('Please enter a valid file path first.');
      return;
    }
    setError('');
    setSuccess('');
    await mutate('Failed to copy file into application folder.', '/api/candidate/resume/copy-local', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ source_path: manualInputPath.trim() }),
    }, {
      strictJson: true, rawDetail: true, setBusy: setCopyingLocal, setError,
      onSuccess: (data) => {
        setResumeInfo(data);
        onPathChange(data.path);
        setManualInputPath(data.path);
        setSuccess(`Copied "${data.filename}" to application folder (${data.path}).`);
      },
    });
  };

  const handleDelete = async () => {
    if (!window.confirm('Are you sure you want to remove the local resume file?')) return;
    setError('');
    setSuccess('');
    await mutate('Failed to remove resume.', '/api/candidate/resume', { method: 'DELETE' }, {
      strictJson: true, rawDetail: true, skipSuccessBody: true, setBusy: setDeleting, setError, onSuccess: () => {
        setResumeInfo({ exists: false, filename: null, path: null, size_bytes: 0 });
        onPathChange('');
        setManualInputPath('');
        setSuccess('Resume removed from application folder.');
      },
    });
  };

  const hasResume = resumeInfo?.exists || Boolean(resumePath);

  return (
    <Stack gap="xs" className="settings-resume">
      {error && <Alert color="red" size="xs" icon={<AlertCircle size={14} />} withCloseButton onClose={() => setError('')}>{error}</Alert>}
      {success && <Alert color="blue" size="xs" icon={<Check size={14} />} withCloseButton onClose={() => setSuccess('')}>{success}</Alert>}

      <input
        ref={inputRef}
        type="file"
        accept=".pdf,application/pdf"
        hidden
        onChange={(e) => {
          if (e.target.files && e.target.files[0]) {
            handleUploadFile(e.target.files[0]);
          }
        }}
      />

      <Paper
        onDragEnter={(e) => {
          e.preventDefault();
          dragCounterRef.current += 1;
          setIsDragging(true);
        }}
        onDragOver={(e) => {
          e.preventDefault();
          setIsDragging(true);
        }}
        onDragLeave={(e) => {
          e.preventDefault();
          dragCounterRef.current -= 1;
          if (dragCounterRef.current <= 0) {
            setIsDragging(false);
            dragCounterRef.current = 0;
          }
        }}
        onDrop={(e) => {
          e.preventDefault();
          dragCounterRef.current = 0;
          setIsDragging(false);
          if (e.dataTransfer.files && e.dataTransfer.files[0]) {
            handleUploadFile(e.dataTransfer.files[0]);
          }
        }}
        withBorder p="md" className="settings-resume-dropzone" data-dragging={isDragging} bg={isDragging ? 'var(--mantine-primary-color-light)' : undefined}
        onClick={(e) => {
          if (!hasResume && e.target.tagName !== 'BUTTON' && e.target.tagName !== 'A') {
            inputRef.current?.click();
          }
        }}
      >
        {initialLoading ? (
          <Group justify="center" py="xs" gap="sm">
            <Loader size="xs" />
            <Text size="xs" c="dimmed">Checking local resume…</Text>
          </Group>
        ) : uploading ? (
          <Group justify="center" py="xs" gap="sm">
            <Loader size="sm" />
            <Text size="sm">Copying resume…</Text>
          </Group>
        ) : isDragging ? (
          <Stack align="center" gap={4} py="xs">
            <UploadCloud size={34} color="var(--mantine-color-blue-6)" />
            <Text size="sm" fw={700} c="blue">
              Drop the PDF to copy it into your workspace
            </Text>
          </Stack>
        ) : hasResume ? (
          <Group justify="space-between" wrap="wrap" gap="md">
            <Group gap="sm" wrap="nowrap">
              <ThemeIcon size="lg" color="red" variant="light"><FileText size={22} /></ThemeIcon>
              <div>
                <Group gap="xs">
                  <Text fw={650} size="sm">{resumeInfo?.filename || 'Resume.pdf'}</Text>
                  {resumeInfo?.size_formatted && (
                    <Badge variant="subtle" size="xs" color="gray">{resumeInfo.size_formatted}</Badge>
                  )}
                  <Badge variant="outline" size="xs" color="blue">Saved locally in app</Badge>
                </Group>
                <Text size="xs" c="dimmed">
                  App folder path: <code>{resumeInfo?.path || resumePath || 'workspace/resumes/Resume.pdf'}</code>
                  {resumeInfo?.updated_at && ` • Updated ${new Date(resumeInfo.updated_at).toLocaleDateString()}`}
                </Text>
              </div>
            </Group>

            <Group gap="xs">
              <Button
                size="xs"
                variant="light"
                color="blue"
                component="a"
                href="/api/candidate/resume/download"
                target="_blank"
                rel="noopener noreferrer"
                leftSection={<Download size={14} />}
              >
                Download / Preview
              </Button>
              <Button
                size="xs"
                variant="default"
                onClick={() => inputRef.current?.click()}
                leftSection={<FileUp size={14} />}
              >
                Replace
              </Button>
              <Button
                size="xs"
                variant="subtle"
                color="red"
                onClick={handleDelete}
                loading={deleting}
                leftSection={<Trash2 size={14} />}
              >
                Remove
              </Button>
            </Group>
          </Group>
        ) : (
          <Stack align="center" gap={6} py="xs">
            <UploadCloud size={32} color="var(--mantine-color-blue-6)" />
            <Text size="sm" fw={600}>
              Drop a resume PDF here or <Anchor component="button" type="button" onClick={(event) => { event.stopPropagation(); inputRef.current?.click(); }}>browse</Anchor>
            </Text>
            <Text size="xs" c="dimmed">
              Files are copied to <code>workspace/resumes/</code>.
            </Text>
          </Stack>
        )}
      </Paper>

      <Group justify="space-between" align="center" mt={2}>
        <Button variant="subtle" size="xs"
          onClick={() => setShowCustomPath(!showCustomPath)}
        >
          {showCustomPath ? '▾ Hide manual file path import' : '▸ Or copy from external folder path (e.g. Downloads)'}
        </Button>
      </Group>

      {showCustomPath && (
        <Group align="flex-end" gap="xs">
          <TextInput
            flex={1}
            size="xs"
            label="External or custom resume path"
            placeholder="Absolute path to your resume PDF"
            value={manualInputPath}
            onChange={(e) => {
              setManualInputPath(e.currentTarget.value);
              onPathChange(e.currentTarget.value);
            }}
            description="Enter a file path from Downloads or another directory."
          />
          <Button
            size="xs"
            variant="light"
            color="blue"
            onClick={handleCopyFromLocalPath}
            loading={copyingLocal}
            leftSection={<FileUp size={14} />}
          >
            Copy to App Folder
          </Button>
        </Group>
      )}
    </Stack>
  );
}
