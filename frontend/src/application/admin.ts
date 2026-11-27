import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import type { AdminFilters, AdminPeriod, SignalState } from '../domain/admin'
import { adminQueryKey, useAuth } from './auth'
import { ApiError } from './ports'
import type { AdminApi } from './ports'

export const adminPageSize = 30

const signalQueryKey = [...adminQueryKey, 'signals'] as const
const liveListOptions = { refetchInterval: 15_000, refetchOnWindowFocus: true } as const

function useAdminCall() {
  const { denyAdminAccess } = useAuth()
  return async function call<T>(request: Promise<T>, signal?: AbortSignal): Promise<T> {
    try {
      return await request
    } catch (error) {
      if (error instanceof ApiError && error.status === 403 && !signal?.aborted) denyAdminAccess()
      throw error
    }
  }
}

export function useAdminSignals(api: AdminApi, state: SignalState, offset: number) {
  const call = useAdminCall()
  return useQuery({
    queryKey: [...signalQueryKey, state, offset],
    queryFn: ({ signal }) => call(api.listAdminSignals(state, offset, adminPageSize, signal), signal),
    ...liveListOptions,
  })
}

export function useResolveAdminSignal(api: AdminApi) {
  const client = useQueryClient()
  const call = useAdminCall()
  return useMutation({
    mutationKey: [...adminQueryKey, 'resolve'],
    mutationFn: ({ id, note }: { id: string; note?: string }) => call(api.resolveAdminSignal(id, note)),
    onSuccess: () => client.invalidateQueries({ queryKey: signalQueryKey }),
  })
}

export function useAdminRequests(api: AdminApi, filters: AdminFilters) {
  const call = useAdminCall()
  return useQuery({
    queryKey: [...adminQueryKey, 'requests', filters],
    queryFn: ({ signal }) => call(api.listAdminRequests(filters, signal), signal),
    ...liveListOptions,
  })
}

export function useAdminRequest(api: AdminApi, id: string) {
  const call = useAdminCall()
  return useQuery({
    queryKey: [...adminQueryKey, 'request', id],
    queryFn: ({ signal }) => call(api.getAdminRequest(id, signal), signal),
  })
}

export function useAdminSummary(api: AdminApi, period: AdminPeriod) {
  const call = useAdminCall()
  return useQuery({
    queryKey: [...adminQueryKey, 'summary', period],
    queryFn: ({ signal }) => call(api.getAdminSummary(period, signal), signal),
  })
}
