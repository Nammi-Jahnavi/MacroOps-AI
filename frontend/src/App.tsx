
import { useEffect, useRef, useState, type FormEvent } from 'react'
import PartnerDevelopment from './PartnerDevelopment'
import Copilot from './Copilot'
import FrontlineAssistant from './FrontlineAssistant'
import DeliveryManagement from './DeliveryManagement'
import Operations from './Operations'
import DataProvenanceNotice from './DataProvenanceNotice'
import {
  loadSLAMonitoringData,
  getSlaDeliveryLabel,
  getSlaOrderRowKey,
  matchRiskPredictionByOrderId,
  type SLAOrder,
  type SLARiskPredictionData,
} from './slaRisk'
import {
  createSpeechRecognition,
  type SpeechRecognitionController,
} from './voice/speechRecognition'
import {
  speakText,
  stopSpeaking,
  isSpeechSynthesisSupported,
} from './voice/speechSynthesis'
import {
  getVoiceLabels,
  type VoiceRecognitionError,
} from './voice/voiceTypes'
import './App.css'

const API_BASE_URL = 'http://localhost:8000'

type Page =
  | 'overview' | 'operations' | 'delivery-management' | 'sla' | 'exceptions'
  | 'rag' | 'frontline' | 'copilot' | 'learning' | 'safety'
  | 'customer' | 'wellbeing'

type NavItem = { id: Page; label: string; icon: string }
type NavGroup = { heading: string; items: NavItem[] }

type DashboardData = {
  total_orders: number
  pending_orders: number
  active_deliveries: number
  open_exceptions: number
  available_delivery_partners: number
  inventory_records: number
  total_deliveries: number
  total_delivery_partners: number
  available_inventory_units: number
  reserved_inventory_units: number
  zero_available_inventory_records: number
  sla_performance: {
    on_time_rate: number | null
    completed_deliveries: number
    on_time_completed_deliveries: number
    late_completed_deliveries: number
    at_risk_deliveries: number
    breached_deliveries: number
    sla_evaluable_completed_deliveries?: number
    unclassified_completed_deliveries?: number
    unclassified_deliveries?: number
  }
}

type ExceptionRecord = {
  exception_id: string
  order_id: string
  delivery_id?: string | null
  exception_type: string
  severity: string
  description: string
  exception_status: string
  detected_at: string
  resolved_at?: string | null
}

type ChatMessage = {
  id: number
  role: 'user' | 'assistant'
  content: string
}

const navigation: NavGroup[] = [
  {
    heading: 'WORKSPACE',
    items: [
      { id: 'overview', label: 'Overview', icon: '◫' },
      { id: 'operations', label: 'Operations', icon: '▦' },
      { id: 'sla', label: 'SLA Monitoring', icon: '◷' },
      { id: 'exceptions', label: 'Exceptions', icon: '⚑' },
    ],
  },
  {
    heading: 'INTELLIGENCE',
    items: [
      { id: 'rag', label: 'AI Assistant', icon: '✧' },
      { id: 'frontline', label: 'Frontline Assistant', icon: '◆' },
      { id: 'copilot', label: 'AI Copilot', icon: '⌘' },
    ],
  },
  {
    heading: 'PARTNER & DELIVERY OPERATIONS',
    items: [
      { id: 'learning', label: 'Learning Hub', icon: '▤' },
      { id: 'safety', label: 'Safety Learning', icon: '◇' },
      { id: 'customer', label: 'Customer Practice', icon: '◎' },
      { id: 'wellbeing', label: 'Wellbeing', icon: '♡' },
      { id: 'delivery-management', label: 'Delivery Management', icon: '↗' },
    ],
  },
]

async function apiRequest<T>(
  endpoint: string,
  options: RequestInit = {},
): Promise<T> {
  const url = `${API_BASE_URL}${endpoint}`
  const response = await fetch(url, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...options.headers,
    },
  })

  const responseText = await response.text()
  let data: unknown

  try {
    data = responseText ? JSON.parse(responseText) : {}
  } catch {
    data = { detail: responseText }
  }

  if (!response.ok) {
    const errorData = data && typeof data === 'object'
      ? data as { detail?: unknown; message?: unknown }
      : {}
    const detail = typeof errorData.detail === 'string'
      ? errorData.detail
      : typeof errorData.message === 'string'
        ? errorData.message
        : undefined

    console.error('[MacroOps API] Request failed', {
      url,
      status: response.status,
      statusText: response.statusText,
      response: data,
    })

    throw new Error(
      detail || `Request failed (${response.status} ${response.statusText})`,
    )
  }

  return data as T
}

/* -------------------------------------------------------
   AI RESPONSE FORMATTER
------------------------------------------------------- */

const NUMBER_WORDS: Record<string, number> = {
  zero: 0,
  one: 1,
  two: 2,
  three: 3,
  four: 4,
  five: 5,
  six: 6,
  seven: 7,
  eight: 8,
  nine: 9,
  ten: 10,
  eleven: 11,
  twelve: 12,
  thirteen: 13,
  fourteen: 14,
  fifteen: 15,
  sixteen: 16,
  seventeen: 17,
  eighteen: 18,
  nineteen: 19,
  twenty: 20,
  thirty: 30,
  forty: 40,
  fifty: 50,
  sixty: 60,
  seventy: 70,
  eighty: 80,
  ninety: 90,
}

const NUMBER_WORD_PATTERN =
  '(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)(?:[- ](?:one|two|three|four|five|six|seven|eight|nine))?'
const NUMBER_PATTERN = `(?:\\d+|${NUMBER_WORD_PATTERN})`

function parseMetricNumber(value: string): number | undefined {
  if (/^\d+$/.test(value)) {
    const number = Number(value)
    return Number.isSafeInteger(number) ? number : undefined
  }

  const words = value.toLowerCase().replace(/-/g, ' ').split(/\s+/)
  let total = 0

  for (const word of words) {
    const number = NUMBER_WORDS[word]
    if (number === undefined) return undefined
    total += number
  }

  return total
}

function extractMetric(
  content: string,
  patterns: RegExp[],
  zeroPatterns: RegExp[] = [],
): number | undefined {
  const values = new Set<number>()

  for (const pattern of patterns) {
    for (const match of content.matchAll(pattern)) {
      const value = parseMetricNumber(match[1])
      if (value !== undefined) values.add(value)
    }
  }

  for (const pattern of zeroPatterns) {
    if (pattern.test(content)) values.add(0)
  }

  return values.size === 1 ? [...values][0] : undefined
}

