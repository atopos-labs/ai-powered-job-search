import { QueryClient } from '@tanstack/react-query';

export function createQueryClient() {
  return new QueryClient({ defaultOptions: {
    queries: { staleTime: 0, gcTime: 5 * 60 * 1000, retry: false, networkMode: 'always',
      refetchOnWindowFocus: false, refetchOnReconnect: false },
    mutations: { retry: false, networkMode: 'always' },
  } });
}

export const queryClient = createQueryClient();
export const apiQueryKey = (url) => ['api', url];
