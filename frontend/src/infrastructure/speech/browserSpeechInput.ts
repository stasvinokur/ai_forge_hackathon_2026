import type { SpeechInput, SpeechInputError } from '../../application/speechInput'

interface RecognitionResult extends ArrayLike<{ transcript: string }> {
  readonly isFinal: boolean
}

interface BrowserRecognition {
  lang: string
  continuous: boolean
  interimResults: boolean
  onresult: ((event: { results: ArrayLike<RecognitionResult> }) => void) | null
  onerror: ((event: { error: string }) => void) | null
  onend: (() => void) | null
  start(): void
  stop(): void
  abort(): void
}

type RecognitionConstructor = new () => BrowserRecognition
type SpeechWindow = Window & {
  SpeechRecognition?: RecognitionConstructor
  webkitSpeechRecognition?: RecognitionConstructor
}

function recognitionError(code: string): SpeechInputError {
  switch (code) {
    case 'not-allowed':
    case 'service-not-allowed':
    case 'NotAllowedError':
    case 'SecurityError':
      return 'permission-denied'
    case 'audio-capture':
      return 'no-microphone'
    case 'no-speech':
      return 'no-speech'
    default:
      return 'unavailable'
  }
}

export function createBrowserSpeechInput(browser: SpeechWindow = window): SpeechInput {
  const getRecognition = () => browser.SpeechRecognition ?? browser.webkitSpeechRecognition

  return {
    availability() {
      if (browser.isSecureContext === false) return 'insecure-context'
      return getRecognition() ? 'available' : 'unsupported'
    },
    createSession({ onTranscript, onEnd, onError }) {
      let recognition: BrowserRecognition | undefined

      return {
        start() {
          const Recognition = getRecognition()
          if (!Recognition) {
            onError('unavailable')
            return
          }

          try {
            recognition = new Recognition()
            recognition.lang = 'ru-RU'
            recognition.continuous = false
            recognition.interimResults = true

            let finalText = ''
            let lastText = ''
            let finished = false
            const finish = (error?: SpeechInputError) => {
              if (finished) return
              finished = true
              if (error) onError(error)
              else onEnd(finalText || lastText)
            }

            recognition.onresult = ({ results }) => {
              if (finished) return
              const segments = Array.from(results)
              finalText = segments.filter(({ isFinal }) => isFinal)
                .map((result) => result[0].transcript.trim()).filter(Boolean).join(' ')
              const text = segments.map((result) => result[0].transcript.trim()).filter(Boolean).join(' ')
              if (text) lastText = text
              onTranscript(text)
            }
            recognition.onerror = ({ error }) => {
              if ((error === 'no-speech' || error === 'aborted') && lastText) finish()
              else finish(recognitionError(error))
            }
            recognition.onend = () => finish()
            recognition.start()
          } catch (error) {
            onError(recognitionError(error instanceof Error ? error.name : ''))
          }
        },
        stop() {
          recognition?.stop()
        },
        abort() {
          if (!recognition) return
          recognition.onresult = null
          recognition.onerror = null
          recognition.onend = null
          recognition.abort()
        },
      }
    },
  }
}
