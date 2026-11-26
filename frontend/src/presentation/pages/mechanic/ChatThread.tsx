import { useEffect, useRef } from 'react'
import type { FormEvent, ReactNode, Ref } from 'react'
import type { SpeechInput, SpeechInputError } from '../../../application/speechInput'
import { useVoiceQuestion } from '../../../application/voiceQuestion'
import type { PartsOffers as Offers } from '../../../domain/agent'
import type { ChatMessage, ChatTurn, CitationTarget } from '../../../domain/chat'
import { Button } from '../../components/Button'
import { Panel } from '../../components/Panel'
import { SectionLabel } from '../../components/SectionLabel'
import { AgentProgress } from './AgentProgress'
import { ChatAnswer, ChatText } from './ChatAnswer'
import { PartsOffers } from './PartsOffers'
import { VoiceInputButton } from './VoiceInputButton'

const errorClasses = 'rounded-xl border border-danger-line bg-danger-deep px-3 py-2 text-danger-text wrap-anywhere'
const voiceErrors: Record<SpeechInputError, string> = {
  'permission-denied': 'Нет доступа к микрофону. Разрешите доступ в настройках браузера.',
  'no-microphone': 'Микрофон недоступен. Проверьте, что он подключён.',
  'no-speech': 'Не удалось распознать речь. Попробуйте ещё раз.',
  unavailable: 'Не удалось включить распознавание речи. Попробуйте ещё раз или введите вопрос вручную.',
}

