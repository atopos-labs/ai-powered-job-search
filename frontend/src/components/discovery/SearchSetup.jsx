import { useId, useRef, useState } from 'react';
import { Menu, Select, Switch, Textarea } from '@mantine/core';
import { ArrowRight, ChevronDown, CircleHelp, Compass, ListPlus, MapPin, Search, SlidersHorizontal } from 'lucide-react';
import { browserDiscoveryOptions, postingAnalysisOptions } from '../../utils/discoveryPresentation';
import './search-setup.css';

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

function appendGuidance(current, text) {
  const existing = current.trim();
  if (existing.includes(text)) return current;
  return existing ? `${existing}\n${text}` : text;
}

const levels = [
  { value: 'ALL', label: 'All levels', experience: 'No minimum or maximum years of experience.' },
  { value: 'SDE_I', label: 'Entry level', experience: 'Under 2 years of experience.', evidence: 'Junior, graduate, entry-level, or Engineer I titles.' },
  { value: 'SDE_II', label: 'Mid-level', experience: '2 to under 5 years of experience.', evidence: 'Engineer II, intermediate, or mid-level titles.' },
  {
    value: 'SENIOR', label: 'Senior engineer', experience: '5 to under 8 years of experience.',
    evidence: 'An explicit senior title, an employer-defined equivalent, or clear senior scope on a neutral title. Senior scope combines independent technical design, delivery ownership, and guiding other engineers.',
  },
  { value: 'STAFF', label: 'Lead or staff', experience: '8 to under 12 years of experience.', evidence: 'Lead or Staff Engineer titles.' },
  { value: 'PRINCIPAL', label: 'Principal', experience: '12 or more years of experience.', evidence: 'Principal or Distinguished Engineer titles.' },
];

const selectClasses = { option: 'search-setup__choice' };

function withSavedChoice(choices, savedValue) {
  const label = choices.find(choice => choice.value === savedValue)?.label || savedValue;
  return [{ value: 'settings', label: label ? `Use Settings (${label})` : 'Use Settings' }, ...choices];
}

