export default function IntakeSteps({ source, review, reviewing }) {
  return (
    <ol className="intake-steps" aria-label="Import progress">
      {[source, review].map((label, index) => (
        <li key={label} aria-current={index === Number(reviewing) ? 'step' : undefined}>
          <span>{index + 1}</span>{label}
        </li>
      ))}
    </ol>
  );
}