function renderAssistantResponse(content: string, language: 'en' | 'hi' | 'te' = 'en') {
  const cleanMarkdown = (value: string) =>
    value
      .replace(/^#{1,6}\s*/, '')
      .replace(/\*\*(.*?)\*\*/g, '$1')
      .replace(/__(.*?)__/g, '$1')
      .replace(/\*(.*?)\*/g, '$1')
      .replace(/`(.*?)`/g, '$1')
      .replace(/\\([#*_`])/g, '$1')
      .trim()

  const rawLines = content
    .replace(/\r\n/g, '\n')
    .split('\n')
    .map(line => line.trim())

  const headings = [
    'Summary',
    'Delivery Performance Overview',
    'Detailed Findings',
    'Key finding',
    'Operational Risks',
    'Recommended Actions',
    'सारांश',
    'डिलीवरी प्रदर्शन सारांश',
    'विस्तृत निष्कर्ष',
    'परिचालन जोखिम',
    'सुझाए गए अगले चरण',
    'సారాంశం',
    'డెలివరీ పనితీరు సారాంశం',
    'వివరణాత్మక కనుగొనులు',
    'కార్యాచరణ ప్రమాదాలు',
    'సూచించిన తదుపరి చర్యలు',
  ]

  // Combine standalone bold number markers with the following recommendation.
  const lines: string[] = []

  for (let i = 0; i < rawLines.length; i++) {
    const current = cleanMarkdown(rawLines[i])

    if (!current) {
      lines.push('')
      continue
    }

    const numberOnly = current.match(/^(\d+)[.)]?$/)

    let nextIndex = i + 1
    while (nextIndex < rawLines.length && !rawLines[nextIndex].trim()) {
      nextIndex++
    }

    if (numberOnly && rawLines[nextIndex]) {
      const next = cleanMarkdown(rawLines[nextIndex])

      if (next && !headings.some(
        heading => heading.toLowerCase() === next.toLowerCase(),
      )) {
        lines.push(`${numberOnly[1]}. ${next}`)
        i = nextIndex
        continue
      }
    }

    lines.push(current)
  }

  // Extract delivery performance metrics.
  const total = extractMetric(content, [
    new RegExp(`\\bout of\\s+(${NUMBER_PATTERN})\\s+(?:total\\s+)?(?:delivery\\s+)?records?\\b`, 'gi'),
    new RegExp(`\\btotal\\s+of\\s+(${NUMBER_PATTERN})\\s+(?:delivery\\s+)?records?\\b`, 'gi'),
    new RegExp(`\\btotal\\s+(?:delivery\\s+)?records?\\s*(?:is|are|:|=)?\\s*(${NUMBER_PATTERN})\\b`, 'gi'),
    new RegExp(`\\btotal\\s+deliveries\\s*(?:is|are|:|=)?\\s*(${NUMBER_PATTERN})\\b`, 'gi'),
    new RegExp(`\\b(${NUMBER_PATTERN})\\s+total\\s+deliveries\\b`, 'gi'),
    new RegExp(`\\b(${NUMBER_PATTERN})\\s+total\\s+(?:delivery\\s+)?records?\\b`, 'gi'),
    new RegExp(`\\btotal\\s+of\\s+(${NUMBER_PATTERN})\\s+deliveries\\b`, 'gi'),
    new RegExp(`\\btotal\\s+(?:number\\s+of\\s+)?deliveries\\s*(?:is|are|:|=)?\\s*(${NUMBER_PATTERN})\\b`, 'gi'),
    new RegExp(`\\b(${NUMBER_PATTERN})\\s+deliveries\\s+in total\\b`, 'gi'),
  ])

  const breached = extractMetric(content, [
    new RegExp(`\\bbreached\\s*[:=]\\s*(${NUMBER_PATTERN})\\b`, 'gi'),
    new RegExp(`\\b(${NUMBER_PATTERN})\\s+(?:(?:of\\s+(?:these|the)\\s+)?(?:(?:delivery|order)\\s+)?records?\\s+(?:have|has)\\s+experienced\\s+(?:an?\\s+)?(?:SLA\\s+)?breaches?)\\b`, 'gi'),
    new RegExp(`\\b(${NUMBER_PATTERN})\\s+(?:(?:of\\s+(?:these|the)\\s+)?(?:(?:delivery|order)\\s+)?(?:records?|deliveries|orders?)\\s+)?(?:(?:are|were|have|has|have been|has been|experienced\\s+(?:an?\\s+)?(?:SLA\\s+)?breach(?:es)?)\\s+)?(?:SLA\\s+)?breached\\b`, 'gi'),
    new RegExp(`\\b(${NUMBER_PATTERN})\\s+(?:delivery\\s+)?(?:SLA\\s+)?breaches\\b`, 'gi'),
  ])

  const atRisk = extractMetric(
    content,
    [
      new RegExp(`\\bat risk\\s*[:=]\\s*(${NUMBER_PATTERN})\\b`, 'gi'),
      new RegExp(`\\b(${NUMBER_PATTERN})\\s+(?:(?:(?:delivery|order)\\s+)?records?|deliveries|orders?)\\s+(?:(?:are|were|currently marked|flagged|classified)\\s+)?(?:marked\\s+as\\s+|flagged\\s+as\\s+|classified\\s+as\\s+)?at risk\\b`, 'gi'),
      new RegExp(`\\b(${NUMBER_PATTERN})\\s+deliveries?\\s+(?:(?:are|were)\\s+)?(?:flagged|classified|marked)\\s+as at risk\\b`, 'gi'),
    ],
    [
      /\bno\s+(?:(?:current|currently marked)\s+)?(?:deliveries|delivery records?|orders|records)\b.{0,60}\bat risk\b/i,
      /\bzero\s+(?:deliveries|delivery records?|orders|records)\b.{0,60}\bat risk\b/i,
      /\bno\s+(?:deliveries|delivery records?|orders|records)\s+(?:are|is|remain|remains)\s+(?:currently\s+)?at risk\b/i,
    ],
  )

  const onTime = extractMetric(content, [
    new RegExp(`\\bon[- ]time\\s*[:=]\\s*(${NUMBER_PATTERN})\\b`, 'gi'),
    new RegExp(`\\b(${NUMBER_PATTERN})\\s+(?:(?:(?:delivery|order)\\s+)?records?|deliveries|orders?)\\s+(?:is|are|remain|remains|was|were)\\s+(?:(?:currently|only)\\s+)?(?:(?:marked|classified)\\s+(?:as\\s+)?)?on[- ]time\\b`, 'gi'),
    new RegExp(`\\b(${NUMBER_PATTERN})\\s+deliveries?\\s+(?:are|remain|remains)\\s+(?:(?:currently|only)\\s+)?(?:(?:marked|classified)\\s+(?:as\\s+)?)?on[- ]time\\b`, 'gi'),
    new RegExp(`\\b(${NUMBER_PATTERN})\\s+(?:is|are|remain|remains)\\s+(?:(?:currently|only)\\s+)?on[- ]time\\b`, 'gi'),
    new RegExp(`\\b(${NUMBER_PATTERN})\\s+on[- ]time\\b`, 'gi'),
  ])

  const hasMetrics =
    total !== undefined &&
    breached !== undefined &&
    atRisk !== undefined &&
    onTime !== undefined

  const metricCards = hasMetrics && (
    <div className="response-metrics">
      <div className="response-metric">
        <strong>{total}</strong>
      <span>{language === 'hi' ? 'कुल डिलीवरी' : language === 'te' ? 'మొత్తం డెలివరీలు' : 'Total deliveries'}</span>
      </div>

      <div className="response-metric breached">
        <strong>{breached}</strong>
        <span>{language === 'hi' ? 'BREACHED' : language === 'te' ? 'BREACHED' : 'Breached'}</span>
      </div>

      <div className="response-metric">
        <strong>{atRisk}</strong>
        <span>{language === 'hi' ? 'AT_RISK' : language === 'te' ? 'AT_RISK' : 'At risk'}</span>
      </div>

      <div className="response-metric on-time">
        <strong>{onTime}</strong>
        <span>{language === 'hi' ? 'ON_TIME' : language === 'te' ? 'ON_TIME' : 'On time'}</span>
      </div>
    </div>
  )

  return (
    <div className="assistant-response">
      {metricCards}
      {lines.map((line, index) => {
        const isHeading = headings.some(
          heading => heading.toLowerCase() === line.toLowerCase(),
        )

        if (isHeading) {
          return (
            <h3 className="response-heading" key={index}>
              {line}
            </h3>
          )
        }

        // Numbered recommendations.
        const recommendation = line.match(/^(\d+)[.)]\s*(.+)$/)

        if (recommendation) {
          return (
            <div className="response-recommendation" key={index}>
              <span className="recommendation-number">
                {recommendation[1]}
              </span>
              <p>{recommendation[2]}</p>
            </div>
          )
        }

        if (!line) {
          return <div className="response-spacer" aria-hidden="true" key={index} />
        }

        // Ignore isolated formatting separators without removing response text.
        if (/^[-*_]+$/.test(line)) {
          return null
        }

        return (
          <p className="response-paragraph" key={index}>
            {line}
          </p>
        )
      })}
    </div>
  )
}

/* -------------------------------------------------------
   MAIN APPLICATION
------------------------------------------------------- */

function App() {
  const [activePage, setActivePage] = useState<Page>('overview')
  const [sidebarOpen, setSidebarOpen] = useState(true)
  const [connection, setConnection] = useState<'online' | 'offline'>('offline')

  const [dashboard, setDashboard] = useState<DashboardData | null>(null)
  const [orders, setOrders] = useState<SLAOrder[]>([])
  const [riskPredictions, setRiskPredictions] = useState<SLARiskPredictionData | null>(null)
  const [riskPredictionLoading, setRiskPredictionLoading] = useState(false)
  const [riskPredictionError, setRiskPredictionError] = useState('')
  const [exceptions, setExceptions] = useState<ExceptionRecord[]>([])

  const [loading, setLoading] = useState(false)
  const [refreshKey, setRefreshKey] = useState(0)
  const [pageError, setPageError] = useState('')
  const [stalePageData, setStalePageData] = useState(false)
  const [statusUpdateNotice, setStatusUpdateNotice] = useState('')
  const [loadedDataPages, setLoadedDataPages] = useState<Set<Page>>(new Set())
  const loadedDataPagesRef = useRef(new Set<Page>())
  const [updatingException, setUpdatingException] = useState<string | null>(null)
  const [creationOpen, setCreationOpen] = useState(false)
  const [creatingException, setCreatingException] = useState(false)
  const creatingExceptionRef = useRef(false)
  const [writeToken, setWriteToken] = useState('')
  const [creationSuccess, setCreationSuccess] = useState('')
  const [creationError, setCreationError] = useState('')
  const [creationValidation, setCreationValidation] = useState<Record<string, string>>({})
  const [exceptionDraft, setExceptionDraft] = useState({
    orderId: '',
    deliveryId: '',
    exceptionType: '',
    severity: 'MEDIUM',
    description: '',
  })

  const [chatInput, setChatInput] = useState('')
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [chatStarted, setChatStarted] = useState(false)
  const [asking, setAsking] = useState(false)
  const [ragLanguage, setRagLanguage] = useState<'en' | 'hi' | 'te'>('en')
  const [voiceListening, setVoiceListening] = useState(false)
  const [voiceInterim, setVoiceInterim] = useState('')
  const [voiceError, setVoiceError] = useState('')
  const [playingMessageId, setPlayingMessageId] = useState<number | null>(null)
  const askingRef = useRef(false)
  const recognitionRef = useRef<SpeechRecognitionController | null>(null)

  // Backend connection monitoring
  useEffect(() => {
    let active = true

    async function checkConnection() {
      try {
        await apiRequest('/health')
        if (active) setConnection('online')
      } catch {
        if (active) setConnection('offline')
      }
    }

    checkConnection()
    const interval = window.setInterval(checkConnection, 15000)

    return () => {
      active = false
      window.clearInterval(interval)
    }
  }, [])

  useEffect(() => () => {
    recognitionRef.current?.abort()
    stopSpeaking()
  }, [])

  // Load data whenever the selected page or refresh key changes
  useEffect(() => {
    let active = true

    async function loadPageData() {
      const page = activePage

      if (!['overview', 'sla', 'exceptions'].includes(page)) {
        return
      }

      setLoading(true)
      setPageError('')

      try {
        if (page === 'overview') {
          const data = await apiRequest<DashboardData>(
            '/api/dashboard/overview',
          )
          if (active) {
            setDashboard(data)
            loadedDataPagesRef.current.add(page)
            setLoadedDataPages(current => new Set(current).add(page))
            setStalePageData(false)
          }
        }

        if (page === 'sla') {
          if (active) {
            setRiskPredictionLoading(true)
            setRiskPredictionError('')
          }
          const data = await loadSLAMonitoringData(apiRequest)
          if (active) {
            setOrders(data.orders)
            setRiskPredictions(data.predictions)
            setRiskPredictionError(data.predictionError)
            setRiskPredictionLoading(false)
            loadedDataPagesRef.current.add(page)
            setLoadedDataPages(current => new Set(current).add(page))
            setStalePageData(false)
          }
        }

        if (page === 'exceptions') {
          const data = await apiRequest<{ exceptions: ExceptionRecord[] }>(
            '/api/exceptions/',
          )
          if (!Array.isArray(data.exceptions)) {
            throw new Error('Exceptions response is missing the exceptions list.')
          }
          if (active) {
            setExceptions(data.exceptions)
            loadedDataPagesRef.current.add(page)
            setLoadedDataPages(current => new Set(current).add(page))
            setStalePageData(false)
          }
        }
      } catch (error) {
        if (active) {
          setPageError(
            error instanceof Error ? error.message : 'Unable to load data.',
          )
          setStalePageData(loadedDataPagesRef.current.has(page))
          if (page === 'sla') {
            setRiskPredictionLoading(false)
            setRiskPredictions(null)
            setRiskPredictionError('')
          }
        }
      } finally {
        if (active) setLoading(false)
      }
    }

    loadPageData()

    return () => {
      active = false
    }
  }, [activePage, refreshKey])

  function navigate(page: Page) {
    setPageError('')
    setStalePageData(false)
    setStatusUpdateNotice('')
    setActivePage(page)
  }

  function refreshCurrentPage() {
    setStatusUpdateNotice('')
    setRefreshKey(previous => previous + 1)
  }

  // AI Assistant
  async function submitQuestion(input: string) {
    const question = input.trim()
    if (!question || askingRef.current) return

    askingRef.current = true
    setMessages(previous => [
      ...previous,
      { id: Date.now(), role: 'user', content: question },
    ])

    setChatInput('')
    setChatStarted(true)
    setAsking(true)

    try {
      const data = await apiRequest<{ answer?: unknown }>('/api/rag/ask', {
        method: 'POST',
        body: JSON.stringify({ question, language: ragLanguage }),
      })

      const answer = data.answer
      if (typeof answer !== 'string' || !answer.trim()) {
        console.error('[MacroOps AI] Invalid RAG response', {
          url: `${API_BASE_URL}/api/rag/ask`,
          response: data,
        })
        throw new Error('The RAG API response did not contain a valid answer.')
      }

      setMessages(previous => [
        ...previous,
        {
          id: Date.now() + 1,
          role: 'assistant',
          content: answer,
        },
      ])
    } catch (error) {
      console.error('[MacroOps AI] RAG request failed', {
        url: `${API_BASE_URL}/api/rag/ask`,
        question,
        error,
      })

      const errorMessage = error instanceof Error ? error.message : String(error)
      const isConnectionError = error instanceof TypeError

      setMessages(previous => [
        ...previous,
        {
          id: Date.now() + 1,
          role: 'assistant',
          content: isConnectionError
            ? `Could not reach the AI API at ${API_BASE_URL}. Check that FastAPI is running and allows this frontend origin. Details: ${errorMessage}`
            : `The AI request failed: ${errorMessage}`,
        },
      ])
    } finally {
      askingRef.current = false
      setAsking(false)
    }
  }

  function askQuestion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void submitQuestion(chatInput)
  }

  function startNewChat() {
    setMessages([])
    setChatInput('')
    setChatStarted(false)
    stopSpeaking()
    setPlayingMessageId(null)
  }

  function changeRagLanguage(language: 'en' | 'hi' | 'te') {
    recognitionRef.current?.abort()
    recognitionRef.current = null
    setVoiceListening(false)
    setVoiceInterim('')
    setVoiceError('')
    stopSpeaking()
    setPlayingMessageId(null)
    setRagLanguage(language)
  }

  function recognitionErrorMessage(error: VoiceRecognitionError): string {
    const labels = getVoiceLabels(ragLanguage)
    if (error === 'unsupported') return labels.unsupportedRecognition
    if (error === 'permission-denied') return labels.permissionDenied
    if (error === 'network') return labels.recognitionNetwork
    if (error === 'no-speech') return labels.recognitionNoSpeech
    if (error === 'empty') return labels.recognitionEmpty
    return labels.recognitionUnavailable
  }

  function toggleVoiceRecognition() {
    if (voiceListening) {
      recognitionRef.current?.stop()
      setVoiceListening(false)
      setVoiceInterim('')
      return
    }

    const labels = getVoiceLabels(ragLanguage)
    setVoiceError('')
    setVoiceInterim('')

    const controller = createSpeechRecognition({
      language: ragLanguage,
      onListening: setVoiceListening,
      onResult: result => {
        setVoiceInterim(result.interimText)
        if (result.finalText) {
          setChatInput(previous => {
            const separator = previous && !previous.endsWith(' ') ? ' ' : ''
            return `${previous}${separator}${result.finalText}`.slice(0, 1000)
          })
        }
        if (!result.interimText && !result.finalText) {
          setVoiceError(labels.recognitionEmpty)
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
      setVoiceError(labels.unsupportedRecognition)
      return
    }

    recognitionRef.current = controller
    controller.start()
  }

  function toggleResponseSpeech(message: ChatMessage) {
    if (playingMessageId === message.id) {
      stopSpeaking()
      setPlayingMessageId(null)
      return
    }

    if (!isSpeechSynthesisSupported()) {
      setVoiceError(getVoiceLabels(ragLanguage).unsupportedSynthesis)
      return
    }

    setVoiceError('')
    void speakText(
      message.content,
      ragLanguage,
      () => setPlayingMessageId(null),
      () => setPlayingMessageId(null),
    ).then(started => {
      if (started) setPlayingMessageId(message.id)
      else setVoiceError(getVoiceLabels(ragLanguage).unsupportedSynthesis)
    })
  }

  // Exception status update
  async function updateExceptionStatus(
    exceptionId: string,
    status: string,
  ) {
    setUpdatingException(exceptionId)
    setPageError('')
    setStatusUpdateNotice('')

    try {
      await apiRequest(
        `/api/exceptions/${exceptionId}/status?status=${status}`,
        {
          method: 'PATCH',
          headers: writeToken.trim()
            ? { Authorization: `Bearer ${writeToken.trim()}` }
            : {},
        },
      )
    } catch (error) {
      setPageError(
        error instanceof Error ? error.message : 'Unable to update exception.',
      )
      setUpdatingException(null)
      return
    }

    try {
      const data = await apiRequest<{ exceptions: ExceptionRecord[] }>(
        '/api/exceptions/',
      )

      if (!Array.isArray(data.exceptions)) {
        throw new Error('Exceptions response is missing the exceptions list.')
      }
      setExceptions(data.exceptions)
      loadedDataPagesRef.current.add('exceptions')
      setLoadedDataPages(current => new Set(current).add('exceptions'))
      setStalePageData(false)
    } catch (refreshError) {
      const message = refreshError instanceof Error
        ? refreshError.message
        : 'Unable to refresh exceptions.'
      setStalePageData(false)
      setStatusUpdateNotice(
        `Exception status updated successfully, but the exception list could not be refreshed: ${message} Previously loaded list data may be out of date.`,
      )
    } finally {
      setUpdatingException(null)
    }
  }

  function resetExceptionDraft() {
    setExceptionDraft({
      orderId: '',
      deliveryId: '',
      exceptionType: '',
      severity: 'MEDIUM',
      description: '',
    })
    setCreationValidation({})
  }

  async function createException(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (creatingExceptionRef.current) return

    const orderId = exceptionDraft.orderId.trim()
    const deliveryId = exceptionDraft.deliveryId.trim()
    const exceptionType = exceptionDraft.exceptionType.trim()
    const description = exceptionDraft.description.trim()
    const severity = exceptionDraft.severity
    const uuidPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
    const nextValidation: Record<string, string> = {}

    if (!orderId) nextValidation.orderId = 'Order ID is required.'
    else if (!uuidPattern.test(orderId)) nextValidation.orderId = 'Enter a valid order UUID.'
    if (deliveryId && !uuidPattern.test(deliveryId)) {
      nextValidation.deliveryId = 'Enter a valid delivery UUID.'
    }
    if (!exceptionType) nextValidation.exceptionType = 'Exception type is required.'
    else if (exceptionType.length > 50) {
      nextValidation.exceptionType = 'Exception type must be 50 characters or fewer.'
    }
    if (!description) nextValidation.description = 'Description is required.'
    if (!['LOW', 'MEDIUM', 'HIGH', 'CRITICAL'].includes(severity)) {
      nextValidation.severity = 'Select a valid severity.'
    }

    setCreationValidation(nextValidation)
    setCreationError('')
    setCreationSuccess('')
    if (Object.keys(nextValidation).length > 0) return

    setCreatingException(true)
    creatingExceptionRef.current = true
    try {
      const params = new URLSearchParams({
        order_id: orderId,
        exception_type: exceptionType,
        description,
        severity,
      })
      if (deliveryId) params.set('delivery_id', deliveryId)

      await apiRequest(
        `/api/exceptions/?${params.toString()}`,
        {
          method: 'POST',
          headers: writeToken.trim()
            ? { Authorization: `Bearer ${writeToken.trim()}` }
            : {},
        },
      )

      resetExceptionDraft()
      setCreationOpen(false)
      setCreationSuccess('Exception created successfully.')

      try {
        const data = await apiRequest<{ exceptions: ExceptionRecord[] }>(
          '/api/exceptions/',
        )
        if (!Array.isArray(data.exceptions)) {
          throw new Error('Exceptions response is missing the exceptions list.')
        }
        setExceptions(data.exceptions)
        loadedDataPagesRef.current.add('exceptions')
        setLoadedDataPages(current => new Set(current).add('exceptions'))
      } catch (refreshError) {
        setCreationSuccess(
          `Exception created successfully, but the exception list could not be refreshed: ${
            refreshError instanceof Error
              ? refreshError.message
              : 'Unable to refresh exceptions.'
          }`,
        )
      }
    } catch (error) {
      setCreationError(
        error instanceof Error ? error.message : 'Unable to create exception.',
      )
    } finally {
      setCreatingException(false)
      creatingExceptionRef.current = false
    }
  }

  const activeTitle =
    navigation.flatMap(group => group.items)
      .find(item => item.id === activePage)?.label ?? 'Overview'

  const slaPerformance = dashboard?.sla_performance
  const slaRateDetail = slaPerformance
    ? slaPerformance.sla_evaluable_completed_deliveries === undefined
      ? `${slaPerformance.on_time_completed_deliveries} of ${slaPerformance.completed_deliveries} completed on time`
      : `${slaPerformance.on_time_completed_deliveries} of ${slaPerformance.sla_evaluable_completed_deliveries} completed records with classifiable SLA timestamps`
        + (slaPerformance.unclassified_completed_deliveries
          ? ` · ${slaPerformance.unclassified_completed_deliveries} unclassified`
          : '')
    : 'Based on completed deliveries'
  const metrics = [
    {
      label: 'Total Orders',
      value: dashboard?.total_orders ?? '—',
      detail: 'Orders in the current record set',
      icon: '▤',
      color: 'blue',
    },
    {
      label: 'Total Deliveries',
      value: dashboard?.total_deliveries ?? '—',
      detail: 'Recorded delivery records',
      icon: '↗',
      color: 'green',
    },
    {
      label: 'SLA On-Time Rate',
      value: slaPerformance?.on_time_rate === null
        || slaPerformance?.on_time_rate === undefined
        ? '—'
        : `${slaPerformance.on_time_rate}%`,
      detail: slaRateDetail,
      icon: '◷',
      color: 'orange',
    },
    {
      label: 'SLA Breaches',
      value: slaPerformance?.breached_deliveries ?? '—',
      detail: slaPerformance
        ? `${slaPerformance.late_completed_deliveries} delivered late · ${slaPerformance.breached_deliveries - slaPerformance.late_completed_deliveries} overdue · ${slaPerformance.at_risk_deliveries} at risk`
          + (slaPerformance.unclassified_deliveries
            ? ` · ${slaPerformance.unclassified_deliveries} unclassified`
            : '')
        : 'Using promised and delivered timestamps',
      icon: '⚑',
      color: 'red',
    },
    {
      label: 'Open Exceptions',
      value: dashboard?.open_exceptions ?? '—',
      detail: 'Records currently marked OPEN',
      icon: '!',
      color: 'red',
    },
    {
      label: 'Available Partners',
      value: dashboard?.available_delivery_partners ?? '—',
      detail: dashboard
        ? `of ${dashboard.total_delivery_partners ?? '—'} recorded partners`
        : 'Stored availability status',
      icon: '◎',
      color: 'purple',
    },
    {
      label: 'Available Inventory Units',
      value: dashboard?.available_inventory_units ?? '—',
      detail: dashboard
        ? `${dashboard.reserved_inventory_units ?? '—'} reserved units · ${dashboard.inventory_records ?? '—'} inventory records`
        : 'Stored available and reserved quantities',
      icon: '▦',
      color: 'teal',
    },
    {
      label: 'Zero-Available Stock Records',
      value: dashboard?.zero_available_inventory_records ?? '—',
      detail: 'No reorder threshold is recorded',
      icon: '!',
      color: 'orange',
    },
  ]

  function renderOverview() {
    return (
      <div className="page-content">
        <section className="hero-section">
          <div className="hero-copy">
            <span className="eyebrow">EXECUTIVE BUSINESS SNAPSHOT</span>
            <h1>Business performance,<br />at a glance.</h1>
            <p>Key order, delivery, SLA, exception, partner, and inventory measures from current operational records.</p>
            <button className="primary-button" onClick={() => navigate('rag')}>
              <span>✧</span> Ask AI Assistant <span>↗</span>
            </button>
          </div>

          <div className="hero-visual">
            <div className="orbit orbit-one" />
            <div className="orbit orbit-two" />
            <div className="orbit orbit-three" />
            <div className="orbit-center">M</div>
            <div className="orbit-dot dot-one" />
            <div className="orbit-dot dot-two" />
            <div className="orbit-dot dot-three" />
            <div className="orbit-dot dot-four" />
          </div>
        </section>

        <div className="section-heading">
          <div>
            <span className="eyebrow">CURRENT STORED SNAPSHOT</span>
            <h2>Executive summary</h2>
          </div>
          <span className={`connection-pill ${connection}`}>
            <span className="status-dot" />
            {connection === 'online' ? 'API reachable' : 'API unavailable'}
          </span>
        </div>

        {pageError && <div className="error-banner" role="alert">{pageError}</div>}
        {stalePageData && (
          <div className="stale-data-banner" role="status">
            Refresh failed. Showing previously loaded data, which may be out of date.
          </div>
        )}

        <div className="metrics-grid">
          {metrics.map(metric => (
            <div className="metric-card" key={metric.label}>
              <div className={`metric-icon ${metric.color}`}>{metric.icon}</div>
              <span className="metric-label">{metric.label}</span>
              <strong className="metric-value">{metric.value}</strong>
              <small className="metric-detail">{metric.detail}</small>
            </div>
          ))}
        </div>

        <div className="section-heading workspace-heading">
          <div>
            <span className="eyebrow">YOUR WORKSPACE</span>
            <h2>Explore operations</h2>
          </div>
        </div>

        <div className="workspace-grid">
          <button className="workspace-card" onClick={() => navigate('sla')}>
            <span className="workspace-icon blue">◷</span>
            <strong>SLA Monitoring</strong>
            <p>Monitor promised delivery timelines and identify potential delays.</p>
            <span className="card-arrow">↗</span>
          </button>

          <button className="workspace-card" onClick={() => navigate('exceptions')}>
            <span className="workspace-icon red">⚑</span>
            <strong>Exception Management</strong>
            <p>Review operational issues and manage their resolution.</p>
            <span className="card-arrow">↗</span>
          </button>

          <button className="workspace-card" onClick={() => navigate('rag')}>
            <span className="workspace-icon purple">✧</span>
            <strong>AI Assistant</strong>
            <p>Ask questions and explore insights from operational records.</p>
            <span className="card-arrow">↗</span>
          </button>

          <button className="workspace-card" onClick={() => navigate('copilot')}>
            <span className="workspace-icon teal">⌘</span>
            <strong>AI Operations Copilot</strong>
            <p>Review evidence-based priorities across orders, SLA records, and exceptions.</p>
            <span className="card-arrow">↗</span>
          </button>
        </div>

        <section className="partner-banner">
          <div>
            <span className="eyebrow">PEOPLE-CENTERED OPERATIONS</span>
            <h2>Better support for delivery partners.</h2>
            <p>Learning, safety awareness, customer interaction practice, and voluntary wellbeing support.</p>
          </div>
          <button className="secondary-button" onClick={() => navigate('learning')}>
            Explore development <span>↗</span>
          </button>
        </section>
      </div>
    )
  }

  function renderSLA() {
    return (
      <div className="page-content">
        <div className="page-title">
          <span className="eyebrow">WORKSPACE / MONITORING</span>
          <h1>SLA Monitoring</h1>
          <p>Track delivery deadlines and identify orders that need attention.</p>
        </div>

        {pageError && <div className="error-banner" role="alert">{pageError}</div>}
        {stalePageData && (
          <div className="stale-data-banner" role="status">
            Refresh failed. Showing previously loaded data, which may be out of date.
          </div>
        )}

        <div className="table-card">
          <div className="table-heading">
            <div>
              <h2>Order delivery status</h2>
              <p>{orders.length} retrieved records</p>
            </div>
            <button className="refresh-button" onClick={refreshCurrentPage} disabled={loading}>
              {loading ? 'Refreshing...' : '↻ Refresh'}
            </button>
          </div>

          <div className="sla-model-notice">
            Experimental model trained on synthetic data. Scores are not calibrated production estimates.
          </div>
          {riskPredictionError && (
            <div className="sla-prediction-error" role="alert">
              Experimental prediction data unavailable: {riskPredictionError}
            </div>
          )}

          {loading ? (
            <div className="empty-state">Loading orders...</div>
          ) : pageError && !loadedDataPages.has('sla') ? (
            <div className="empty-state" role="status">Order records could not be loaded.</div>
          ) : orders.length === 0 ? (
            <div className="empty-state">No order records available.</div>
          ) : (
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Order</th>
                    <th>Order status</th>
                    <th>SLA status</th>
                    <th>Promised delivery</th>
                    <th>Time remaining</th>
                    <th>Experimental prediction</th>
                  </tr>
                </thead>
                <tbody>
                  {orders.map((order, index) => {
                    const prediction = riskPredictions
                      ? matchRiskPredictionByOrderId(riskPredictions.predictions, order.order_id)
                      : undefined

                    return (
                      <tr key={getSlaOrderRowKey(order, index)}>
                        <td>
                          <strong>{order.order_number}</strong>
                          <br />
                          <small>Delivery: {getSlaDeliveryLabel(order)}</small>
                        </td>
                        <td>{order.order_status}</td>
                        <td>
                          <span className={`status-tag ${order.sla_status?.toLowerCase().replaceAll('_', '-')}`}>
                            {order.sla_status}
                          </span>
                        </td>
                        <td>{order.promised_delivery_at ? new Date(order.promised_delivery_at).toLocaleString() : '—'}</td>
                        <td>
                          {order.minutes_remaining === null
                            ? '—'
                            : order.minutes_remaining < 0
                              ? `${Math.abs(order.minutes_remaining)} min overdue`
                              : `${order.minutes_remaining} min remaining`}
                        </td>
                        <td>
                          {riskPredictionLoading ? (
                            <span className="sla-prediction-loading">Loading prediction...</span>
                          ) : riskPredictionError ? (
                            <span className="sla-prediction-unavailable">Prediction unavailable</span>
                          ) : prediction ? (
                            <div className="sla-prediction-cell">
                              <strong className={prediction.predicted_breach ? 'predicted-breach' : 'predicted-on-time'}>
                                {prediction.predicted_breach ? 'Predicted breach' : 'Predicted on-time'}
                              </strong>
                              <span>
                                Experimental model score: {(prediction.breach_probability * 100).toFixed(1)}%
                              </span>
                              <span>
                                Predicted at: {new Date(prediction.prediction_timestamp).toLocaleString()}
                              </span>
                              {riskPredictions?.model_identifier && (
                                <span>Model: {riskPredictions.model_identifier}</span>
                              )}
                            </div>
                          ) : (
                            <span className="sla-prediction-unavailable">Prediction unavailable</span>
                          )}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    )
  }

  function renderExceptions() {
    return (
      <div className="page-content">
        <div className="page-title">
          <span className="eyebrow">WORKSPACE / ISSUE MANAGEMENT</span>
          <h1>Exception Management</h1>
          <p>Review, prioritize, and update operational exceptions.</p>
        </div>

        {pageError && <div className="error-banner" role="alert">{pageError}</div>}
        {stalePageData && (
          <div className="stale-data-banner" role="status">
            Refresh failed. Showing previously loaded data, which may be out of date.
          </div>
        )}
        {statusUpdateNotice && (
          <div className="success-banner" role="status">{statusUpdateNotice}</div>
        )}
        {creationSuccess && (
          <div className="success-banner" role="status">{creationSuccess}</div>
        )}
        {creationError && (
          <div className="error-banner" role="alert">{creationError}</div>
        )}

        <div className="write-access-control">
          <label className="partner-field">
            Local API write token
            <input
              type="password"
              autoComplete="new-password"
              maxLength={4096}
              value={writeToken}
              onChange={event => setWriteToken(event.target.value)}
              aria-describedby="write-access-help"
            />
          </label>
          <p id="write-access-help">
            Enter the backend-configured token to create or update exceptions.
            It is held in memory only and sent only with write requests.
          </p>
        </div>

        <section className="exception-create-card" aria-labelledby="create-exception-title">
          <button
            type="button"
            className="exception-create-toggle"
            aria-expanded={creationOpen}
            onClick={() => {
              setCreationOpen(current => !current)
              setCreationError('')
              setCreationSuccess('')
            }}
          >
            <span>
              <strong id="create-exception-title">Create exception</strong>
              <small>Record an operational issue for an existing order</small>
            </span>
            <span>{creationOpen ? '−' : '+'}</span>
          </button>
          {creationOpen && (
            <form className="exception-create-form" onSubmit={createException} noValidate>
              <label className="partner-field">
                Order ID
                <input
                  value={exceptionDraft.orderId}
                  onChange={event => setExceptionDraft(previous => ({
                    ...previous,
                    orderId: event.target.value,
                  }))}
                  placeholder="Existing order UUID"
                  disabled={creatingException}
                  aria-invalid={Boolean(creationValidation.orderId)}
                />
                <small>Use an existing order record UUID.</small>
                {creationValidation.orderId && (
                  <span className="field-error">{creationValidation.orderId}</span>
                )}
              </label>
              <label className="partner-field">
                Delivery ID (optional)
                <input
                  value={exceptionDraft.deliveryId}
                  onChange={event => setExceptionDraft(previous => ({
                    ...previous,
                    deliveryId: event.target.value,
                  }))}
                  placeholder="Existing delivery UUID"
                  disabled={creatingException}
                  aria-invalid={Boolean(creationValidation.deliveryId)}
                />
                <small>If supplied, it must belong to the order above.</small>
                {creationValidation.deliveryId && (
                  <span className="field-error">{creationValidation.deliveryId}</span>
                )}
              </label>
              <label className="partner-field">
                Exception type
                <input
                  value={exceptionDraft.exceptionType}
                  onChange={event => setExceptionDraft(previous => ({
                    ...previous,
                    exceptionType: event.target.value,
                  }))}
                  maxLength={50}
                  placeholder="For example: DELIVERY_DELAY"
                  disabled={creatingException}
                  aria-invalid={Boolean(creationValidation.exceptionType)}
                />
                {creationValidation.exceptionType && (
                  <span className="field-error">{creationValidation.exceptionType}</span>
                )}
              </label>
              <label className="partner-field">
                Severity
                <select
                  value={exceptionDraft.severity}
                  onChange={event => setExceptionDraft(previous => ({
                    ...previous,
                    severity: event.target.value,
                  }))}
                  disabled={creatingException}
                  aria-invalid={Boolean(creationValidation.severity)}
                >
                  <option value="LOW">LOW</option>
                  <option value="MEDIUM">MEDIUM</option>
                  <option value="HIGH">HIGH</option>
                  <option value="CRITICAL">CRITICAL</option>
                </select>
                {creationValidation.severity && (
                  <span className="field-error">{creationValidation.severity}</span>
                )}
              </label>
              <label className="partner-field exception-description-field">
                Description
                <textarea
                  value={exceptionDraft.description}
                  onChange={event => setExceptionDraft(previous => ({
                    ...previous,
                    description: event.target.value,
                  }))}
                  rows={3}
                  placeholder="Describe the operational issue..."
                  disabled={creatingException}
                  aria-invalid={Boolean(creationValidation.description)}
                />
                {creationValidation.description && (
                  <span className="field-error">{creationValidation.description}</span>
                )}
              </label>
              <div className="exception-create-actions">
                <button
                  type="button"
                  className="secondary-button"
                  disabled={creatingException}
                  onClick={() => {
                    resetExceptionDraft()
                    setCreationOpen(false)
                    setCreationError('')
                  }}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="primary-button small"
                  disabled={creatingException}
                >
                  {creatingException ? 'Creating...' : 'Create exception'}
                </button>
              </div>
            </form>
          )}
        </section>

        <div className="table-heading">
          <div>
            <h2>Operational exceptions</h2>
            <p>{exceptions.length} retrieved records</p>
          </div>
          <button className="refresh-button" onClick={refreshCurrentPage} disabled={loading}>
            {loading ? 'Refreshing...' : '↻ Refresh'}
          </button>
        </div>

        {loading ? (
          <div className="empty-state">Loading exceptions...</div>
        ) : pageError && !loadedDataPages.has('exceptions') ? (
          <div className="empty-state" role="status">Exception records could not be loaded.</div>
        ) : exceptions.length === 0 ? (
          <div className="empty-state">No exception records available.</div>
        ) : (
          <div className="exception-grid">
            {exceptions.map(exception => (
              <article className="exception-card" key={exception.exception_id}>
                <div className="exception-card-top">
                  <span className={`severity-tag ${exception.severity?.toLowerCase()}`}>
                    {exception.severity}
                  </span>
                  <span className="exception-status">{exception.exception_status}</span>
                </div>

                <h3>{exception.exception_type}</h3>
                <p>{exception.description}</p>

                <div className="exception-meta">
                  <span>Order ID: {exception.order_id}</span>
                  <span>
                    Detected: {exception.detected_at
                      ? new Date(exception.detected_at).toLocaleString()
                      : '—'}
                  </span>
                </div>

                <div className="exception-actions">
                  {exception.exception_status !== 'IN_PROGRESS' &&
                    exception.exception_status !== 'RESOLVED' && (
                      <button
                        className="secondary-button"
                        disabled={updatingException === exception.exception_id}
                        onClick={() => updateExceptionStatus(exception.exception_id, 'IN_PROGRESS')}
                      >
                        Start handling
                      </button>
                    )}

                  {exception.exception_status !== 'RESOLVED' && (
                    <button
                      className="primary-button small"
                      disabled={updatingException === exception.exception_id}
                      onClick={() => updateExceptionStatus(exception.exception_id, 'RESOLVED')}
                    >
                      {updatingException === exception.exception_id ? 'Updating...' : 'Mark resolved'}
                    </button>
                  )}
                </div>
              </article>
            ))}
          </div>
        )}
      </div>
    )
  }

  function renderAssistant() {
    const ui = ragLanguage === 'hi'
      ? {
          newChat: 'नई बातचीत',
          eyebrow: 'आपका संचालन सहायक',
          welcome: 'आज मैं आपकी कैसे मदद कर सकता हूं?',
          description: 'ऑर्डर, डिलीवरी और फुलफिलमेंट कार्यप्रणाली के संचालन डेटा के बारे में सवाल पूछें.',
          placeholder: 'ऑर्डर, डिलीवरी, SLA या समस्याओं के बारे में पूछें...',
          grounded: 'उपलब्ध संचालन रिकॉर्ड पर आधारित',
          disclaimer: 'AI-जेनरेटेड उत्तरों को स्रोत रिकॉर्ड के साथ सत्यापित करना चाहिए.',
          analyzing: 'संचालन डेटा का विश्लेषण हो रहा है...',
          authorUser: 'आप',
          sendMessage: 'संदेश भेजें',
          suggestions: [
            { icon: '◷', title: 'डिलीवरी प्रदर्शन', question: 'वर्तमान डिलीवरी प्रदर्शन का सारांश दें.' },
            { icon: '⚑', title: 'संचालन अपवाद', question: 'किन संचालन अपवादों पर तुरंत ध्यान देना है?' },
            { icon: '◎', title: 'पार्टनर प्रदर्शन', question: 'डिलीवरी पार्टनर प्रदर्शन का सारांश दें.' },
            { icon: '↗', title: 'SLA जोखिम विश्लेषण', question: 'कौन से ऑर्डर SLA पूरा करने में जोखिम में हैं?' },
          ],
        }
      : ragLanguage === 'te'
        ? {
            newChat: 'కొత్త చాట్',
            eyebrow: 'మీ కార్యాచరణ సహాయకుడు',
            welcome: 'ఈరోజు నేను మీకు ఎలా సహాయం చేయగలను?',
            description: 'ఆర్డర్లు, డెలివరీలు మరియు ఫుల్ఫిల్మెంట్ కార్యప్రణాళిక డేటా గురించి ప్రశ్నలు అడగండి.',
            placeholder: 'ఆర్డర్లు, డెలివరీలు, SLA లేదా సమస్యల గురించి అడగండి...',
            grounded: 'అందుబాటులో ఉన్న కార్యాచరణ రికార్డుల ఆధారంగా',
            disclaimer: 'AI రూపొందించిన సమాధానాలను మూల రికార్డులతో ధృవీకరించాలి.',
            analyzing: 'కార్యాచరణ డేటాను విశ్లేషిస్తున్నారు...',
            authorUser: 'మీరు',
            sendMessage: 'సందేశం పంపండి',
            suggestions: [
              { icon: '◷', title: 'డెలివరీ పనితీరు', question: 'ప్రస్తుత డెలివరీ పనితీరు సంగ్రహంగా చెప్పండి.' },
              { icon: '⚑', title: 'కార్యాచరణ సమస్యలు', question: 'ఏ కార్యాచరణ సమస్యలపై వెంటనే దృష్టి పెట్టాలి?' },
              { icon: '◎', title: 'పార్టనర్ పనితీరు', question: 'డెలివరీ పార్టనర్ పనితీరు సంగ్రహించండి.' },
              { icon: '↗', title: 'SLA ప్రమాద విశ్లేషణ', question: 'SLA ఆలస్యమయ్యే ప్రమాదంలో ఉన్న ఆర్డర్లు ఏవి?' },
            ],
          }
        : {
            newChat: 'New Chat',
            eyebrow: 'YOUR OPERATIONS ASSISTANT',
            welcome: 'How can I help you today?',
            description: "Ask questions, explore operational data, and understand what's happening across your fulfillment workflow.",
            placeholder: 'Ask about orders, deliveries, SLA, or exceptions...',
            grounded: 'Grounded in available operational records',
            disclaimer: 'AI-generated responses may need verification against source records.',
            analyzing: 'Analyzing operational data...',
            authorUser: 'You',
            sendMessage: 'Send message',
            suggestions: [
              { icon: '◷', title: 'Delivery performance', question: 'Give me an overview of current delivery performance.' },
              { icon: '⚑', title: 'Operational exceptions', question: 'Which operational exceptions need immediate attention?' },
              { icon: '◎', title: 'Partner performance', question: 'Summarize delivery partner performance.' },
              { icon: '↗', title: 'SLA risk analysis', question: 'Which orders are at risk of missing their SLA?' },
            ],
          }
    const voiceLabels = getVoiceLabels(ragLanguage)

    return (
      <section className="chat-page">
        <header className="chat-top-heading">
          <div className="chat-brand">
            <div className="chat-brand-icon">✧</div>
            <div>
              <h1>MacroOps AI</h1>
              <p>Operations Intelligence Assistant</p>
            </div>
          </div>
          <div className="chat-header-actions">
            <label className="chat-language-selector">
              Language
              <select
                value={ragLanguage}
                onChange={event => changeRagLanguage(event.target.value as 'en' | 'hi' | 'te')}
                aria-label="RAG Assistant language"
              >
                <option value="en">English</option>
                <option value="hi">हिन्दी</option>
                <option value="te">తెలుగు</option>
              </select>
            </label>
            <button className="new-chat-button" onClick={startNewChat}>
              <span>＋</span> {ui.newChat}
            </button>
          </div>
        </header>

        <div className={`chat-conversation ${chatStarted ? 'chat-active' : ''}`}>
          {!chatStarted ? (
            <div className="chat-welcome">
              <div className="chat-welcome-icon">✧</div>
              <span className="eyebrow">{ui.eyebrow}</span>
              <h2>{ui.welcome}</h2>
              <p>{ui.description}</p>

              <div className="chat-suggestions">
                {ui.suggestions.map(item => (
                  <button
                    key={item.title}
                    className="chat-suggestion"
                    onClick={() => void submitQuestion(item.question)}
                    disabled={asking}
                  >
                    <span className="suggestion-icon">{item.icon}</span>
                    <span className="suggestion-text">
                      <strong>{item.title}</strong>
                      <small>{item.question}</small>
                    </span>
                    <span className="suggestion-arrow">↗</span>
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="chat-messages">
              {messages.map(message => (
                <div className={`chat-message ${message.role === 'user' ? 'user-message' : 'ai-message'}`} key={message.id}>
                  {message.role === 'assistant' && <div className="message-avatar">✧</div>}
                  <div className="message-content">
                    <span className="message-author">{message.role === 'user' ? ui.authorUser : 'MacroOps AI'}</span>
                    <div className="message-bubble">
                      {message.role === 'assistant'
                        ? renderAssistantResponse(message.content, ragLanguage)
                        : message.content}
                    </div>
                    {message.role === 'assistant' && (
                      <button
                        type="button"
                        className="voice-response-button"
                        onClick={() => toggleResponseSpeech(message)}
                        aria-label={
                          playingMessageId === message.id
                            ? voiceLabels.stopPlayback
                            : voiceLabels.playResponse
                        }
                        title={
                          playingMessageId === message.id
                            ? voiceLabels.stopPlayback
                            : voiceLabels.replayResponse
                        }
                      >
                        {playingMessageId === message.id ? '■' : '🔊'}
                        <span>
                          {playingMessageId === message.id
                            ? voiceLabels.stopPlayback
                            : voiceLabels.playResponse}
                        </span>
                      </button>
                    )}
                  </div>
                </div>
              ))}

              {asking && (
                <div className="chat-message ai-message">
                  <div className="message-avatar">✧</div>
                  <div className="message-content">
                    <span className="message-author">MacroOps AI</span>
                    <div className="message-bubble thinking-bubble">
                      <span className="thinking-dot" />
                      <span className="thinking-dot" />
                      <span className="thinking-dot" />
                      <span className="thinking-text">{ui.analyzing}</span>
                    </div>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>

        <div className="chat-composer-area">
          <form className="chat-composer" onSubmit={askQuestion}>
            <textarea
              value={chatInput}
              onChange={event => setChatInput(event.target.value)}
              onKeyDown={event => {
                if (event.key === 'Enter' && !event.shiftKey) {
                  event.preventDefault()
                  event.currentTarget.form?.requestSubmit()
                }
              }}
              placeholder={ui.placeholder}
              rows={2}
              maxLength={1000}
              disabled={asking}
            />
            <div className="chat-composer-footer">
              <span>{ui.grounded}</span>
              <div className="chat-composer-actions">
                <button
                  type="button"
                  className={`voice-mic-button ${voiceListening ? 'listening' : ''}`}
                  onClick={toggleVoiceRecognition}
                  disabled={asking}
                  aria-label={voiceListening ? voiceLabels.stopListening : voiceLabels.startListening}
                  title={voiceListening ? voiceLabels.stopListening : voiceLabels.startListening}
                >
                  {voiceListening ? '■' : '🎙'}
                </button>
                <button type="submit" className="chat-send-button" disabled={asking || !chatInput.trim()} aria-label={ui.sendMessage}>
                  {asking ? '···' : '↑'}
                </button>
              </div>
            </div>
            {voiceListening && (
              <div className="voice-status" role="status">
                {voiceLabels.listening}
                {voiceInterim ? ` ${voiceInterim}` : ''}
              </div>
            )}
            {voiceError && (
              <div className="voice-error" role="alert">{voiceError}</div>
            )}
          </form>
          <p className="voice-privacy-notice">{voiceLabels.privacyNotice}</p>
          <p className="chat-disclaimer">{ui.disclaimer}</p>
        </div>
      </section>
    )
  }

  function renderPage() {
    switch (activePage) {
      case 'overview':
        return renderOverview()
      case 'operations':
        return <Operations apiRequest={apiRequest} />
      case 'delivery-management':
        return <DeliveryManagement apiRequest={apiRequest} />
      case 'sla':
        return renderSLA()
      case 'exceptions':
        return renderExceptions()
      case 'rag':
        return renderAssistant()
      case 'frontline':
        return <FrontlineAssistant apiRequest={apiRequest} />
      case 'copilot':
        return <Copilot apiRequest={apiRequest} />
      case 'learning':
        return <PartnerDevelopment module="learning" apiRequest={apiRequest} />
      case 'safety':
        return <PartnerDevelopment module="safety" apiRequest={apiRequest} />
      case 'customer':
        return <PartnerDevelopment module="customer" apiRequest={apiRequest} />
      case 'wellbeing':
        return <PartnerDevelopment module="wellbeing" apiRequest={apiRequest} />
      default:
        return renderOverview()
    }
  }

  return (
    <div className={`app-shell ${sidebarOpen ? '' : 'sidebar-collapsed'}`}>
      <aside className="sidebar">
        <div className="sidebar-brand">
          <div className="brand-mark">M</div>
          {sidebarOpen && (
            <div className="brand-text">
              <strong>MacroOps</strong>
              <span>INTELLIGENCE</span>
            </div>
          )}
        </div>

        <div className="sidebar-workspace">
          {sidebarOpen ? (
            <>
              <span className="workspace-label">WORKSPACE</span>
              <strong>Operations Team</strong>
            </>
          ) : (
            <span className="collapsed-workspace">OT</span>
          )}
        </div>

        <nav className="sidebar-nav">
          {navigation.map(group => (
            <div className="nav-group" key={group.heading}>
              {sidebarOpen && <span className="nav-heading">{group.heading}</span>}
              {group.items.map(item => (
                <button
                  key={item.id}
                  className={`nav-item ${activePage === item.id ? 'active' : ''}`}
                  onClick={() => navigate(item.id)}
                  aria-label={item.label}
                  title={!sidebarOpen ? item.label : undefined}
                  type="button"
                >
                  <span className="nav-icon">{item.icon}</span>
                  {sidebarOpen && <span className="nav-label">{item.label}</span>}
                  {activePage === item.id && <span className="nav-active-indicator" />}
                </button>
              ))}
            </div>
          ))}
        </nav>

        <div className="sidebar-footer">
          <div className="sidebar-status">
            <span className={`status-dot ${connection}`} />
            {sidebarOpen && <span>{connection === 'online' ? 'API reachable' : 'API unavailable'}</span>}
          </div>
          {sidebarOpen && <span className="sidebar-version">MACROOPS AI · MVP</span>}
        </div>
      </aside>

      <main className="main-area">
        <header className="topbar">
          <div className="topbar-left">
            <button className="menu-toggle" onClick={() => setSidebarOpen(!sidebarOpen)} aria-label="Toggle navigation" type="button">
              ☰
            </button>
            <span className="breadcrumb">Workspace</span>
            <span className="breadcrumb-divider">/</span>
            <span className="breadcrumb-current">{activeTitle}</span>
          </div>
          <div className="topbar-right">
            <span className="topbar-indicator">
              <span className={`status-dot ${connection}`} />
              {connection === 'online' ? 'API reachable' : 'API unavailable'}
            </span>
            <div className="topbar-avatar">M</div>
          </div>
        </header>

        <div className={`page-container ${activePage === 'rag' ? 'assistant-container' : ''}`}>
          {activePage === 'frontline' && (
            <DataProvenanceNotice
              pageLabel={activeTitle}
            />
          )}
          {renderPage()}
        </div>
      </main>
    </div>
  )
}

export default App
