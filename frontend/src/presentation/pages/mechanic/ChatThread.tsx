import { useEffect, useRef } from 'react'
import type { FormEvent, ReactNode, Ref } from 'react'
import type { SpeechInput, SpeechInputError } from '../../../application/speechInput'
import { useVoiceQuestion } from '../../../application/voiceQuestion'
import type { ChatMessage, ChatTurn, CitationTarget } from '../../../domain/chat'
import { ChatAnswer, ChatText } from './ChatAnswer'
import { VoiceInputButton } from './VoiceInputButton'

const errorClasses = 'rounded-lg border border-red-800 bg-red-950/40 px-3 py-2 text-red-200 wrap-anywhere'
const voiceErrors: Record<SpeechInputError, string> = {
  'permission-denied': 'Нет доступа к микрофону. Разрешите доступ в настройках браузера.',
  'no-microphone': 'Микрофон недоступен. Проверьте, что он подключён.',
  'no-speech': 'Не удалось распознать речь. Попробуйте ещё раз.',
  unavailable: 'Не удалось включить распознавание речи. Попробуйте ещё раз или введите вопрос вручную.',
}

export function ChatThread({ engine, history, turns, status, disabled, ask, openPage, speechInput, visible, children }: {
  engine: string
  history?: { messages: ChatMessage[]; error?: string }
  turns: ChatTurn[]
  status?: string
  disabled: boolean
  ask: (message: string) => boolean
  openPage: (target: CitationTarget) => void
  speechInput: SpeechInput
  visible: boolean
  children?: ReactNode
}) {
  const { question, voice, availability, changeQuestion, start, stop, cancel, submit } = useVoiceQuestion(speechInput, ask, disabled, visible)
  const lastQuestion = useRef<HTMLElement>(null)
  const lastTurnId = turns.at(-1)?.id

  useEffect(() => {
    if (lastTurnId !== undefined) lastQuestion.current?.scrollIntoView?.({ block: 'nearest' })
  }, [lastTurnId])

  function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    submit()
  }

  return (
    <section className="grid min-w-0 gap-3" aria-labelledby="chat-title">
      <h2 id="chat-title" className="text-lg font-semibold">Чат с агентом</h2>
      {!history && <p role="status" className="text-sm text-slate-300">Загружаю историю чата…</p>}
      {history?.error && <p role="alert" className={errorClasses}>{history.error}</p>}
      <div className="grid min-w-0 gap-3 empty:hidden">
        {history?.messages.map((message, index) => (
          message.role === 'user'
            ? <Question key={index} text={message.text} />
            : <AgentMessage key={index} text={message.text} answer={message.answer} engine={engine} openPage={openPage} />
        ))}
        {turns.map(({ id, question, text, answer, error }) => (
          <div key={id} className="grid min-w-0 gap-3">
            <Question text={question} latest={id === lastTurnId ? lastQuestion : undefined} />
            {(answer || text || (id === lastTurnId && status)) && (
              <AgentMessage
                text={text}
                answer={answer}
                engine={engine}
                openPage={openPage}
                status={id === lastTurnId ? status : undefined}
              />
            )}
            {error && <p role="alert" className={errorClasses}>{error}</p>}
          </div>
        ))}
      </div>
      {children}
      <form className="panel grid min-w-0 gap-2 p-3" onSubmit={send}>
        <label htmlFor="chat-question" className="font-medium">Вопрос агенту</label>
        <div className="flex min-w-0 items-start gap-2">
          <textarea
            id="chat-question"
            className="field min-h-20 min-w-0 flex-1 resize-y"
            placeholder="Что хотите уточнить?"
            rows={2}
            value={question}
            onChange={(event) => changeQuestion(event.target.value)}
          />
          {availability === 'available' && (
            <VoiceInputButton status={voice.status} disabled={disabled} start={start} stop={stop} cancel={cancel} />
          )}
        </div>
        {availability === 'unsupported' && (
          <p className="text-sm text-slate-300">Браузер не поддерживает голосовой ввод. Введите вопрос вручную.</p>
        )}
        {availability === 'insecure-context' && (
          <p className="text-sm text-slate-300">Микрофон доступен только по HTTPS или на localhost.</p>
        )}
        {voice.status === 'recording' && (
          <p role="status" className="flex items-center gap-2 text-sm text-red-200">
            <span aria-hidden="true" className="size-2.5 rounded-full bg-red-400" />
            Идёт запись…
          </p>
        )}
        {voice.status === 'pending' && <p role="status" className="text-sm text-slate-200">Автоотправка через 1,5 с.</p>}
        {voice.status === 'idle' && voice.error && <p role="alert" className={errorClasses}>{voiceErrors[voice.error]}</p>}
        <button type="submit" className="primary-button justify-self-end" disabled={disabled || voice.status === 'recording' || !question.trim()}>
          Отправить
        </button>
      </form>
    </section>
  )
}

function Question({ text, latest }: { text: string; latest?: Ref<HTMLElement> }) {
  return (
    <article ref={latest} aria-label="Механик" className="min-w-0 max-w-[92%] justify-self-end rounded-2xl rounded-tr-sm bg-slate-700 px-3 py-2 wrap-anywhere">
      <p aria-hidden="true" className="text-xs font-semibold text-slate-300">Механик</p>
      <p className="whitespace-pre-wrap">{text}</p>
    </article>
  )
}

function AgentMessage({ text, answer, engine, status, openPage }: {
  text: string
  answer?: ChatMessage['answer']
  engine: string
  status?: string
  openPage: (target: CitationTarget) => void
}) {
  return (
    <article aria-label="Агент" className="panel grid min-w-0 gap-3 rounded-tl-sm p-3 leading-relaxed wrap-anywhere sm:p-5">
      <p aria-hidden="true" className="text-xs font-semibold text-slate-300">Агент</p>
      {answer ? <ChatAnswer answer={answer} engine={engine} open={openPage} /> : text && <ChatText text={text} />}
      {status && <p role="status" className="text-sm text-slate-300">{status}</p>}
    </article>
  )
}
