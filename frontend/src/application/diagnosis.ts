import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState } from 'react'
import type { ChatMessage, ChatTurn } from '../domain/chat'
import { canConfirmInspection } from '../domain/diagnosis'
import type { SessionState } from '../domain/diagnosis'
import type { TicketDraft } from '../domain/ticket'
import { ApiError } from './ports'
import type { MechanicApi } from './ports'

export const diagnosisMessage = 'Получить результат диагностики'
export const ticketMessage = 'Создать заявку'
export const rebuildTicketMessage = 'Сформировать заявку на ремонт'

const toolMessages: Readonly<Record<string, string>> = {
  get_diagnosis: 'Получаю результат проверки',
  search_manual: 'Ищу в руководстве',
  read_page: 'Читаю страницу руководства',
  search_parts: 'Ищу запчасти в интернете',
  get_vehicle_history: 'Смотрю историю машины',
  draft_ticket: 'Готовлю черновик заявки',
  final_answer: 'Сверяю ответ с источниками',
}

const responseError = 'Не удалось получить ответ. Попробуйте ещё раз.'
const quotaError = 'Дневной лимит вопросов исчерпан. Попробуйте завтра.'

function chatErrorMessage(message: string, status?: number) {
  if (status === 429) {
    return !message.trim() || message === 'Сервер вернул ошибку (429).' ? quotaError : message
  }
  if (/ollama|\bllm\b|(?:языковая )?модель (?:недоступна|отключена)/iu.test(message)) {
    return 'Агент временно недоступен. Попробуйте позже.'
  }
  return /[a-z]/iu.test(message) || !message.trim() ? responseError : message
}

type ChatAction = 'diagnosis' | 'question' | 'draft'
type Action = ChatAction | 'inspection' | 'state'

