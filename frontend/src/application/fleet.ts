import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { useAuth } from './auth'
import type { MechanicApi } from './ports'

export function useFleet(api: MechanicApi, engineModel?: string, enabled = true) {
  const { user } = useAuth()
  return useQuery({
    queryKey: ['fleet', user?.login, engineModel],
    queryFn: ({ signal }) => api.getFleet(engineModel, signal),
    enabled,
    retry: false,
    networkMode: 'always',
  })
}

const auditPageSize = 20

export function useAudit(api: MechanicApi, vehicleId: string) {
  const { user } = useAuth()
  return useInfiniteQuery({
    queryKey: ['audit', user?.login, vehicleId],
    initialPageParam: 0,
    queryFn: ({ signal, pageParam }) => api.listAudit({
      vehicle_id: vehicleId, event: 'agent_turn', offset: pageParam, limit: auditPageSize,
    }, signal),
    getNextPageParam: (page, _pages, offset) => page.length === auditPageSize ? offset + auditPageSize : undefined,
    retry: false,
    networkMode: 'always',
  })
}
