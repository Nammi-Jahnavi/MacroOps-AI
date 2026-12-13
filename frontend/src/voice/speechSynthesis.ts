import type { VoiceLanguage } from './voiceTypes'

export function voiceLocale(language: VoiceLanguage): string {
  if (language === 'hi') return 'hi-IN'
  if (language === 'te') return 'te-IN'
  return 'en-IN'
}

export function isSpeechSynthesisSupported(): boolean {
  return typeof window !== 'undefined'
    && 'speechSynthesis' in window
    && 'SpeechSynthesisUtterance' in window
}

export async function waitForVoices(timeoutMs = 1500): Promise<SpeechSynthesisVoice[]> {
  if (!isSpeechSynthesisSupported()) return []
  const existing = window.speechSynthesis.getVoices()
  if (existing.length > 0) return existing

  return new Promise(resolve => {
    let settled = false
    const finish = () => {
      if (settled) return
      settled = true
      window.speechSynthesis.removeEventListener('voiceschanged', finish)
      resolve(window.speechSynthesis.getVoices())
    }
    const timeoutId = window.setTimeout(finish, timeoutMs)
    window.speechSynthesis.addEventListener('voiceschanged', finish)
    window.setTimeout(() => {
      window.clearTimeout(timeoutId)
      finish()
    }, timeoutMs)
  })
}

export async function speakText(
  text: string,
  language: VoiceLanguage,
  onEnd: () => void,
  onError: () => void,
): Promise<boolean> {
  if (!isSpeechSynthesisSupported() || !text.trim()) {
    onError()
    return false
  }

  const locale = voiceLocale(language)
  window.speechSynthesis.cancel()

  const utterance = new SpeechSynthesisUtterance(text)
  utterance.lang = locale

  const voices = await waitForVoices()
  const matching = voices.find(voice => voice.lang.toLowerCase().startsWith(locale.slice(0, 2)))
  if (matching) utterance.voice = matching

  utterance.onend = onEnd
  utterance.onerror = onError
  window.speechSynthesis.speak(utterance)
  return true
}

export function stopSpeaking(): void {
  if (isSpeechSynthesisSupported()) {
    window.speechSynthesis.cancel()
  }
}
