import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useAuth } from './auth'
import { ApiError } from './ports'
import type { FleetPriceInput, MechanicApi, PartOfferAcceptance } from './ports'

export function pricesUnavailableMessage(error: Error): string | undefined {
  const message = 'Цены ЕИС недоступны'
  if (error instanceof ApiError && error.status === 503 && error.message === message) return message
}

export function useCosts(api: MechanicApi) {
  const { user } = useAuth()
  return useQuery({
    queryKey: ['costs', user?.login],
    queryFn: ({ signal }) => api.getCosts(signal),
    retry: false,
    networkMode: 'always',
  })
}

type PriceChange = { designation: string; price?: FleetPriceInput }

export function useFleetPriceChange(api: MechanicApi) {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ designation, price }: PriceChange) => price
      ? api.setFleetPrice(designation, price)
      : api.deleteFleetPrice(designation),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['costs', user?.login] }),
    networkMode: 'always',
  })
}

export function useAcceptPartOffer(api: MechanicApi, designation: string) {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (offer: PartOfferAcceptance) => api.acceptPartOffer(designation, offer),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['costs', user?.login] }),
    networkMode: 'always',
  })
}

export function useNmckCsv(api: MechanicApi) {
  return useMutation({
    mutationFn: () => api.getNmckCsv(),
    networkMode: 'always',
  })
}
