import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  createSpeechRecognition,
  getSpeechRecognitionConstructor,
  voiceLocale,
} from './voice/speechRecognition'
import {
  isSpeechSynthesisSupported,
  speakText,
  stopSpeaking,
} from './voice/speechSynthesis'
import { getVoiceLabels } from './voice/voiceTypes'

afterEach(() => {
  vi.restoreAllMocks()
  delete (window as Window & { SpeechRecognition?: unknown }).SpeechRecognition
  delete (window as Window & { webkitSpeechRecognition?: unknown }).webkitSpeechRecognition
})

describe('browser voice utilities', () => {
  it('uses the requested Indian locales', () => {
    expect(voiceLocale('en')).toBe('en-IN')
    expect(voiceLocale('hi')).toBe('hi-IN')
    expect(voiceLocale('te')).toBe('te-IN')
  })

  it('provides localized voice labels', () => {
    expect(getVoiceLabels('hi').startListening).toContain('बोल')
    expect(getVoiceLabels('te').startListening).toContain('మాటలతో')
    expect(getVoiceLabels('en').startListening).toBe('Speak a question')
  })

  it('returns unsupported when speech recognition is unavailable', () => {
    expect(getSpeechRecognitionConstructor()).toBeNull()
    const controller = createSpeechRecognition({
      language: 'te',
      onResult: vi.fn(),
      onListening: vi.fn(),
      onError: vi.fn(),
      onEnd: vi.fn(),
    })
    expect(controller.isSupported()).toBe(false)
    expect(controller.start()).toBe(false)
  })

  it('returns interim and final Unicode transcripts', () => {
    const instances: MockRecognition[] = []
    class MockRecognition {
      lang = ''
      continuous = false
      interimResults = false
      maxAlternatives = 1
      onstart: (() => void) | null = null
      onresult: ((event: {
        resultIndex: number
        results: {
          length: number
          [index: number]: {
            isFinal: boolean
            0: { transcript: string }
            length: number
          }
        }
      }) => void) | null = null
      onerror: ((event: { error: string }) => void) | null = null
      onend: (() => void) | null = null
      start = vi.fn(() => this.onstart?.())
      stop = vi.fn(() => this.onend?.())
      abort = vi.fn(() => this.onend?.())
      constructor() {
        instances.push(this)
      }
    }
    ;(window as Window & { SpeechRecognition?: unknown }).SpeechRecognition =
      MockRecognition

    const onResult = vi.fn()
    const onListening = vi.fn()
    const controller = createSpeechRecognition({
      language: 'te',
      onResult,
      onListening,
      onError: vi.fn(),
      onEnd: vi.fn(),
    })
    expect(controller.start()).toBe(true)
    const recognition = instances[0]
    recognition.onresult?.({
      resultIndex: 0,
      results: {
        length: 1,
        0: {
          isFinal: true,
          length: 1,
          0: { transcript: 'ఆర్డర్ స్థితి ఏమిటి?' },
        },
      },
    })
    expect(onResult).toHaveBeenCalledWith({
      interimText: '',
      finalText: 'ఆర్డర్ స్థితి ఏమిటి?',
      isFinal: true,
    })
  })

  it('handles unsupported speech synthesis safely', async () => {
    const onError = vi.fn()
    expect(isSpeechSynthesisSupported()).toBe(false)
    expect(await speakText('Hello', 'en', vi.fn(), onError)).toBe(false)
  })

  it('cancels speech synthesis safely', () => {
    expect(() => stopSpeaking()).not.toThrow()
  })
})
