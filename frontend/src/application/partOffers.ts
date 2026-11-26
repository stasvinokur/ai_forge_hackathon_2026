import { useQuery } from '@tanstack/react-query'
import { useAuth } from './auth'
import { pricesUnavailableMessage } from './costs'
import { ApiError } from './ports'
import type { MechanicApi } from './ports'

export function usePartOffers(api: MechanicApi, designation: string, enabled: boolean) {
  const { user } = useAuth()
  return useQuery({
    queryKey: ['part-offers', user?.login, designation],
    queryFn: ({ signal }) => api.getPartOffers(designation, signal),
    enabled,
    retry: false,
    networkMode: 'always',
    refetchOnWindowFocus: false,
  })
}

export function partOffersError(error: Error): string {
  if (error instanceof ApiError && error.status === 422) return 'Обозначение не найдено в руководствах.'
  return pricesUnavailableMessage(error) ?? 'Не удалось загрузить предложения. Повторите поиск.'
}

export function acceptPartOfferError(error: Error): string {
  if (error instanceof ApiError) {
    if (error.status === 403) return 'Сохранять цену парка может только главный механик.'
    if (error.status === 422) return 'Предложение больше недоступно для сохранения. Повторите поиск.'
  }
  return pricesUnavailableMessage(error) ?? 'Не удалось сохранить цену парка. Попробуйте ещё раз.'
}
