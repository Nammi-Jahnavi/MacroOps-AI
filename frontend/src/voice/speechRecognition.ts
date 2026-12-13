import type {
  VoiceLanguage,
  VoiceRecognitionError,
  VoiceRecognitionResult,
} from './voiceTypes'

type BrowserRecognitionResult = {
  isFinal: boolean
  0: { transcript: string }
  length: number
}

type BrowserRecognitionResultList = {
  length: number
  [index: number]: BrowserRecognitionResult
}

type BrowserSpeechRecognition = {
  lang: string
  continuous: boolean
  interimResults: boolean
  maxAlternatives: number
  onstart: (() => void) | null
  onresult: ((event: {
    resultIndex: number
    results: BrowserRecognitionResultList
  }) => void) | null
  onerror: ((event: { error: string }) => void) | null
  onend: (() => void) | null
  start: () => void
  stop: () => void
  abort: () => void
}

type BrowserSpeechRecognitionConstructor = new () => BrowserSpeechRecognition

export function voiceLocale(language: VoiceLanguage): string {
  if (language === 'hi') return 'hi-IN'
  if (language === 'te') return 'te-IN'
  return 'en-IN'
}

export function getSpeechRecognitionConstructor(): BrowserSpeechRecognitionConstructor | null {
  const browserWindow = window as Window & {
    SpeechRecognition?: BrowserSpeechRecognitionConstructor
    webkitSpeechRecognition?: BrowserSpeechRecognitionConstructor
  }
  return browserWindow.SpeechRecognition
    ?? browserWindow.webkitSpeechRecognition
    ?? null
}

export type SpeechRecognitionController = {
  start: () => boolean
  stop: () => void
  abort: () => void
  isSupported: () => boolean
}

export function createSpeechRecognition(options: {
  language: VoiceLanguage
  onResult: (result: VoiceRecognitionResult) => void
  onListening: (listening: boolean) => void
  onError: (error: VoiceRecognitionError) => void
  onEnd: () => void
}): SpeechRecognitionController {
  const Constructor = getSpeechRecognitionConstructor()
  if (!Constructor) {
    return {
      start: () => false,
      stop: () => undefined,
      abort: () => undefined,
      isSupported: () => false,
    }
  }

  const recognition = new Constructor()
  recognition.lang = voiceLocale(options.language)
  recognition.continuous = false
  recognition.interimResults = true
  recognition.maxAlternatives = 1

  recognition.onstart = () => options.onListening(true)
  recognition.onend = () => {
    options.onListening(false)
    options.onEnd()
  }
  recognition.onresult = event => {
    let interimText = ''
    let finalText = ''
    for (let index = event.resultIndex; index < event.results.length; index++) {
      const result = event.results[index]
      const transcript = result[0]?.transcript ?? ''
      if (result.isFinal) finalText += transcript
      else interimText += transcript
    }
    options.onResult({
      interimText: interimText.trim(),
      finalText: finalText.trim(),
      isFinal: Boolean(finalText),
    })
  }
  recognition.onerror = event => {
    if (event.error === 'not-allowed' || event.error === 'service-not-allowed') {
      options.onError('permission-denied')
    } else if (event.error === 'network') {
      options.onError('network')
    } else if (event.error === 'no-speech') {
      options.onError('no-speech')
    } else if (event.error === 'audio-capture') {
      options.onError('audio-capture')
    } else if (event.error === 'aborted') {
      options.onError('aborted')
    } else {
      options.onError('unavailable')
    }
  }

  return {
    start: () => {
      try {
        recognition.start()
        return true
      } catch {
        options.onError('unavailable')
        return false
      }
    },
    stop: () => {
      try {
        recognition.stop()
      } catch {
        options.onListening(false)
      }
    },
    abort: () => {
      try {
        recognition.abort()
      } catch {
        options.onListening(false)
      }
    },
    isSupported: () => true,
  }
}