export function useDiagnosis(api: MechanicApi, vehicleId: string, sessionId: string, receiveDraft: (draft: TicketDraft, fromSnapshot?: boolean) => void) {
  const queryClient = useQueryClient()
  const [state, setState] = useState<Omit<SessionState, 'draft'>>()
  const [stateError, setStateError] = useState<string>()
  const [history, setHistory] = useState<{ messages: ChatMessage[]; error?: string }>()
  const [turns, setTurns] = useState<ChatTurn[]>([])
  const [inspectionError, setInspectionError] = useState<string>()
  const [busy, setBusy] = useState<Action>()
  const active = useRef<AbortController | null>(null)
  const nextTurnId = useRef(0)
  const selection = { vehicle_id: vehicleId, session_id: sessionId }

  const readState = useCallback(async (signal: AbortSignal) => {
    try {
      const { draft, ...snapshot } = await api.getSessionState({ vehicle_id: vehicleId, session_id: sessionId }, signal)
      if (signal.aborted) return
      setState(snapshot)
      setStateError(undefined)
      if (draft?.payload.session_id === sessionId) receiveDraft(draft, true)
    } catch (error) {
      if (signal.aborted) return
      setStateError(error instanceof ApiError && error.status === 404
        ? error.message
        : 'Не удалось загрузить состояние проверки.')
    }
  }, [api, vehicleId, sessionId, receiveDraft])

  useEffect(() => {
    const controller = new AbortController()
    void readState(controller.signal)
    return () => controller.abort()
  }, [readState])

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    api.getChatMessages({ vehicle_id: vehicleId, session_id: sessionId }, signal).then(
      (messages) => { if (!signal.aborted) setHistory({ messages }) },
      () => {
        if (!signal.aborted) setHistory({ messages: [], error: 'Не удалось загрузить историю чата.' })
      },
    )
    return () => controller.abort()
  }, [api, vehicleId, sessionId])

  useEffect(() => () => {
    active.current?.abort()
    active.current = null
  }, [])

  async function run(action: Action, operation: (signal: AbortSignal) => Promise<void>, onError: (error: unknown) => void) {
    if (active.current) return
    const controller = new AbortController()
    active.current = controller
    setBusy(action)
    setInspectionError(undefined)
    try {
      await operation(controller.signal)
    } catch (error) {
      if (!controller.signal.aborted) onError(error)
    } finally {
      if (!controller.signal.aborted) {
        active.current = null
        setBusy(undefined)
      }
    }
  }

  function chat(input: string, action: ChatAction) {
    const message = input.trim()
    // Дождаться снимка истории, чтобы новый вопрос не появлялся в ленте дважды.
    if (!message || !history || !state || active.current) return false
    const id = nextTurnId.current++
    function updateTurn(update: (turn: ChatTurn) => ChatTurn) {
      setTurns((current) => current.map((turn) => turn.id === id ? update(turn) : turn))
    }
    function finishTool(turn: ChatTurn, outcome: 'finished' | 'interrupted' = 'finished'): ChatTurn {
      return turn.toolState === 'running' ? { ...turn, toolState: outcome } : turn
    }
    function showError(message: string) {
      updateTurn((turn) => ({ ...finishTool(turn, 'interrupted'), text: '', error: turn.error ?? message }))
    }
    void run(action, async (signal) => {
      let stateChanged = false
      setTurns((current) => [...current, { id, question: message, text: '' }])
      try {
        for await (const event of api.chat({ ...selection, message, draft_requested: action === 'draft' }, signal)) {
          if (signal.aborted) return
          switch (event.event) {
            case 'tool_started': {
              const label = Object.hasOwn(toolMessages, event.data.tool) ? toolMessages[event.data.tool] : 'Готовлю ответ'
              updateTurn((turn) => ({
                ...turn, tools: [...(turn.tools ?? []), label], toolState: 'running',
              }))
              break
            }
            case 'delta': {
              const { text } = event.data
              if (typeof text === 'string' && text) {
                updateTurn((turn) => turn.answer || turn.error ? turn : { ...finishTool(turn), text: turn.text + text })
              }
              break
            }
            case 'verdict':
              if (event.data.vehicle_id === vehicleId && event.data.session_id === sessionId) {
                const verdict = event.data
                setState((current) => current && { ...current, verdict, inspection_confirmed: verdict.inspection_confirmed })
                stateChanged = true
              }
              break
            case 'injection_warning':
              setState((current) => current && { ...current, injection_detected: true })
              stateChanged = true
              break
            case 'parts_offers': {
              const offers = event.data
              updateTurn((turn) => ({
                ...finishTool(turn),
                partsOffers: [...(turn.partsOffers ?? []).filter(({ designation }) => designation !== offers.designation), offers],
              }))
              break
            }
            case 'answer':
              updateTurn((turn) => ({ ...finishTool(turn), text: '', answer: event.data }))
              break
            case 'ticket_draft':
              if (event.data.payload.vehicle_id === vehicleId && event.data.payload.session_id === sessionId) {
                receiveDraft(event.data)
                updateTurn(finishTool)
                stateChanged = true
              }
              break
            case 'error':
              showError(chatErrorMessage(event.data.message))
              break
            case 'done':
              updateTurn(finishTool)
              void queryClient.invalidateQueries({ queryKey: ['vehicle-resume', vehicleId] })
              return
          }
        }
      } finally {
        if (!signal.aborted) {
          updateTurn((turn) => finishTool(turn, 'interrupted'))
          if (stateChanged) await readState(signal)
        }
      }
    }, (error) => showError(error instanceof ApiError
      ? chatErrorMessage(error.message, error.status)
      : error instanceof TypeError ? 'Не удалось связаться с сервером. Попробуйте ещё раз.' : responseError))
    return true
  }

  return {
    state, stateError, history, turns, busy, inspectionError,
    refreshState: () => run('state', readState, () => undefined),
    diagnose: () => chat(diagnosisMessage, 'diagnosis'),
    ask: (message: string) => chat(message, 'question'),
    requestDraft() {
      if (state?.ticket_allowed && (state.verdict || state.obsolete_draft_id) && !stateError) {
        return chat(state.obsolete_draft_id ? rebuildTicketMessage : ticketMessage, 'draft')
      }
    },
    confirmInspection() {
      if (stateError || !canConfirmInspection(state)) return
      return run('inspection', async (signal) => {
        try {
          const result = await api.confirmInspection(selection, signal)
          if (result.inspection_confirmed !== true) throw new Error('Сервер не подтвердил осмотр.')
          void queryClient.invalidateQueries({ queryKey: ['vehicle-resume', vehicleId] })
        } finally {
          if (!signal.aborted) await readState(signal)
        }
      }, (error) => {
        setInspectionError(error instanceof ApiError ? error.message : 'Не удалось подтвердить осмотр. Попробуйте ещё раз.')
      })
    },
  }
}
