import { useId, useState } from 'react';
import { ChevronDown } from 'lucide-react';
import SignalDiagram from './SignalDiagram';

const focusPoints = [.20, .51, .82];

export default function SearchWorkflowGuide({ market, browserDiscovery, dryRun, compact }) {
  const [step, setStep] = useState(0);
  const id = useId();
  const [expanded, setExpanded] = useState(false);
  const location = market?.replace(/^(United (?:Kingdom|States|Arab Emirates)|Netherlands)$/, 'the $1');
  const sources = market === 'Global Remote'
    ? 'Search employer listings for remote roles worldwide.'
    : `Search employer listings${location ? ' in ' + location : ''}.`;
  const stages = [
    { label: 'Sources', text: sources + (browserDiscovery ? ' Additional web discovery is on.' : '') },
    { label: 'Checks', text: 'Check the posting for location, relevant experience, sponsorship evidence, and a working job link.' },
    { label: 'Results', text: dryRun ? 'Preview eligible roles and postings that need review. This search will save nothing.' : 'Save eligible roles and flag postings that need review. Reopen the results in History.' },
  ];
  return <aside className="find-workflow-guide" aria-labelledby={id + '-title'}>
    <div className="find-guide-head"><h2 id={id + '-title'}>{compact ?
      <button type="button" className="find-guide-toggle" aria-expanded={expanded} aria-controls={id + '-body'}
        onClick={() => setExpanded(value => !value)}>
          Search workflow
          {!expanded && <SignalDiagram position={focusPoints[step]} className="find-guide-mini-signal" paused />}
          <ChevronDown size={17} aria-hidden="true" /></button>
      : 'Search workflow'}</h2></div>
    <div id={id + '-body'} hidden={compact && !expanded}>
    {(!compact || expanded) && <div className="find-guide-figure">
      <SignalDiagram position={focusPoints[step]} className="find-signal-trace" />
    </div>}
    <div className="find-guide-controls">
      <div className="find-guide-steps" role="group" aria-label="Explore the search workflow">
        {stages.map((stage, index) => <button key={stage.label} type="button"
          aria-pressed={step === index} aria-controls={id + '-detail'} onClick={() => setStep(index)}>
          <span className="find-guide-node" aria-hidden="true" />{stage.label}
        </button>)}
      </div>
      <p id={id + '-detail'} aria-live="polite" aria-atomic="true">
        <span key={step}>{stages[step].text}</span>
      </p>
    </div>
    </div>
  </aside>;
}
