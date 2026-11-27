import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useRef, useState } from 'react'
import { canEditTicketParts, canSendTicket, selectedPartDesignations, toggleTicketPart } from '../domain/ticket'
import type { TicketDraft, TicketReceipt, Urgency } from '../domain/ticket'
import { useAuth } from './auth'
import { ApiError } from './ports'
import type { DraftUpdate, MechanicApi } from './ports'

export interface TicketReview {
  draft: TicketDraft
  pending?: 'urgency' | 'parts' | 'confirm' | 'status'
  message?: string
  urgencySaved?: boolean
}

export type SessionTicket = ReturnType<typeof useVehicleTickets>['session']

function useTicketHistory(api: MechanicApi, vehicleId: string) {
  const { user } = useAuth()
  return useQuery({
    queryKey: ['tickets', user?.login, vehicleId],
    queryFn: ({ signal }) => api.listTickets(vehicleId, signal),
    retry: false,
    networkMode: 'always',
  })
}

export function useVehicleTickets(api: MechanicApi, vehicleId: string, sessionId?: string) {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const history = useTicketHistory(api, vehicleId)
  const [reviews, setReviews] = useState(new Map<string, TicketReview>())
  const [confirmed, setConfirmed] = useState<TicketReceipt[]>([])
  const pending = useRef(new Set<string>())
  const tickets = [...(history.data ?? []), ...confirmed.filter((receipt) =>
    !history.data?.some(({ ticket_id }) => ticket_id === receipt.ticket_id),
  )]
  const review = sessionId ? reviews.get(sessionId) : undefined
  const receipt = tickets.find((ticket) => ticket.session_id === sessionId)

  function save(next: TicketReview) {
    setReviews((current) => new Map(current).set(next.draft.payload.session_id, next))
  }

  const receiveDraft = useCallback((draft: TicketDraft, fromSnapshot = false) => {
    const { vehicle_id, session_id } = draft.payload
    if (vehicle_id !== vehicleId || pending.current.has(session_id)) return
    setReviews((current) => {
      const previous = current.get(session_id)
      if (previous) {
        const existing = previous.draft
        const sameDraft = existing.draft_id === draft.draft_id
        // Пока сервер не зафиксировал исход, новая карточка не снимает блокировку отправки.
        if (canSendTicket(draft.state) && ['sending', 'unknown', 'created'].includes(existing.state)) return current
        if (sameDraft && (existing.revision > draft.revision ||
          (existing.revision === draft.revision && existing.state === draft.state && !fromSnapshot))) return current
      }
      return new Map(current).set(session_id, { draft })
    })
  }, [vehicleId])

  async function run(review: TicketReview, action: NonNullable<TicketReview['pending']>, operation: () => Promise<void>) {
    const { session_id } = review.draft.payload
    if (pending.current.has(session_id)) return
    pending.current.add(session_id)
    save({ ...review, pending: action, message: undefined })
    try {
      await operation()
    } finally {
      pending.current.delete(session_id)
    }
  }

  async function updateDraft(draft: TicketDraft, changes: Omit<DraftUpdate, 'revision'>) {
    const updated = await api.updateTicketDraft(draft.draft_id, { revision: draft.revision, ...changes })
    if (updated.draft_id !== draft.draft_id || updated.revision <= draft.revision ||
      updated.payload.vehicle_id !== vehicleId || updated.payload.session_id !== draft.payload.session_id) {
      throw new Error('Сервер не вернул обновлённую карточку заявки.')
    }
    return updated
  }

  function changeUrgency(urgency: Urgency) {
    if (!review || receipt) return
    const { draft } = review
    const failed = draft.state === 'failed'
    if (!failed && (!canSendTicket(draft.state) || draft.urgency === urgency)) return

    return run(review, 'urgency', async () => {
      try {
        const updated = await updateDraft(draft, {
          urgency_override: urgency === draft.recommended_urgency ? null : urgency,
        })
        save({ draft: updated, urgencySaved: urgency !== draft.urgency })
      } catch (error) {
        const message = error instanceof ApiError && error.status === 409
          ? 'Карточка заявки изменилась. Проверьте историю машины.'
          : 'Не удалось сохранить срочность. Попробуйте ещё раз.'
        save({ ...review, message, pending: undefined })
      }
    })
  }

  function togglePart(designation: string) {
    if (!review || receipt || !canEditTicketParts(review.draft.state)) return
    const { draft } = review
    if (!draft.parts_ui.some((part) => part.designation === designation)) return

    const parts_ui = toggleTicketPart(draft.parts_ui, designation)
    const spare_parts = selectedPartDesignations(parts_ui)
    const optimisticDraft = { ...draft, parts_ui, payload: { ...draft.payload, spare_parts } }
    return run({ ...review, draft: optimisticDraft }, 'parts', async () => {
      try {
        const updated = await updateDraft(draft, { spare_parts })
        save({ draft: updated, urgencySaved: review.urgencySaved })
      } catch (error) {
        const status = error instanceof ApiError ? error.status : undefined
        const message = status === 409
          ? 'Черновик заявки изменился или уже подтверждён. Обновите страницу.'
          : status === 422
            ? 'В черновике нет одной из выбранных деталей. Обновите страницу.'
            : 'Не удалось сохранить список запчастей. Попробуйте ещё раз.'
        save({ ...review, pending: undefined, message })
      }
    })
  }

  function confirm() {
    if (!review || receipt || !canSendTicket(review.draft.state)) return
    const { draft } = review
    const { session_id } = draft.payload

    function saveResult(stored: TicketDraft) {
      save({ draft: stored })
      if (stored.state !== 'created' || !stored.ticket_id) return
      const { ticket_id, urgency } = stored
      const { anomaly_type } = stored.payload
      setConfirmed((current) => [...current.filter((ticket) => ticket.ticket_id !== ticket_id), {
        ticket_id, session_id, anomaly_type, urgency,
      }])
      void queryClient.invalidateQueries({ queryKey: ['vehicle-history', user?.login, vehicleId] })
    }

    return run(review, 'confirm', async () => {
      try {
        const result = await api.confirmTicketDraft(draft.draft_id, { revision: draft.revision })
        if (result.draft_id !== draft.draft_id || result.revision !== draft.revision ||
          (result.state === 'created' && !result.ticket_id)) {
          throw new Error('Сервер не подтвердил результат отправки.')
        }
        saveResult({ ...draft, state: result.state, ticket_id: result.ticket_id, message: result.message })
      } catch (error) {
        if (error instanceof ApiError && error.status >= 400 && error.status < 500 && error.status !== 408) {
          const message = error.status === 409 || error.status === 422
            ? error.message
            : 'Не удалось подтвердить заявку. Проверьте карточку и попробуйте ещё раз.'
          save({ ...review, pending: undefined, message })
        } else {
          save({ draft, pending: 'status' })
          const snapshot = await api.getSessionState({ vehicle_id: vehicleId, session_id }).catch(() => undefined)
          const stored = snapshot?.draft
          if (stored && stored.payload.vehicle_id === vehicleId && stored.payload.session_id === session_id) {
            const sameRevision = stored.draft_id === draft.draft_id && stored.revision === draft.revision
            if (stored.state === 'created' && stored.ticket_id ||
              sameRevision && (stored.state === 'sending' || stored.state === 'unknown' || stored.state === 'failed')) {
              saveResult(stored)
              return
            }
            if (error instanceof ApiError && error.status === 502 && sameRevision && canSendTicket(stored.state)) {
              save({ draft: stored, message: 'Заявка не отправлена. Попробуйте подтвердить её ещё раз.' })
              return
            }
          }
          save({ draft: { ...draft, state: 'unknown' } })
        }
      } finally {
        void queryClient.invalidateQueries({ queryKey: ['tickets', user?.login, vehicleId] })
        void queryClient.invalidateQueries({ queryKey: ['vehicle-resume', vehicleId] })
        void queryClient.invalidateQueries({ queryKey: ['vehicles', user?.login], exact: true })
        void queryClient.invalidateQueries({ queryKey: ['fleet', user?.login] })
        void queryClient.invalidateQueries({ queryKey: ['costs', user?.login] })
      }
    })
  }

  return {
    tickets,
    historyPending: history.isPending,
    historyError: history.isError,
    refreshHistory: () => void history.refetch(),
    session: {
      review,
      receipt,
      changeUrgency,
      togglePart,
      confirm,
      receiveDraft,
    },
  }
}
