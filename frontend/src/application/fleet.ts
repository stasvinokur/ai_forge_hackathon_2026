import { useQuery } from '@tanstack/react-query'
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

export function useAudit(api: MechanicApi) {
  const { user } = useAuth()
  return useQuery({
    queryKey: ['audit', user?.login],
    queryFn: ({ signal }) => api.listAudit(signal),
    retry: false,
    networkMode: 'always',
  })
}
