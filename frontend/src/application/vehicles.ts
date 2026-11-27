import { useQuery } from '@tanstack/react-query'
import { useAuth } from './auth'
import type { MechanicApi } from './ports'

export function useVehicles(api: MechanicApi) {
  const { user } = useAuth()
  return useQuery({
    queryKey: ['vehicles', user?.login],
    queryFn: ({ signal }) => api.listVehicles(signal),
    retry: false,
    networkMode: 'always',
  })
}

export function useVehicle(api: MechanicApi, vehicleId: string) {
  const { user } = useAuth()
  return useQuery({
    queryKey: ['vehicles', user?.login, vehicleId],
    queryFn: ({ signal }) => api.getVehicle(vehicleId, signal),
    retry: false,
    networkMode: 'always',
  })
}

export function useVehicleHistory(api: MechanicApi, vehicleId: string, enabled = true) {
  const { user } = useAuth()
  return useQuery({
    queryKey: ['vehicle-history', user?.login, vehicleId],
    queryFn: ({ signal }) => api.getVehicleHistory(vehicleId, signal),
    enabled,
    retry: false,
    networkMode: 'always',
  })
}

export function useVehicleResume(api: MechanicApi, vehicleId: string, enabled = true) {
  const { user } = useAuth()
  return useQuery({
    queryKey: ['vehicle-resume', vehicleId, user?.login],
    queryFn: ({ signal }) => api.getVehicleResume(vehicleId, signal),
    enabled,
    retry: false,
    networkMode: 'always',
  })
}
