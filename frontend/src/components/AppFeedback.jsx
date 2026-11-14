import { Alert } from '@mantine/core';

const TONE_COLORS = {
  error: 'red',
  warning: 'yellow',
  success: 'blue',
  info: 'blue',
};

export default function AppFeedback({ tone = 'info', title, children, className, role, ...props }) {
  const urgent = tone === 'error';
  return (
    <Alert
      className={className}
      color={TONE_COLORS[tone] || TONE_COLORS.info}
      variant="light"
      title={title}
      role={role || (urgent ? 'alert' : 'status')}
      aria-live={props['aria-live'] || (urgent ? 'assertive' : 'polite')}
      {...props}
    >
      {children}
    </Alert>
  );
}
