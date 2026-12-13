import { useRef, useState, type FormEvent } from 'react'
import { useEffect } from 'react'
import './FrontlineAssistant.css'
import {
  createSpeechRecognition,
  type SpeechRecognitionController,
} from './voice/speechRecognition'
import {
  isSpeechSynthesisSupported,
  speakText,
  stopSpeaking,
} from './voice/speechSynthesis'
import {
  getVoiceLabels,
  type VoiceRecognitionError,
} from './voice/voiceTypes'

type ApiRequest = <T>(
  endpoint: string,
  options?: RequestInit,
) => Promise<T>

type FrontlineAssistantProps = {
  apiRequest: ApiRequest
}

export type FrontlineResponse = {
  question: string
  language: 'en' | 'hi' | 'te'
  answer: string
  recorded_facts: string[]
  what_needs_attention: string[]
  missing_information: string[]
  suggested_next_steps: string[]
  sop_guidance_available: boolean
  sop_guidance: string | null
}

function formatFrontlineResponse(
  answer: string,
  language: 'en' | 'hi' | 'te',
) {
  const headings = language === 'hi'
    ? ['रिकॉर्ड किए गए संचालन तथ्य', 'सत्यापन आवश्यक ध्यान', 'अनुपलब्ध जानकारी', 'सुझाए गए अगले चरण', 'SOP मार्गदर्शन उपलब्धता']
    : language === 'te'
      ? ['రికార్డ్ చేసిన కార్యాచరణ వాస్తవాలు', 'పరిగణనలోకి తీసుకోవలసినది', 'లేని సమాచారం', 'సూచించిన తదుపరి చర్యలు', 'SOP మార్గదర్శకత్వ లభ్యత']
      : [
          'Recorded Operational Facts',
          'What Needs Attention',
          'Missing Information',
          'Suggested Next Steps',
          'SOP Guidance Availability',
        ]
  const parts: { heading: string; content: string }[] = []

  headings.forEach((heading, index) => {
    const start = answer.indexOf(heading)
    if (start < 0) return
    const following = headings
      .slice(index + 1)
      .map(nextHeading => answer.indexOf(nextHeading, start + heading.length))
      .filter(position => position >= 0)
    const end = following.length > 0 ? Math.min(...following) : answer.length
    parts.push({
      heading,
      content: answer.slice(start + heading.length, end).trim(),
    })
  })

  if (parts.length === 0) {
    return [{ heading: 'Recorded Operational Facts', content: answer }]
  }
  return parts
}

