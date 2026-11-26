import { useEffect, useEffectEvent, useRef, useState } from 'react'
import type { SpeechInput, SpeechInputError, SpeechInputSession } from './speechInput'

type VoiceState =
  | { status: 'idle'; error?: SpeechInputError }
  | { status: 'intro' }
  | { status: 'recording' }
  | { status: 'pending'; message: string }

const autoSendDelay = 1500
const voiceIntroKey = 'mechanic.voice-intro-seen'

function hasSeenIntro() {
  try {
    return sessionStorage.getItem(voiceIntroKey) === '1'
  } catch {
    return false
  }
}

export function useVoiceQuestion(speechInput: SpeechInput, ask: (message: string) => boolean, disabled: boolean, visible: boolean) {
  const [question, setQuestion] = useState('')
  const [voice, setVoice] = useState<VoiceState>({ status: 'idle' })
  const [introSeen, setIntroSeen] = useState(hasSeenIntro)
  const active = useRef<SpeechInputSession | undefined>(undefined)
  const availability = speechInput.availability()

  function send(message: string) {
    if (!disabled && visible && ask(message)) setQuestion('')
  }

  const sendAfterDelay = useEffectEvent((pending: VoiceState) => {
    if (voice !== pending || voice.status !== 'pending') return
    setVoice({ status: 'idle' })
    send(voice.message)
  })

  useEffect(() => {
    if (!visible || voice.status !== 'pending') return
    const timer = setTimeout(() => sendAfterDelay(voice), autoSendDelay)
    return () => clearTimeout(timer)
  }, [visible, voice])

  useEffect(() => {
    if (!visible) setVoice({ status: 'idle' })
    return () => {
      const session = active.current
      active.current = undefined
      session?.abort()
    }
  }, [visible])

  function cancel() {
    const session = active.current
    active.current = undefined
    session?.abort()
    setVoice({ status: 'idle' })
  }

  function start() {
    if (disabled || !visible || availability !== 'available' || active.current) return
    if (voice.status === 'idle' && !introSeen) {
      setVoice({ status: 'intro' })
      return
    }
    if (voice.status !== 'idle' && voice.status !== 'intro') return
    if (voice.status === 'intro') {
      setIntroSeen(true)
      try {
        sessionStorage.setItem(voiceIntroKey, '1')
      } catch {
        // Подсказка уже прочитана в текущем чате.
      }
    }
    const withDraft = (text: string) => text ? [question.trimEnd(), text].filter(Boolean).join(' ') : question
    const session = speechInput.createSession({
      onTranscript(text) {
        if (active.current === session) setQuestion(withDraft(text))
      },
      onEnd(finalText) {
        if (active.current !== session) return
        active.current = undefined
        if (finalText) {
          const message = withDraft(finalText)
          setQuestion(message)
          setVoice({ status: 'pending', message })
        } else {
          setVoice({ status: 'idle', error: 'no-speech' })
        }
      },
      onError(error) {
        if (active.current !== session) return
        active.current = undefined
        setVoice({ status: 'idle', error })
      },
    })
    active.current = session
    setVoice({ status: 'recording' })
    session.start()
  }

  return {
    question, voice, availability, start, cancel,
    stop: () => active.current?.stop(),
    changeQuestion(text: string) {
      if (voice.status !== 'idle' || voice.error) cancel()
      setQuestion(text)
    },
    submit() {
      if (active.current) return
      cancel()
      send(question)
    },
  }
}
