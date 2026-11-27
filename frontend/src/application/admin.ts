import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import type { AdminFilters, AdminPeriod, SignalState } from '../domain/admin'
import type { AdminApi } from './ports'

export const adminPageSize = 30

export function useAdminSignals(api: AdminApi, state: SignalState, offset: number) {
  return useQuery({
    queryKey: ['admin', 'signals', state, offset],
    queryFn: ({ signal }) => api.listAdminSignals(state, offset, adminPageSize, signal),
  })
}

export function useResolveAdminSignal(api: AdminApi) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ id, note }: { id: string; note?: string }) => api.resolveAdminSignal(id, note),
    onSuccess: () => client.invalidateQueries({ queryKey: ['admin', 'signals'] }),
  })
}

export function useAdminRequests(api: AdminApi, filters: AdminFilters) {
  return useQuery({
    queryKey: ['admin', 'requests', filters],
    queryFn: ({ signal }) => api.listAdminRequests(filters, signal),
  })
}

export function useAdminRequest(api: AdminApi, id: string) {
  return useQuery({
    queryKey: ['admin', 'request', id],
    queryFn: ({ signal }) => api.getAdminRequest(id, signal),
  })
}

export function useAdminSummary(api: AdminApi, period: AdminPeriod) {
  return useQuery({
    queryKey: ['admin', 'summary', period],
    queryFn: ({ signal }) => api.getAdminSummary(period, signal),
  })
}