export default function SearchSetup({ countries, options, onChange, isRunning, demo, onLaunch, onBrowseHistory }) {
  const { country, engineOverride, analysisOverride, savedBrowserEngine, savedAnalysisEngine, guidance, level, dryRun, auditDrops } = options;
  const id = useId();
  const countryRef = useRef(null);
  const levelRef = useRef(null);
  const [validate, setValidate] = useState(false);
  const selectedLevel = levels.find(item => item.value === level);
  const validCountry = countries.some(item => item.code === country);
  const discovery = engineOverride || savedBrowserEngine;
  const discoveryLabel = browserDiscoveryOptions.find(item => item.value === discovery)?.label;
  const addPreset = (text, market) => onChange(current => ({
    ...(market && { country: market }), guidance: appendGuidance(current.guidance || '', text),
  }));

  const handleSubmit = event => {
    event.preventDefault();
    if (demo || isRunning) return;
    if (!validCountry || !selectedLevel) {
      setValidate(true);
      const invalidField = validCountry ? levelRef : countryRef;
      requestAnimationFrame(() => invalidField.current?.focus());
      return;
    }
    setValidate(false);
    onLaunch();
  };

  return <form className="search-setup" aria-labelledby={`${id}-heading`} onSubmit={handleSubmit}>
    <div className="search-setup__main">
      <h2 id={`${id}-heading`}>Search criteria</h2>
      <div className="search-setup__fields">
        <div className="search-setup__field">
          <Select ref={countryRef} classNames={selectClasses} label="Country or market" data={countries.map(item => ({ value: item.code, label: item.name }))}
            placeholder="Choose a market" nothingFoundMessage="No markets found" value={country} searchable allowDeselect={false}
            error={validate && !validCountry ? 'Choose a market to continue.' : undefined}
            leftSection={<MapPin size={17} aria-hidden="true" />} onChange={value => value && onChange({ country: value })} />
        </div>
        <div className="search-setup__field">
          <Select ref={levelRef} classNames={selectClasses} label="Seniority" data={levels} value={level} allowDeselect={false}
            placeholder="Choose a level" description={selectedLevel?.experience}
            error={validate && !selectedLevel ? 'Choose a level to continue.' : undefined}
            inputWrapperOrder={['label', 'input', 'description', 'error']}
            onChange={value => value && onChange({ level: value })} />
        </div>
      </div>
      <details className="search-setup__guide">
        <summary>
          <CircleHelp size={15} aria-hidden="true" />
          Seniority guide
          <ChevronDown className="search-setup__chevron" size={14} aria-hidden="true" />
        </summary>
        <p>The minimum required years in the posting set the level. When years are missing, the search uses the title or role scope.</p>
        <dl>{levels.map(item => <div key={item.value}>
          <dt>{item.label}</dt>
          <dd>{item.experience} {item.evidence}</dd>
        </div>)}</dl>
      </details>

      <div className="search-setup__launch">
        {demo ? <>
          {onBrowseHistory && <button type="button" className="search-setup__button" onClick={onBrowseHistory}>
            Browse demo history <ArrowRight size={17} aria-hidden="true" />
          </button>}
          <p>This demo uses fictional data. Live search is off.</p>
        </> : isRunning ? <p>Your search is running. These options apply to your next search.</p> : <>
          <button type="submit" className="search-setup__button">
            <Search size={18} aria-hidden="true" />
            Search jobs
          </button>
          {dryRun && <p>Dry run. Results won’t be saved.</p>}
        </>}
      </div>
    </div>

    <div className="search-setup__options">
      <details className="search-setup__disclosure">
        <summary>
          <ListPlus size={18} aria-hidden="true" />
          <span>Additional guidance</span>
          {guidance?.trim() && <small className="search-setup__summary" data-active>Added</small>}
          <ChevronDown className="search-setup__chevron" size={16} aria-hidden="true" />
        </summary>
        <div className="search-setup__body">
          <div className="search-setup__guidance">
            <label htmlFor={`${id}-guidance`}>What should this search prioritize?</label>
            <Menu position="bottom-end" withinPortal classNames={{ item: 'search-setup__choice' }}>
              <Menu.Target><button type="button" className="search-setup__preset">Add a preset</button></Menu.Target>
              <Menu.Dropdown>
                <Menu.Label>Search guidance</Menu.Label>
                {GUIDANCE_PRESETS.map(item => <Menu.Item key={item.label} onClick={() => addPreset(item.text)}>{item.label}</Menu.Item>)}
                <Menu.Divider />
                <Menu.Label>Market guidance</Menu.Label>
                {MARKET_GUIDANCE_PRESETS.map(item => <Menu.Item key={item.country} onClick={() => addPreset(item.text, item.country)}>{item.label}</Menu.Item>)}
              </Menu.Dropdown>
            </Menu>
          </div>
          <Textarea id={`${id}-guidance`} placeholder="e.g. Remote platform engineering roles with explicit visa sponsorship"
            minRows={3} maxRows={6} autosize value={guidance} onChange={event => onChange({ guidance: event.currentTarget.value })} />
        </div>
      </details>

      <details className="search-setup__disclosure">
        <summary>
          <Compass size={18} aria-hidden="true" />
          <span>Search method</span>
          <small className="search-setup__summary">{discovery === 'direct' || !discoveryLabel ? 'Employer listings' : `Employer listings + ${discoveryLabel}`}</small>
          <ChevronDown className="search-setup__chevron" size={16} aria-hidden="true" />
        </summary>
        <div className="search-setup__body search-setup__providers">
          <Select classNames={selectClasses} label="Additional discovery" description="Look beyond employer listings for this search."
            value={engineOverride || 'settings'} data={withSavedChoice(browserDiscoveryOptions, savedBrowserEngine)} allowDeselect={false} disabled={isRunning}
            onChange={value => value && onChange({ engineOverride: value === 'settings' ? null : value })} />
          <Select classNames={selectClasses} label="Posting analysis" description="Choose which provider analyzes listings for this search."
            value={analysisOverride || 'settings'} data={withSavedChoice(postingAnalysisOptions, savedAnalysisEngine)} allowDeselect={false} disabled={isRunning}
            onChange={value => value && onChange({ analysisOverride: value === 'settings' ? null : value })} />
        </div>
      </details>

      <details className="search-setup__disclosure">
        <summary>
          <SlidersHorizontal size={18} aria-hidden="true" />
          <span>Advanced options</span>
          {(dryRun || auditDrops) && <small className="search-setup__summary" data-active>
            {[dryRun && 'Dry run', auditDrops && 'Role audit'].filter(Boolean).join(', ')}
          </small>}
          <ChevronDown className="search-setup__chevron" size={16} aria-hidden="true" />
        </summary>
        <div className="search-setup__body search-setup__switches">
          <Switch aria-label="Role-by-role audit" label="Role-by-role audit" description="Record why each role was kept or skipped."
            checked={auditDrops} onChange={event => onChange({ auditDrops: event.currentTarget.checked })} />
          <Switch aria-label="Dry run" label="Dry run" description="Preview the search without saving results."
            checked={dryRun} onChange={event => onChange({ dryRun: event.currentTarget.checked })} />
        </div>
      </details>
    </div>

  </form>;
}