export function ChatThread({ engine, history, turns, running, disabled, ask, openPage, speechInput, visible, overview, children }: {
  engine: string
  history?: { messages: ChatMessage[]; error?: string }
  turns: ChatTurn[]
  running: boolean
  disabled: boolean
  ask: (message: string) => boolean
  openPage: (target: CitationTarget) => void
  speechInput: SpeechInput
  visible: boolean
  overview: ReactNode
  children?: ReactNode
}) {
  const { question, voice, availability, changeQuestion, start, stop, cancel, submit } = useVoiceQuestion(speechInput, ask, disabled, visible)
  const lastQuestion = useRef<HTMLElement>(null)
  const startRecording = useRef<HTMLButtonElement>(null)
  const lastTurnId = turns.at(-1)?.id
  const showVoiceIntro = voice.status === 'intro'

  useEffect(() => {
    if (showVoiceIntro) startRecording.current?.focus()
  }, [showVoiceIntro])

  useEffect(() => {
    if (lastTurnId !== undefined) lastQuestion.current?.scrollIntoView?.({ block: 'nearest' })
  }, [lastTurnId])

  function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    submit()
  }

  return (
    <div className="min-w-0 space-y-4">
      {overview}
      <section className="grid min-w-0 gap-3" aria-labelledby="chat-title">
        <SectionLabel as="h2" id="chat-title">Чат с агентом</SectionLabel>
        {!history && <p role="status" className="text-sm text-muted">Загружаю историю чата…</p>}
        {history?.error && <p role="alert" className={errorClasses}>{history.error}</p>}
        <div className="grid min-w-0 gap-3 empty:hidden">
          {history?.messages.map((message, index) => (
            message.role === 'user'
              ? <Question key={index} text={message.text} />
              : <AgentMessage key={index} text={message.text} answer={message.answer} engine={engine} openPage={openPage} />
          ))}
          {turns.map(({ id, question, text, answer, error, partsOffers, tools, toolState }) => {
            const latest = id === lastTurnId
            const hasResponse = Boolean(answer || text || partsOffers?.length)
            const waiting = latest && running && !error && !tools?.length && !hasResponse
            return (
              <div key={id} className="grid min-w-0 gap-3">
                <Question text={question} latest={latest ? lastQuestion : undefined} />
                {!!tools?.length && <AgentProgress tools={tools} toolState={toolState} />}
                {(waiting || hasResponse) && (
                  <AgentMessage text={text} answer={answer} partsOffers={partsOffers} engine={engine} openPage={openPage} waiting={waiting} />
                )}
                {error && <p role="alert" className={errorClasses}>{error}</p>}
              </div>
            )
          })}
        </div>
        {children}
      </section>
      <form className="sticky bottom-0 z-10 -mx-4 grid min-w-0 gap-2 border-t border-line-soft bg-panel-2 px-4 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] shadow-[0_-6px_20px] shadow-bg-deep/60 sm:mx-0 sm:rounded-t-2xl sm:border-x" onSubmit={send}>
        <label htmlFor="chat-question" className="sr-only">Вопрос агенту</label>
        <div className="flex min-w-0 items-center gap-2">
          <textarea
            id="chat-question"
            className="h-[52px] min-w-0 flex-1 resize-none rounded-2xl border border-line bg-panel px-3 py-3.5 text-base leading-6 placeholder:text-muted"
            placeholder="Что хотите уточнить?"
            rows={1}
            value={question}
            onChange={(event) => changeQuestion(event.target.value)}
          />
          {availability === 'available' && voice.status !== 'intro' && (
            <VoiceInputButton status={voice.status} disabled={disabled} start={start} stop={stop} cancel={cancel} />
          )}
        </div>
        {availability === 'unsupported' && (
          <p className="text-xs text-muted">Браузер не поддерживает голосовой ввод. Введите вопрос вручную.</p>
        )}
        {availability === 'insecure-context' && (
          <p className="text-xs text-muted">Микрофон недоступен при незащищённом подключении. Введите вопрос вручную.</p>
        )}
        {showVoiceIntro && (
          <div className="grid gap-3 rounded-xl border border-line bg-panel p-3">
            <p id="voice-intro" className="text-sm leading-relaxed text-text-2">
              Речь распознаёт браузер. Через 1,5 с после записи вопрос отправится автоматически. Отправку можно отменить.
            </p>
            <div className="flex flex-wrap gap-2">
              <Button ref={startRecording} aria-describedby="voice-intro"
                disabled={disabled} onClick={start}
              >Начать запись</Button>
              <Button variant="outline" onClick={cancel}>Отмена</Button>
            </div>
          </div>
        )}
        {voice.status === 'recording' && (
          <p role="status" className="flex items-center gap-2 text-sm text-danger-text">
            <span aria-hidden="true" className="size-2.5 rounded-full bg-danger" />
            Идёт запись…
          </p>
        )}
        {voice.status === 'pending' && <p role="status" className="text-sm text-text-2">Автоотправка через 1,5 с.</p>}
        {voice.status === 'idle' && voice.error && <p role="alert" className={errorClasses}>{voiceErrors[voice.error]}</p>}
        {question.trim() && (
          <Button type="submit" className="justify-self-end" disabled={disabled || voice.status === 'recording'}>
            Отправить
          </Button>
        )}
      </form>
    </div>
  )
}

function Question({ text, latest }: { text: string; latest?: Ref<HTMLElement> }) {
  return (
    <article ref={latest} aria-label="Механик" className="min-w-0 max-w-[92%] justify-self-end rounded-2xl rounded-tr-sm border border-line bg-line-soft px-3 py-2 wrap-anywhere">
      <SectionLabel as="p" aria-hidden="true">Механик</SectionLabel>
      <p className="whitespace-pre-wrap">{text}</p>
    </article>
  )
}

function AgentMessage({ text, answer, partsOffers, engine, waiting, openPage }: {
  text: string
  answer?: ChatMessage['answer']
  partsOffers?: Offers[]
  engine: string
  waiting?: boolean
  openPage: (target: CitationTarget) => void
}) {
  return (
    <Panel as="article" aria-label="Агент" className="grid gap-3 leading-relaxed wrap-anywhere">
      <SectionLabel as="p" aria-hidden="true">Агент</SectionLabel>
      {answer ? <ChatAnswer answer={answer} engine={engine} open={openPage} /> : text && <ChatText text={text} />}
      {(partsOffers ?? answer?.parts_offers)?.map((result) => <PartsOffers key={result.designation} {...result} />)}
      {waiting && <p role="status" className="text-sm text-muted">Готовлю ответ…</p>}
    </Panel>
  )
}
