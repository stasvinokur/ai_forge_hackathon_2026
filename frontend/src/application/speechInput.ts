export type SpeechInputAvailability = 'available' | 'unsupported' | 'insecure-context'
export type SpeechInputError = 'permission-denied' | 'no-microphone' | 'no-speech' | 'unavailable'

export interface SpeechInputSession {
  start(): void
  stop(): void
  abort(): void
}

export interface SpeechInput {
  availability(): SpeechInputAvailability
  createSession(events: {
    onTranscript(text: string): void
    onEnd(finalText: string): void
    onError(error: SpeechInputError): void
  }): SpeechInputSession
}
