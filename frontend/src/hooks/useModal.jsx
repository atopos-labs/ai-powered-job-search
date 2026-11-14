import { useCallback, useEffect, useState } from 'react';
import { Modal } from '@mantine/core';
import { useCallbackRef, useDebouncedValue, useLocalStorage } from '@mantine/hooks';
import AppFeedback from '../components/AppFeedback';

/** Debounced localStorage draft with the same 7-day TTL as draftStorage.js. */
const DRAFT_TTL_MS = 7 * 24 * 60 * 60 * 1000;

export function useDraft(key, value, { enabled = true, delay = 500 } = {}) {
  const [stored, setStored, clearStored] = useLocalStorage({
    key,
    defaultValue: null,
    getInitialValueInEffect: true,
  });
  const [debounced] = useDebouncedValue(value, delay);
  const [restored, setRestored] = useState(false);

  useEffect(() => {
    if (!enabled || debounced == null) return;
    const payload = { data: debounced, timestamp: Date.now() };
    try {
      setStored(payload);
    } catch {
      // best-effort, same as before
    }
  }, [enabled, debounced, setStored]);

  // Autosaving must not change the callback and restart a caller's load effect.
  const load = useCallbackRef(() => {
    try {
      if (!stored || typeof stored !== 'object') return null;
      if (Date.now() - (stored.timestamp || 0) > DRAFT_TTL_MS) {
        clearStored();
        return null;
      }
      setRestored(true);
      return stored;
    } catch {
      return null;
    }
  });

  const clear = useCallback(() => {
    clearStored();
    setRestored(false);
  }, [clearStored]);

  return { load, clear, restored, savedAt: stored?.timestamp ?? null };
}

export function ModalError({ error, title = 'Request failed', children }) {
  if (!error) return null;
  return <AppFeedback tone="error" title={title}>{children ?? error}</AppFeedback>;
}

/** Thin pass-through so modals share one import; props unchanged. */
export function AppModal({ children, ...props }) {
  return <Modal {...props}>{children}</Modal>;
}
