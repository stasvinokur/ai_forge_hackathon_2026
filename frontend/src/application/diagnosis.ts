import { useEffect, useRef, useState } from 'react'
import type { Verdict } from '../domain/agent'
import type { ChatMessage, ChatTurn } from '../domain/chat'
import { canConfirmInspection, canRequestTicket } from '../domain/diagnosis'
import type { TicketDraft } from '../domain/ticket'
import { ApiError } from './ports'
import type { MechanicApi } from './ports'

export const diagnosisMessage = 'Получить результат диагностики'
export const ticketMessage = 'Создать заявку'

const toolMessages: Readonly<Record<string, string>> = {
  get_diagnosis: 'Получаю результат проверки',
  search_manual: 'Ищу в руководстве',
  read_page: 'Читаю страницу руководства',
  get_vehicle_history: 'Смотрю историю машины',
  draft_ticket: 'Готовлю черновик заявки',
}

type ChatAction = 'diagnosis' | 'question' | 'draft'
type Action = ChatAction | 'inspection'

export function useDiagnosis(api: MechanicApi, vehicleId: string, sessionId: string, receiveDraft: (draft: TicketDraft) => void) {
  const [verdict, setVerdict] = useState<Verdict>()
  const [injectionWarning, setInjectionWarning] = useState(false)
  const [history, setHistory] = useState<{ messages: ChatMessage[]; error?: string }>()
  const [turns, setTurns] = useState<ChatTurn[]>([])
  const [tool, setTool] = useState<string>()
  const [inspectionError, setInspectionError] = useState<string>()
  const [busy, setBusy] = useState<Action>()
  const active = useRef<AbortController | null>(null)
  const nextTurnId = useRef(0)
  const selection = { vehicle_id: vehicleId, session_id: sessionId }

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
        setTool(undefined)
      }
    }
  }

  function chat(input: string, action: ChatAction) {
    const message = input.trim()
    // Дождаться снимка истории, чтобы новый вопрос не появлялся в ленте дважды.
    if (!message || !history || active.current) return false
    const id = nextTurnId.current++
    function updateTurn(update: (turn: ChatTurn) => ChatTurn) {
      setTurns((current) => current.map((turn) => turn.id === id ? update(turn) : turn))
    }
    function showError(message: string) {
      updateTurn((turn) => ({ ...turn, text: '', error: turn.error ?? message }))
      setTool(undefined)
    }
    void run(action, async (signal) => {
      setTurns((current) => [...current, { id, question: message, text: '' }])
      for await (const event of api.chat({ ...selection, message, draft_requested: action === 'draft' }, signal)) {
        if (signal.aborted) return
        switch (event.event) {
          case 'tool_started':
            setTool(Object.hasOwn(toolMessages, event.data.tool) ? toolMessages[event.data.tool] : 'Готовлю ответ')
            break
          case 'delta': {
            const { text } = event.data
            if (typeof text === 'string' && text) {
              updateTurn((turn) => turn.answer || turn.error ? turn : { ...turn, text: turn.text + text })
              setTool(undefined)
            }
            break
          }
          case 'verdict':
            if (event.data.vehicle_id === vehicleId && event.data.session_id === sessionId) {
              setVerdict(event.data)
            }
            break
          case 'injection_warning':
            setInjectionWarning(true)
            break
          case 'answer':
            updateTurn((turn) => ({ ...turn, text: '', answer: event.data }))
            setTool(undefined)
            break
          case 'ticket_draft':
            if (action === 'draft' && event.data.payload.vehicle_id === vehicleId && event.data.payload.session_id === sessionId) {
              receiveDraft(event.data)
            }
            break
          case 'error':
            showError(event.data.message)
            break
          case 'done':
            return
        }
      }
    }, (error) => showError(error instanceof ApiError ? error.message : 'Не удалось получить ответ. Попробуйте ещё раз.'))
    return true
  }

  return {
    verdict, injectionWarning, history, turns, busy, tool, inspectionError,
    diagnose: () => chat(diagnosisMessage, 'diagnosis'),
    ask: (message: string) => chat(message, 'question'),
    requestDraft() {
      if (verdict && canRequestTicket(verdict)) return chat(ticketMessage, 'draft')
    },
    confirmInspection() {
      if (!verdict || !canConfirmInspection(verdict)) return
      return run('inspection', async (signal) => {
        const result = await api.confirmInspection(selection, signal)
        if (signal.aborted) return
        if (result.inspection_confirmed !== true) throw new Error('Сервер не подтвердил осмотр.')
        setVerdict({ ...verdict, inspection_confirmed: true })
      }, (error) => {
        setInspectionError(error instanceof ApiError ? error.message : 'Не удалось подтвердить осмотр. Попробуйте ещё раз.')
      })
    },
  }
}
