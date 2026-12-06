import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { requestJson } from '../utils/apiRequest';
import { apiQueryKey } from '../api/queryClient';

/** Declarative GET data. Refresh invalidates exactly the resource previously refetched. */
export function useResourceQuery(label, url, { enabled = true, initialOnlyLoading = false,
  retainPrevious = true, queryFn, refetchInterval, ...responseOptions } = {}) {
  const client = useQueryClient();
  const options = { queryKey: apiQueryKey(url), enabled, refetchInterval,
    queryFn: queryFn || (({ signal }) => requestJson(typeof label === 'function' ? label : (status) => `${label} (${status})`,
      { url, options: { signal } }, responseOptions)),
    placeholderData: retainPrevious ? keepPreviousData : undefined,
  };
  const query = useQuery(options);
  const optionsRef = useRef(options);
  useEffect(() => { optionsRef.current = options; });
  const refresh = useCallback(async () => {
    await client.invalidateQueries({ queryKey: apiQueryKey(url), exact: true, refetchType: 'none' });
    try { return await client.fetchQuery(optionsRef.current); } catch { return null; }
  }, [client, url]);
  return { ...query, refresh, error: query.isFetching ? '' : query.error?.message || '',
    loading: enabled && (initialOnlyLoading ? query.isLoading : query.isFetching) };
}

/** Imperative queries for detail hydration and workflows with per-request callbacks. */
export function useQueryRequest() {
  const client = useQueryClient();
  const scope = useId();
  const controllerRef = useRef(null);
  const { mutateAsync } = useMutation({ mutationFn: (operation) => operation() });
  const cancel = useCallback(() => {
    controllerRef.current?.abort();
    controllerRef.current = null;
    void client.cancelQueries({ queryKey: ['request', scope] });
  }, [client, scope]);
  useEffect(() => cancel, [cancel]);
  const run = useCallback(async (label, fn, { onSuccess, onError, setLoading, setError,
    startLoading = true, request, ...responseOptions } = {}) => {
    cancel();
    const controller = new AbortController();
    controllerRef.current = controller;
    if (startLoading) setLoading?.(true);
    setError?.('');
    const operation = () => request ? request(controller.signal) : requestJson(
      typeof label === 'function' ? label : (status) => `${label} (${status})`,
      { ...fn, options: { ...fn.options, signal: controller.signal } }, responseOptions);
    try {
      const data = fn?.options?.method && fn.options.method !== 'GET'
        ? await mutateAsync(operation)
        : await client.fetchQuery({ queryKey: ['request', scope, fn?.url || 'aggregate'], queryFn: operation, staleTime: 0 });
      if (controller.signal.aborted) return null;
      onSuccess?.(data);
      return data;
    } catch (error) {
      if (controller.signal.aborted || error?.name === 'AbortError') return null;
      setError?.(error?.message || (typeof label === 'function' ? label() : label));
      onError?.(error);
      return null;
    } finally {
      if (controllerRef.current === controller) { controllerRef.current = null; setLoading?.(false); }
    }
  }, [client, scope, cancel, mutateAsync]);
  return { run, cancel };
}

/** Mutations retain existing caller busy/error overrides and rollback contracts. */
export function useRequestMutation() {
  const [error, setError] = useState('');
  const { mutateAsync, isPending } = useMutation({ mutationFn: ({ label, url, options, request, responseOptions }) =>
    request ? request() : requestJson(label, { url, options }, responseOptions) });
  const mutate = useCallback(async (label, url, options, { onSuccess, setBusy, setError: overrideError,
    throwOnError = false, request, ...responseOptions } = {}) => {
    const setE = overrideError || setError;
    setBusy?.(true); setE('');
    try {
      const data = await mutateAsync({ label, url, options, request, responseOptions });
      onSuccess?.(data);
      return data;
    } catch (failure) {
      if (throwOnError) throw failure;
      setE(failure?.message || (typeof label === 'function' ? label() : label));
      return null;
    } finally { setBusy?.(false); }
  }, [mutateAsync]);
  return { mutate, busy: isPending, error, setError };
}