function FrontlineAssistant({ apiRequest }: FrontlineAssistantProps) {
  const [question, setQuestion] = useState('')
  const [orderId, setOrderId] = useState('')
  const [orderNumber, setOrderNumber] = useState('')
  const [exceptionId, setExceptionId] = useState('')
  const [language, setLanguage] = useState<'en' | 'hi' | 'te'>('en')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [response, setResponse] = useState<FrontlineResponse | null>(null)
  const [voiceListening, setVoiceListening] = useState(false)
  const [voiceInterim, setVoiceInterim] = useState('')
  const [voiceError, setVoiceError] = useState('')
  const [voicePlaying, setVoicePlaying] = useState(false)
  const inFlight = useRef(false)
  const recognitionRef = useRef<SpeechRecognitionController | null>(null)

  useEffect(() => () => {
    recognitionRef.current?.abort()
    stopSpeaking()
  }, [])

  function changeLanguage(nextLanguage: 'en' | 'hi' | 'te') {
    recognitionRef.current?.abort()
    recognitionRef.current = null
    setVoiceListening(false)
    setVoiceInterim('')
    setVoiceError('')
    stopSpeaking()
    setVoicePlaying(false)
    setLanguage(nextLanguage)
  }

  const ui = language === 'hi'
    ? {
        title: 'फ्रंटलाइन AI सहायक',
        description: 'संचालन स्थिति और उपलब्ध रिकॉर्ड समझें. यह सहायक कार्रवाई नहीं करता या असाइनमेंट की पुष्टि नहीं करता.',
        contextEyebrow: 'वैकल्पिक संदर्भ',
        contextTitle: 'ऑर्डर या अपवाद संदर्भ जोड़ें',
        languageLabel: 'भाषा',
        orderId: 'ऑर्डर ID',
        orderNumber: 'ऑर्डर नंबर',
        exceptionId: 'अपवाद ID',
        startEyebrow: 'प्रश्न से शुरू करें',
        emptyTitle: 'इस संचालन में मैं कैसे मदद कर सकता हूं?',
        loading: 'सत्यापित संचालन रिकॉर्ड का विश्लेषण हो रहा है...',
        placeholder: 'ऑर्डर, डिलीवरी, SLA या समस्याओं के बारे में पूछें...',
        send: 'भेजें',
        sending: 'विश्लेषण हो रहा है...',
        examples: [
          'इस ऑर्डर की डिलीवरी और SLA स्थिति क्या है?',
          'इससे जुड़े PICK/PACK कार्य की स्थिति क्या है?',
          'अनसुलझी समस्या और सुरक्षित अगले चरण समझाइए.',
        ],
        error: 'फ्रंटलाइन AI सहायक तक पहुंच नहीं हो सकी.',
      }
    : language === 'te'
      ? {
          title: 'ఫ్రంట్లైన్ AI సహాయకుడు',
          description: 'కార్యాచరణ స్థితి మరియు అందుబాటులో ఉన్న రికార్డులను అర్థం చేసుకోండి. ఈ సహాయకుడు చర్యలు చేయదు లేదా పనికి నియామకం నిర్ధారించదు.',
          contextEyebrow: 'ఐచ్ఛిక సందర్భం',
          contextTitle: 'ఆర్డర్ లేదా ఎక్సెప్షన్ సూచనను జోడించండి',
          languageLabel: 'భాష',
          orderId: 'ఆర్డర్ ID',
          orderNumber: 'ఆర్డర్ నంబర్',
          exceptionId: 'ఎక్సెప్షన్ ID',
          startEyebrow: 'ప్రశ్నతో ప్రారంభించండి',
          emptyTitle: 'ఈ కార్యాచరణలో నేను ఎలా సహాయం చేయగలను?',
          loading: 'ధృవీకరించిన కార్యాచరణ రికార్డులను విశ్లేషిస్తున్నారు...',
          placeholder: 'ఆర్డర్లు, డెలివరీలు, SLA లేదా సమస్యల గురించి అడగండి...',
          send: 'పంపండి',
          sending: 'విశ్లేషిస్తున్నారు...',
          examples: [
            'ఈ ఆర్డర్ డెలివరీ మరియు SLA స్థితి ఏమిటి?',
            'సంబంధిత PICK/PACK పనుల స్థితి ఏమిటి?',
            'పరిష్కరించని ఎక్సెప్షన్ మరియు సురక్షిత తదుపరి చర్యలు వివరించండి.',
          ],
          error: 'ఫ్రంట్లైన్ AI సహాయకుని చేరుకోలేకపోయాము.',
        }
      : {
          title: 'Frontline AI Assistant',
          description: 'Understand operational status and available records. This assistant does not perform actions or confirm assignments.',
          contextEyebrow: 'OPTIONAL CONTEXT',
          contextTitle: 'Add order or exception reference',
          languageLabel: 'Language',
          orderId: 'Order ID',
          orderNumber: 'Order number',
          exceptionId: 'Exception ID',
          startEyebrow: 'START WITH A QUESTION',
          emptyTitle: 'How can I help with this operation?',
          loading: 'Analyzing verified operational records...',
          placeholder: 'Ask about an order, delivery, task, SLA, or exception...',
          send: 'Send',
          sending: 'Analyzing...',
          examples: [
            'What is the delivery and SLA status for this order?',
            'What is the status of the related PICK/PACK tasks?',
            'Explain the unresolved exception and safe next steps.',
          ],
          error: 'Unable to reach the Frontline AI Assistant.',
        }

  const voiceLabels = getVoiceLabels(language)

  function recognitionErrorMessage(error: VoiceRecognitionError): string {
    if (error === 'unsupported') return voiceLabels.unsupportedRecognition
    if (error === 'permission-denied') return voiceLabels.permissionDenied
    if (error === 'network') return voiceLabels.recognitionNetwork
    if (error === 'no-speech') return voiceLabels.recognitionNoSpeech
    if (error === 'empty') return voiceLabels.recognitionEmpty
    return voiceLabels.recognitionUnavailable
  }

  function toggleVoiceRecognition() {
    if (voiceListening) {
      recognitionRef.current?.stop()
      setVoiceListening(false)
      setVoiceInterim('')
      return
    }

    setVoiceError('')
    setVoiceInterim('')
    const controller = createSpeechRecognition({
      language,
      onListening: setVoiceListening,
      onResult: result => {
        setVoiceInterim(result.interimText)
        if (result.finalText) {
          setQuestion(previous => {
            const separator = previous && !previous.endsWith(' ') ? ' ' : ''
            return `${previous}${separator}${result.finalText}`.slice(0, 1500)
          })
        }
        if (!result.interimText && !result.finalText) {
          setVoiceError(voiceLabels.recognitionEmpty)
        }
      },
      onError: error => {
        setVoiceListening(false)
        setVoiceInterim('')
        setVoiceError(recognitionErrorMessage(error))
      },
      onEnd: () => {
        setVoiceListening(false)
        setVoiceInterim('')
      },
    })

    if (!controller.isSupported()) {
      setVoiceError(voiceLabels.unsupportedRecognition)
      return
    }

    recognitionRef.current = controller
    controller.start()
  }

  function toggleResponseSpeech() {
    if (voicePlaying) {
      stopSpeaking()
      setVoicePlaying(false)
      return
    }
    if (!response || !isSpeechSynthesisSupported()) {
      setVoiceError(voiceLabels.unsupportedSynthesis)
      return
    }

    setVoiceError('')
    void speakText(
      response.answer,
      response.language,
      () => setVoicePlaying(false),
      () => setVoicePlaying(false),
    ).then(started => {
      if (started) setVoicePlaying(true)
      else setVoiceError(voiceLabels.unsupportedSynthesis)
    })
  }

  async function submitQuestion(
    event?: FormEvent<HTMLFormElement>,
    suggestedQuestion?: string,
  ) {
    event?.preventDefault()
    const actualQuestion = (suggestedQuestion ?? question).trim()
    if (!actualQuestion || inFlight.current) return

    inFlight.current = true
    setLoading(true)
    setError('')
    setResponse(null)

    try {
      const result = await apiRequest<FrontlineResponse>('/api/frontline/ask', {
        method: 'POST',
        body: JSON.stringify({
          question: actualQuestion,
          language,
          order_id: orderId.trim() || null,
          order_number: orderNumber.trim() || null,
          exception_id: exceptionId.trim() || null,
        }),
      })
      setResponse(result)
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : ui.error,
      )
    } finally {
      inFlight.current = false
      setLoading(false)
    }
  }

  const examples = ui.examples

  return (
    <div className="page-content frontline-page">
      <div className="page-title">
        <span className="eyebrow">FRONTLINE / OPERATIONS</span>
        <h1>{ui.title}</h1>
        <p>{ui.description}</p>
      </div>

      {error && <div className="error-banner" role="alert">{error}</div>}

      <section className="frontline-context-card" aria-label="Optional operational context">
        <div className="frontline-context-heading">
          <div>
            <span className="eyebrow">{ui.contextEyebrow}</span>
            <h2>{ui.contextTitle}</h2>
          </div>
          <label className="frontline-language-selector">
            {ui.languageLabel}
            <select
              value={language}
              onChange={event => changeLanguage(event.target.value as 'en' | 'hi' | 'te')}
              aria-label="Frontline Assistant language"
            >
              <option value="en">English</option>
              <option value="hi">हिन्दी</option>
              <option value="te">తెలుగు</option>
            </select>
          </label>
        </div>
        <div className="frontline-context-grid">
          <label>
            {ui.orderId}
            <input
              value={orderId}
              onChange={event => setOrderId(event.target.value)}
              placeholder="Order UUID"
            />
          </label>
          <label>
            {ui.orderNumber}
            <input
              value={orderNumber}
              onChange={event => setOrderNumber(event.target.value)}
              placeholder="e.g. SYN-ORD-003909"
            />
          </label>
          <label>
            {ui.exceptionId}
            <input
              value={exceptionId}
              onChange={event => setExceptionId(event.target.value)}
              placeholder="Exception UUID"
            />
          </label>
        </div>
      </section>

      <section className="frontline-chat-card" aria-label="Frontline assistant chat">
        {!response && !loading && !error && (
          <div className="frontline-empty-state">
            <span className="eyebrow">{ui.startEyebrow}</span>
            <h2>{ui.emptyTitle}</h2>
            <div className="frontline-example-list">
              {examples.map(example => (
                <button
                  type="button"
                  key={example}
                  onClick={() => void submitQuestion(undefined, example)}
                >
                  {example}
                </button>
              ))}
            </div>
          </div>
        )}

        {loading && (
          <div className="frontline-loading" role="status">{ui.loading}</div>
        )}

        {response && (
          <article className="frontline-response" aria-label="Frontline assistant response">
            {formatFrontlineResponse(response.answer, response.language)
              .filter(section => ![
                'SOP Guidance Availability',
                'SOP मार्गदर्शन उपलब्धता',
                'SOP మార్గదర్శకత్వ లభ్యత',
              ].includes(section.heading))
              .map(section => (
                <section
                  className="frontline-response-section"
                  key={section.heading}
                >
                  <h3>{section.heading}</h3>
                  <p>{section.content}</p>
                </section>
              ))}

            {!response.sop_guidance_available && (
              <div className="frontline-sop-notice" role="status">
                <strong>
                  {response.language === 'hi'
                    ? 'SOP मार्गदर्शन उपलब्धता'
                    : response.language === 'te'
                      ? 'SOP మార్గదర్శకత్వ లభ్యత'
                      : 'SOP Guidance Availability'}
                </strong>
                <p>
                  {response.sop_guidance ??
                    (response.language === 'hi'
                      ? 'इस समस्या के लिए knowledge base में कोई स्वीकृत कंपनी SOP उपलब्ध नहीं है।'
                      : response.language === 'te'
                        ? 'ఈ సమస్యకు knowledge baseలో ఆమోదించబడిన కంపెనీ SOP ప్రస్తుతం అందుబాటులో లేదు.'
                        : 'No approved company SOP is currently available in the knowledge base for this issue.')}
                </p>
                <p>
                  {response.language === 'hi'
                    ? 'कोई भी सुझाव सामान्य मार्गदर्शन है, स्वीकृत कंपनी प्रक्रिया नहीं।'
                    : response.language === 'te'
                      ? 'ఏవైనా సూచనలు సాధారణ మార్గదర్శకం, ఆమోదించబడిన కంపెనీ విధానం కాదు.'
                      : 'Any suggested next steps are general guidance, not approved company procedure.'}
                </p>
              </div>
            )}

            {isSpeechSynthesisSupported() && (
              <button
                type="button"
                className="frontline-voice-response-button"
                onClick={toggleResponseSpeech}
                aria-label={voicePlaying ? voiceLabels.stopPlayback : voiceLabels.playResponse}
                title={voicePlaying ? voiceLabels.stopPlayback : voiceLabels.replayResponse}
              >
                {voicePlaying ? '■' : '🔊'}
                <span>
                  {voicePlaying ? voiceLabels.stopPlayback : voiceLabels.playResponse}
                </span>
              </button>
            )}

          </article>
        )}

        <form className="frontline-composer" onSubmit={submitQuestion}>
          <textarea
            value={question}
            onChange={event => setQuestion(event.target.value)}
            placeholder={ui.placeholder}
            rows={3}
            maxLength={1500}
            disabled={loading}
          />
          <div className="frontline-composer-actions">
            <button
              type="button"
              className={`frontline-mic-button ${voiceListening ? 'listening' : ''}`}
              onClick={toggleVoiceRecognition}
              disabled={loading}
              aria-label={voiceListening ? voiceLabels.stopListening : voiceLabels.startListening}
              title={voiceListening ? voiceLabels.stopListening : voiceLabels.startListening}
            >
              {voiceListening ? '■' : '🎙'}
            </button>
            <button type="submit" disabled={loading || !question.trim()}>
              {loading ? ui.sending : ui.send}
            </button>
          </div>
        </form>
        {voiceListening && (
          <div className="frontline-voice-status" role="status">
            {voiceLabels.listening}
            {voiceInterim ? ` ${voiceInterim}` : ''}
          </div>
        )}
        {voiceError && (
          <div className="frontline-voice-error" role="alert">{voiceError}</div>
        )}
        <p className="frontline-voice-privacy">{voiceLabels.privacyNotice}</p>
      </section>
    </div>
  )
}

export default FrontlineAssistant
