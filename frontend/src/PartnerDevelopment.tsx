import { useEffect, useRef, useState } from 'react'

export type PartnerDevelopmentModule =
  | 'learning'
  | 'safety'
  | 'customer'
  | 'wellbeing'

type ApiRequest = <T>(
  endpoint: string,
  options?: RequestInit,
) => Promise<T>

type PartnerDevelopmentProps = {
  module: PartnerDevelopmentModule
  apiRequest: ApiRequest
}

type LearningResource = {
  resource_id: string
  title: string
  description: string
  category: string
  learning_content: string
  difficulty_level: string
  estimated_duration_minutes: number | null
}

type SafetyScenario = {
  scenario_id: string
  title: string
  situation: string
  question: string
  category: string
  difficulty_level: string
}

type CustomerScenario = SafetyScenario & {
  customer_message: string
}

type WellbeingResource = {
  resource_id: string
  title: string
  description: string
  category: string
  content: string
  estimated_reading_time: number
}

type SafetyChoice = {
  value: string
  label: string
  reflection: string
}

type CustomerResponseTemplate = {
  id: string
  label: string
  response: string
}

type LearningLocalState = {
  bookmarks: Set<string>
  completed: Set<string>
  notice: string
}

type PracticeLocalState = {
  safetyChoicesByScenario: Record<string, string>
  customerDrafts: Record<string, string>
  customerTemplateSelections: Record<string, string>
  customerReviews: Record<string, boolean>
  customerChecks: Record<string, Record<string, boolean>>
  notice: string
}

const LEARNING_BOOKMARKS_STORAGE_KEY = 'macroops.learningHub.bookmarks.v1'
const LEARNING_COMPLETED_STORAGE_KEY = 'macroops.learningHub.completed.v1'
const PRACTICE_STORAGE_KEY = 'macroops.partnerPractice.v1'

const safetyChoices: SafetyChoice[] = [
  {
    value: 'pause',
    label: 'Pause and assess immediate safety',
    reflection: 'You chose to assess risk before acting. Re-read the situation and decide on the safest practical next step.',
  },
  {
    value: 'support',
    label: 'Seek appropriate support',
    reflection: 'Seeking support can help when a situation is unclear. Consider immediate safety first, then identify the appropriate support.',
  },
  {
    value: 'continue',
    label: 'Continue without pausing to assess',
    reflection: 'Consider whether pausing to check for hazards could reduce risk before continuing.',
  },
]

const customerReviewItems = [
  {
    id: 'acknowledge',
    label: 'I acknowledged the customer’s concern.',
    suggestion: 'Consider opening by recognizing the concern in a calm, direct way.',
  },
  {
    id: 'respectful',
    label: 'I kept the response respectful and professional.',
    suggestion: 'Review the wording for anything that could sound dismissive or argumentative.',
  },
  {
    id: 'next-step',
    label: 'I offered a clear, practical next step.',
    suggestion: 'Add a specific action you can take or information you can check.',
  },
  {
    id: 'realistic',
    label: 'I avoided promises outside my control.',
    suggestion: 'Avoid guarantees; explain what you can do next and what you can confirm.',
  },
]

const customerResponseTemplates: CustomerResponseTemplate[] = [
  {
    id: 'delayed-delivery',
    label: 'Delayed delivery',
    response: 'I’m sorry this is taking longer than expected, and I understand this may be inconvenient. I’ll check the details I can access and share what I can confirm. If I cannot resolve this directly, I’ll use the appropriate established support channel.',
  },
  {
    id: 'frustrated-customer',
    label: 'Frustrated or angry customer',
    response: 'I understand this is frustrating, and I’m sorry for the difficulty. I want to help with what I can verify. I’ll check the details and explain the next step I can take.',
  },
  {
    id: 'missing-incorrect-items',
    label: 'Missing or incorrect items',
    response: 'I’m sorry an item appears to be missing or incorrect. I can check the details available to me and use the appropriate established support channel to ask what can be confirmed. I cannot promise a replacement, refund, or other outcome.',
  },
  {
    id: 'communication-difficulties',
    label: 'Communication difficulties',
    response: 'I want to make sure I understand you correctly. Could you repeat or write the key detail? If available, I can use a translation aid or ask the appropriate support channel for help.',
  },
  {
    id: 'operational-support',
    label: 'Requesting operational support',
    response: 'I cannot confirm this on my own. I’ll use the appropriate established support channel to share the details I can verify and ask for guidance. I cannot promise a particular outcome or timing.',
  },
]

function emptyPracticeLocalState(): PracticeLocalState {
  return {
    safetyChoicesByScenario: {},
    customerDrafts: {},
    customerTemplateSelections: {},
    customerReviews: {},
    customerChecks: {},
    notice: '',
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function readPracticeStringMap(
  value: unknown,
  isValid: (entry: string) => boolean,
) {
  const result: Record<string, string> = {}
  let invalid = !isRecord(value)
  if (!isRecord(value)) return { result, invalid }

  for (const [key, entry] of Object.entries(value)) {
    if (
      key.trim() &&
      key.length <= 200 &&
      typeof entry === 'string' &&
      isValid(entry)
    ) {
      result[key] = entry
    } else {
      invalid = true
    }
  }
  return { result, invalid }
}

function readPracticeBooleanMap(value: unknown) {
  const result: Record<string, boolean> = {}
  let invalid = !isRecord(value)
  if (!isRecord(value)) return { result, invalid }

  for (const [key, entry] of Object.entries(value)) {
    if (key.trim() && key.length <= 200 && typeof entry === 'boolean') {
      result[key] = entry
    } else {
      invalid = true
    }
  }
  return { result, invalid }
}

function readPracticeChecks(value: unknown) {
  const result: Record<string, Record<string, boolean>> = {}
  let invalid = !isRecord(value)
  if (!isRecord(value)) return { result, invalid }

  const validCheckIds = new Set(customerReviewItems.map(item => item.id))
  for (const [scenarioId, checks] of Object.entries(value)) {
    if (!scenarioId.trim() || scenarioId.length > 200 || !isRecord(checks)) {
      invalid = true
      continue
    }

    const savedChecks: Record<string, boolean> = {}
    for (const [checkId, checked] of Object.entries(checks)) {
      if (validCheckIds.has(checkId) && typeof checked === 'boolean') {
        savedChecks[checkId] = checked
      } else {
        invalid = true
      }
    }
    result[scenarioId] = savedChecks
  }
  return { result, invalid }
}

function readPracticeLocalState(): PracticeLocalState {
  const emptyState = emptyPracticeLocalState()
  if (typeof window === 'undefined') return emptyState

  let storedValue: string | null
  try {
    storedValue = window.localStorage.getItem(PRACTICE_STORAGE_KEY)
  } catch {
    return {
      ...emptyState,
      notice: 'Browser storage is unavailable. Practice choices will last only for this visit.',
    }
  }
  if (storedValue === null) return emptyState

  let parsedValue: unknown
  try {
    parsedValue = JSON.parse(storedValue)
  } catch {
    return {
      ...emptyState,
      notice: 'Saved practice data could not be read and was ignored.',
    }
  }
  if (!isRecord(parsedValue)) {
    return {
      ...emptyState,
      notice: 'Saved practice data had an unsupported format and was ignored.',
    }
  }

  const validSafetyChoices = new Set(safetyChoices.map(choice => choice.value))
  const validTemplates = new Set(customerResponseTemplates.map(item => item.id))
  const safety = readPracticeStringMap(
    parsedValue.safetyChoicesByScenario,
    value => validSafetyChoices.has(value),
  )
  const drafts = readPracticeStringMap(
    parsedValue.customerDrafts,
    value => value.length <= 3000,
  )
  const templates = readPracticeStringMap(
    parsedValue.customerTemplateSelections,
    value => validTemplates.has(value),
  )
  const reviews = readPracticeBooleanMap(parsedValue.customerReviews)
  const checks = readPracticeChecks(parsedValue.customerChecks)
  const hasInvalidData = [
    safety.invalid,
    drafts.invalid,
    templates.invalid,
    reviews.invalid,
    checks.invalid,
  ].some(Boolean)

  return {
    safetyChoicesByScenario: safety.result,
    customerDrafts: drafts.result,
    customerTemplateSelections: templates.result,
    customerReviews: reviews.result,
    customerChecks: checks.result,
    notice: hasInvalidData
      ? 'Some invalid saved practice data was ignored.'
      : '',
  }
}

function persistPracticeLocalState(state: PracticeLocalState) {
  if (typeof window === 'undefined') {
    return 'Browser storage is unavailable. Practice choices will last only for this visit.'
  }

  try {
    const savedState = {
      safetyChoicesByScenario: state.safetyChoicesByScenario,
      customerDrafts: state.customerDrafts,
      customerTemplateSelections: state.customerTemplateSelections,
      customerReviews: state.customerReviews,
      customerChecks: state.customerChecks,
    }
    window.localStorage.setItem(PRACTICE_STORAGE_KEY, JSON.stringify(savedState))
    return ''
  } catch {
    return 'Browser storage is unavailable. Practice choices will last only for this visit.'
  }
}

const wellbeingExercises = [
  {
    title: 'A short breathing and relaxation break',
    steps: [
      'Pause somewhere safe and comfortable if you can.',
      'Let your shoulders soften and breathe normally. If it feels comfortable, allow the out-breath to be unhurried.',
      'Stop at any time and return to your usual breathing if this does not feel helpful.',
    ],
  },
  {
    title: 'Pause after a difficult delivery situation',
    steps: [
      'When it is safe to pause, take a moment before moving to the next task.',
      'Notice your surroundings and relax your hands or shoulders if they feel tense.',
      'Choose one practical next step; use an established support channel if you need help.',
    ],
  },
  {
    title: 'Manage a demanding workload one step at a time',
    steps: [
      'Pause briefly and identify the next immediate task.',
      'Separate what needs attention now from what can wait, using applicable official guidance.',
      'If the workload or priorities feel unsafe or unclear, consider seeking appropriate human support.',
    ],
  },
  {
    title: 'Reset before continuing',
    steps: [
      'Take a short pause in a safe place if possible.',
      'Check your surroundings and what you need for the next step.',
      'Continue only when it feels safe to do so; it is okay to pause longer or seek support.',
    ],
  },
  {
    title: 'When things start to feel overwhelming',
    steps: [
      'Notice that you are feeling overwhelmed without judging yourself.',
      'If safe, pause or step away from the immediate situation.',
      'Consider contacting a trusted person or an appropriate established human support channel. For immediate danger, follow applicable official procedures and local emergency services.',
    ],
  },
]

function readStoredResourceIds(storageKey: string) {
  if (typeof window === 'undefined') {
    return { ids: new Set<string>(), notice: '' }
  }

  let storedValue: string | null
  try {
    storedValue = window.localStorage.getItem(storageKey)
  } catch {
    return {
      ids: new Set<string>(),
      notice: 'Browser storage is unavailable. Learning choices will last only for this visit.',
    }
  }

  if (storedValue === null) return { ids: new Set<string>(), notice: '' }

  let parsedValue: unknown
  try {
    parsedValue = JSON.parse(storedValue)
  } catch {
    return {
      ids: new Set<string>(),
      notice: 'Some saved learning choices could not be read and were ignored.',
    }
  }

  if (!Array.isArray(parsedValue)) {
    return {
      ids: new Set<string>(),
      notice: 'Some saved learning choices had an unsupported format and were ignored.',
    }
  }

  const ids = new Set<string>()
  let invalidEntryFound = false
  for (const value of parsedValue) {
    if (typeof value === 'string' && value.trim() && value.length <= 200) {
      ids.add(value)
    } else {
      invalidEntryFound = true
    }
  }

  return {
    ids,
    notice: invalidEntryFound
      ? 'Some invalid saved learning choices were ignored.'
      : '',
  }
}

function readLearningLocalState(): LearningLocalState {
  const bookmarks = readStoredResourceIds(LEARNING_BOOKMARKS_STORAGE_KEY)
  const completed = readStoredResourceIds(LEARNING_COMPLETED_STORAGE_KEY)
  const notices = Array.from(new Set([bookmarks.notice, completed.notice].filter(Boolean)))
  return {
    bookmarks: bookmarks.ids,
    completed: completed.ids,
    notice: notices.join(' '),
  }
}

function persistResourceIds(storageKey: string, ids: Set<string>) {
  if (typeof window === 'undefined') {
    return 'Browser storage is unavailable. Learning choices will last only for this visit.'
  }

  try {
    window.localStorage.setItem(storageKey, JSON.stringify(Array.from(ids)))
    return ''
  } catch {
    return 'Browser storage is unavailable. Learning choices will last only for this visit.'
  }
}

function errorMessage(error: unknown, fallback: string) {
  return error instanceof Error ? error.message : fallback
}

function PartnerDevelopment({
  module,
  apiRequest,
}: PartnerDevelopmentProps) {
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)
  const [staleModuleData, setStaleModuleData] = useState(false)
  const loadedModules = useRef(new Set<PartnerDevelopmentModule>())
  const [learningResources, setLearningResources] = useState<LearningResource[]>([])
  const [safetyScenarios, setSafetyScenarios] = useState<SafetyScenario[]>([])
  const [customerScenarios, setCustomerScenarios] = useState<CustomerScenario[]>([])
  const [wellbeingResources, setWellbeingResources] = useState<WellbeingResource[]>([])
  const [learningSearch, setLearningSearch] = useState('')
  const [learningCategory, setLearningCategory] = useState('All categories')
  const [learningDifficulty, setLearningDifficulty] = useState('All levels')
  const [learningView, setLearningView] = useState<'all' | 'bookmarked'>('all')
  const [learningLocalState, setLearningLocalState] =
    useState<LearningLocalState>(readLearningLocalState)
  const [learningAnnouncement, setLearningAnnouncement] = useState('')
  const [practiceState, setPracticeState] = useState<PracticeLocalState>(
    readPracticeLocalState,
  )
  const [customerTemplateAnnouncements, setCustomerTemplateAnnouncements] =
    useState<Record<string, string>>({})

  useEffect(() => {
    let active = true

    async function loadModuleData() {
      setLoading(true)
      setError('')

      try {
        if (module === 'learning') {
          const data = await apiRequest<{ resources: LearningResource[] }>(
            '/api/learning-resources/',
          )
          if (!Array.isArray(data.resources)) {
            throw new Error('Learning resource response is missing the resources list.')
          }
          if (active) {
            setLearningResources(data.resources)
            loadedModules.current.add(module)
            setStaleModuleData(false)
          }
        } else if (module === 'safety') {
          const data = await apiRequest<{ scenarios: SafetyScenario[] }>(
            '/api/safety-scenarios/',
          )
          if (!Array.isArray(data.scenarios)) {
            throw new Error('Safety scenario response is missing the scenarios list.')
          }
          if (active) {
            setSafetyScenarios(data.scenarios)
            loadedModules.current.add(module)
            setStaleModuleData(false)
          }
        } else if (module === 'customer') {
          const data = await apiRequest<{ scenarios: CustomerScenario[] }>(
            '/api/customer-interactions/',
          )
          if (!Array.isArray(data.scenarios)) {
            throw new Error('Customer interaction response is missing the scenarios list.')
          }
          if (active) {
            setCustomerScenarios(data.scenarios)
            loadedModules.current.add(module)
            setStaleModuleData(false)
          }
        } else {
          const data = await apiRequest<{ resources: WellbeingResource[] }>(
            '/api/wellbeing/resources/',
          )
          if (!Array.isArray(data.resources)) {
            throw new Error('Wellbeing resource response is missing the resources list.')
          }
          if (active) {
            setWellbeingResources(data.resources)
            loadedModules.current.add(module)
            setStaleModuleData(false)
          }
        }
      } catch (requestError) {
        if (active) {
          setError(errorMessage(requestError, 'Unable to load this module.'))
          setStaleModuleData(loadedModules.current.has(module))
        }
      } finally {
        if (active) setLoading(false)
      }
    }

    loadModuleData()

    return () => {
      active = false
    }
  }, [apiRequest, module, refreshKey])

  function renderHeader(title: string, description: string) {
    return (
      <div className="page-title">
        <span className="eyebrow">PARTNER DEVELOPMENT</span>
        <h1>{title}</h1>
        <p>{description}</p>
      </div>
    )
  }

  function renderError() {
    return (
      <>
        {error && <div className="error-banner" role="alert">{error}</div>}
        {staleModuleData && (
          <div className="stale-data-banner" role="status">
            Refresh failed. Previously loaded content may be out of date.
          </div>
        )}
      </>
    )
  }

  function renderRefreshButton() {
    return (
      <button
        className="secondary-button"
        type="button"
        onClick={() => setRefreshKey(value => value + 1)}
        disabled={loading}
      >
        {loading ? 'Loading...' : '↻ Refresh'}
      </button>
    )
  }

  function toggleLearningResource(resource: LearningResource, field: 'bookmarks' | 'completed') {
    const updatedIds = new Set(learningLocalState[field])
    const wasMarked = updatedIds.has(resource.resource_id)
    if (wasMarked) {
      updatedIds.delete(resource.resource_id)
    } else {
      updatedIds.add(resource.resource_id)
    }

    const storageKey = field === 'bookmarks'
      ? LEARNING_BOOKMARKS_STORAGE_KEY
      : LEARNING_COMPLETED_STORAGE_KEY
    const notice = persistResourceIds(storageKey, updatedIds)
    setLearningLocalState({
      ...learningLocalState,
      [field]: updatedIds,
      notice,
    })
    setLearningAnnouncement(notice
      ? `${resource.title} updated for this visit only because browser storage is unavailable.`
      : field === 'bookmarks'
        ? `${resource.title} ${wasMarked ? 'removed from' : 'added to'} your local bookmarks.`
        : `${resource.title} ${wasMarked ? 'completion acknowledgement undone' : 'marked complete locally'}.`)
  }

  function updatePracticeState(
    update: (previous: PracticeLocalState) => PracticeLocalState,
  ) {
    const updatedState = update(practiceState)
    const nextState = {
      ...updatedState,
      notice: persistPracticeLocalState(updatedState),
    }
    setPracticeState(nextState)
  }

  function clearSavedPractice() {
    try {
      window.localStorage.removeItem(PRACTICE_STORAGE_KEY)
      setPracticeState(emptyPracticeLocalState())
    } catch {
      setPracticeState({
        ...emptyPracticeLocalState(),
        notice: 'Saved practice data could not be cleared from browser storage.',
      })
    }
  }

  function renderPracticeStorageNotice() {
    const hasSavedPractice = Object.entries(practiceState).some(
      ([key, value]) => key !== 'notice' && (
        isRecord(value) ? Object.keys(value).length > 0 : false
      ),
    )

    return (
      <>
        <p className="partner-inline-message scenario-disclaimer" role="status">
          {practiceState.notice || 'Practice choices, drafts, and self-checks are saved only in this browser. Nothing is sent to the backend.'}
        </p>
        {hasSavedPractice && (
          <button
            className="secondary-button"
            type="button"
            onClick={clearSavedPractice}
          >
            Clear saved practice
          </button>
        )}
      </>
    )
  }

  function renderLearning() {
    const categories = Array.from(
      new Set(learningResources.map(resource => resource.category)),
    ).sort()
    const difficulties = Array.from(
      new Set(learningResources.map(resource => resource.difficulty_level)),
    ).sort()
    const query = learningSearch.trim().toLowerCase()
    const visibleResources = learningResources.filter(resource => {
      const matchesSearch = !query ||
        `${resource.title} ${resource.description} ${resource.learning_content}`
          .toLowerCase()
          .includes(query)
      const matchesCategory =
        learningCategory === 'All categories' ||
        resource.category === learningCategory
      const matchesDifficulty =
        learningDifficulty === 'All levels' ||
        resource.difficulty_level === learningDifficulty
      const matchesView =
        learningView === 'all' || learningLocalState.bookmarks.has(resource.resource_id)
      return matchesSearch && matchesCategory && matchesDifficulty && matchesView
    })
    const availableResourceIds = new Set(learningResources.map(resource => resource.resource_id))
    const hasUnavailableSavedResources = [
      ...learningLocalState.bookmarks,
      ...learningLocalState.completed,
    ].some(resourceId => !availableResourceIds.has(resourceId))

    return (
      <div className="page-content partner-development-page">
        {renderHeader(
          'Learning Hub',
          'Browse and open the available learning resources at your own pace.',
        )}
        {renderError()}
        <section className="wellbeing-notice">
          <span className="eyebrow">LEARNING RECOMMENDATIONS</span>
          <p>
            The existing recommendation service only provides partner-specific
            results. General recommendations are not available through the current API.
          </p>
        </section>
        <p className="partner-inline-message scenario-disclaimer learning-local-notice">
          Bookmarks and completion acknowledgements are stored only in this browser.
          A local completion acknowledgement is not verified training completion or an
          official company record.
        </p>
        {learningLocalState.notice && (
          <p className="partner-inline-message scenario-disclaimer" role="status">
            {learningLocalState.notice}
          </p>
        )}
        {!loading && !error && hasUnavailableSavedResources && (
          <p className="partner-inline-message scenario-disclaimer" role="status">
            Saved choices for resources no longer available are safely ignored.
          </p>
        )}
        <p className="learning-announcement" role="status" aria-live="polite">
          {learningAnnouncement}
        </p>

        <div className="section-heading partner-section-heading">
          <div>
            <span className="eyebrow">AVAILABLE RESOURCES</span>
            <h2>{learningResources.length} learning resources</h2>
          </div>
          {renderRefreshButton()}
        </div>
        <div className="learning-filters">
          <label className="partner-field">
            Resource view
            <select
              value={learningView}
              onChange={event => setLearningView(
                event.target.value === 'bookmarked' ? 'bookmarked' : 'all',
              )}
            >
              <option value="all">All resources</option>
              <option value="bookmarked">Bookmarked resources</option>
            </select>
          </label>
          <label className="partner-field">
            Search resources
            <input
              type="search"
              value={learningSearch}
              onChange={event => setLearningSearch(event.target.value)}
              placeholder="Search title, description, or content"
            />
          </label>
          <label className="partner-field">
            Category
            <select
              value={learningCategory}
              onChange={event => setLearningCategory(event.target.value)}
            >
              <option>All categories</option>
              {categories.map(category => <option key={category}>{category}</option>)}
            </select>
          </label>
          <label className="partner-field">
            Difficulty
            <select
              value={learningDifficulty}
              onChange={event => setLearningDifficulty(event.target.value)}
            >
              <option>All levels</option>
              {difficulties.map(level => <option key={level}>{level}</option>)}
            </select>
          </label>
        </div>

        {loading ? (
          <div className="empty-state">Loading learning resources...</div>
        ) : visibleResources.length === 0 ? (
          <div className="empty-state">
            {learningResources.length === 0
              ? 'No learning resources are currently available.'
              : learningView === 'bookmarked' &&
                  !learningResources.some(resource => learningLocalState.bookmarks.has(resource.resource_id))
                ? 'No bookmarked resources yet.'
              : 'No resources match these filters.'}
          </div>
        ) : (
          <div className="partner-card-grid">
            {visibleResources.map(resource => (
              <article className="partner-card" key={resource.resource_id}>
                <span className="eyebrow">{resource.category}</span>
                <h3>{resource.title}</h3>
                <p>{resource.description}</p>
                <div className="partner-tags">
                  <span>{resource.difficulty_level}</span>
                  {resource.estimated_duration_minutes != null && (
                    <span>{resource.estimated_duration_minutes} min</span>
                  )}
                  {learningLocalState.completed.has(resource.resource_id) && (
                    <span className="learning-completed-tag">Completed locally</span>
                  )}
                </div>
                <div className="learning-resource-actions">
                  <button
                    className="secondary-button"
                    type="button"
                    aria-label={`${learningLocalState.bookmarks.has(resource.resource_id) ? 'Remove bookmark for' : 'Bookmark'} ${resource.title}`}
                    aria-pressed={learningLocalState.bookmarks.has(resource.resource_id)}
                    onClick={() => toggleLearningResource(resource, 'bookmarks')}
                  >
                    {learningLocalState.bookmarks.has(resource.resource_id)
                      ? 'Remove bookmark'
                      : 'Bookmark'}
                  </button>
                  <button
                    className="secondary-button"
                    type="button"
                    aria-label={`${learningLocalState.completed.has(resource.resource_id) ? 'Undo completion for' : 'Mark complete locally'} ${resource.title}`}
                    aria-pressed={learningLocalState.completed.has(resource.resource_id)}
                    onClick={() => toggleLearningResource(resource, 'completed')}
                  >
                    {learningLocalState.completed.has(resource.resource_id)
                      ? 'Undo completion'
                      : 'Mark complete'}
                  </button>
                </div>
                <details className="resource-details">
                  <summary>Open learning resource</summary>
                  <p>{resource.learning_content}</p>
                </details>
              </article>
            ))}
          </div>
        )}
      </div>
    )
  }

  function renderSafety() {
    return (
      <div className="page-content partner-development-page">
        {renderHeader(
          'Safety Learning',
          'Read each scenario and choose an approach to reflect on safe decision-making.',
        )}
        {renderError()}
        <section className="safety-guidance" aria-labelledby="safety-guidance-title">
          <h2 id="safety-guidance-title">Safety comes before delivery speed</h2>
          <ol>
            <li><strong>STOP:</strong> Do not continue into an unsafe situation.</li>
            <li><strong>ASSESS:</strong> Consider your immediate surroundings and hazards.</li>
            <li><strong>SEEK SUPPORT:</strong> Use the appropriate established operational or emergency support channel.</li>
          </ol>
          <p>
            This is general educational guidance, not emergency instruction. Official
            company SOPs and emergency contacts are not available in this application.
            Follow applicable official procedures and local emergency services.
          </p>
        </section>
        <div className="partner-inline-message scenario-disclaimer">
          Scenario choices are saved only in this browser. The scenario API does not
          provide verified answer choices or scenario-specific guidance; this exercise
          is voluntary reflection, not a score or official answer.
        </div>
        {renderPracticeStorageNotice()}
        <div className="section-heading partner-section-heading">
          <div>
            <span className="eyebrow">PRACTICE SCENARIOS</span>
            <h2>{safetyScenarios.length} scenarios</h2>
          </div>
          {renderRefreshButton()}
        </div>
        {loading ? (
          <div className="empty-state">Loading safety scenarios...</div>
        ) : safetyScenarios.length === 0 ? (
          <div className="empty-state">No safety scenarios are currently available.</div>
        ) : (
          <div className="partner-card-grid">
            {safetyScenarios.map(scenario => {
            const selectedChoice =
              practiceState.safetyChoicesByScenario[scenario.scenario_id]
              const reflection = safetyChoices.find(
                choice => choice.value === selectedChoice,
              )?.reflection
              return (
                <article className="partner-card scenario-card" key={scenario.scenario_id}>
                  <span className="eyebrow">
                    {scenario.category} · {scenario.difficulty_level}
                  </span>
                  <h3>{scenario.title}</h3>
                  <div className="scenario-copy">
                    <strong>Situation</strong>
                    <p>{scenario.situation}</p>
                  </div>
                  <div className="scenario-copy">
                    <strong>Question</strong>
                    <p>{scenario.question}</p>
                  </div>
                  <div className="scenario-guidance">
                    <strong>Practical check</strong>
                    <p>
                      Use the situation details to identify immediate hazards, consider
                      whether it is safe to stay or move away, and decide what established
                      support is appropriate. Follow official procedures for real incidents.
                    </p>
                  </div>
                  <fieldset className="scenario-answer-options">
                    <legend>What would you consider doing first?</legend>
                    {safetyChoices.map(choice => (
                      <label className="scenario-choice" key={choice.value}>
                        <input
                          type="radio"
                          name={`safety-${scenario.scenario_id}`}
                          value={choice.value}
                          checked={selectedChoice === choice.value}
                          onChange={() => updatePracticeState(previous => ({
                            ...previous,
                            safetyChoicesByScenario: {
                              ...previous.safetyChoicesByScenario,
                              [scenario.scenario_id]: choice.value,
                            },
                          }))}
                        />
                        <span>{choice.label}</span>
                      </label>
                    ))}
                  </fieldset>
                  {reflection && (
                    <div className="scenario-reflection" role="status">
                      <strong>Reflection</strong>
                      <p>{reflection}</p>
                      <p>
                        Compare your choice with the scenario details. Prioritize safety
                        over delivery speed and use applicable official procedures.
                      </p>
                    </div>
                  )}
                </article>
              )
            })}
          </div>
        )}
      </div>
    )
  }

  function renderCustomer() {
    return (
      <div className="page-content partner-development-page">
        {renderHeader(
          'Customer Interaction Practice',
          'Draft a response to each difficult customer situation and review it with a self-check.',
        )}
        {renderError()}
        <p className="partner-inline-message scenario-disclaimer">
          General communication suggestions, not official company policy. Drafts and
          self-checks are saved only in this browser. Avoid entering real customer
          details; nothing is sent to the backend.
        </p>
        {renderPracticeStorageNotice()}
        <div className="section-heading partner-section-heading">
          <div>
            <span className="eyebrow">PRACTICE SCENARIOS</span>
            <h2>{customerScenarios.length} scenarios</h2>
          </div>
          {renderRefreshButton()}
        </div>
        {loading ? (
          <div className="empty-state">Loading customer interaction scenarios...</div>
        ) : customerScenarios.length === 0 ? (
          <div className="empty-state">
            No customer interaction scenarios are currently available.
          </div>
        ) : (
          <div className="partner-card-grid">
            {customerScenarios.map(scenario => {
              const checks = practiceState.customerChecks[scenario.scenario_id] ?? {}
              const reviewShown = practiceState.customerReviews[scenario.scenario_id] ?? false
              return (
                <article className="partner-card scenario-card" key={scenario.scenario_id}>
                  <span className="eyebrow">
                    {scenario.category} · {scenario.difficulty_level}
                  </span>
                  <h3>{scenario.title}</h3>
                  <div className="scenario-copy">
                    <strong>Situation</strong>
                    <p>{scenario.situation}</p>
                  </div>
                  <div className="customer-message">
                    <strong>Customer message</strong>
                    <p>{scenario.customer_message}</p>
                  </div>
                  <div className="scenario-copy">
                    <strong>Your task</strong>
                    <p>{scenario.question}</p>
                  </div>
                  <label className="partner-field customer-template">
                    Choose a response suggestion for this scenario
                    <select
                      aria-label={`Response suggestion for ${scenario.title}`}
                      value={practiceState.customerTemplateSelections[scenario.scenario_id] ?? ''}
                      onChange={event => {
                        const template = customerResponseTemplates.find(
                          item => item.id === event.target.value,
                        )
                        if (!template) return
                        updatePracticeState(previous => ({
                          ...previous,
                          customerTemplateSelections: {
                            ...previous.customerTemplateSelections,
                            [scenario.scenario_id]: template.id,
                          },
                          customerDrafts: {
                            ...previous.customerDrafts,
                            [scenario.scenario_id]: template.response,
                          },
                          customerReviews: {
                            ...previous.customerReviews,
                            [scenario.scenario_id]: false,
                          },
                        }))
                        setCustomerTemplateAnnouncements(previous => ({
                          ...previous,
                          [scenario.scenario_id]: `${template.label} suggestion added to the draft. You can edit it before using it.`,
                        }))
                      }}
                    >
                      <option value="">Select a general suggestion</option>
                      {customerResponseTemplates.map(template => (
                        <option key={template.id} value={template.id}>
                          {template.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <p className="partner-inline-message template-context">
                    Choose the suggestion that best fits this scenario, then review and
                    adapt it to what you can verify.
                  </p>
                  <p className="template-announcement" role="status" aria-live="polite">
                    {customerTemplateAnnouncements[scenario.scenario_id] ?? ''}
                  </p>
                  <label className="partner-field customer-draft">
                    Draft your response
                    <textarea
                      value={practiceState.customerDrafts[scenario.scenario_id] ?? ''}
                      onChange={event => {
                        const value = event.target.value
                        updatePracticeState(previous => ({
                          ...previous,
                          customerDrafts: {
                            ...previous.customerDrafts,
                            [scenario.scenario_id]: value,
                          },
                          customerReviews: {
                            ...previous.customerReviews,
                            [scenario.scenario_id]: false,
                          },
                        }))
                      }}
                      maxLength={3000}
                      rows={4}
                      placeholder="Write what you would say to the customer..."
                    />
                  </label>
                  <button
                    className="primary-button"
                    type="button"
                    disabled={!(practiceState.customerDrafts[scenario.scenario_id] ?? '').trim()}
                    onClick={() => updatePracticeState(previous => ({
                      ...previous,
                      customerReviews: {
                        ...previous.customerReviews,
                        [scenario.scenario_id]: true,
                      },
                    }))}
                  >
                    Review my draft
                  </button>
                  {reviewShown && (
                    <div className="practice-review" role="status">
                      <strong>Self-review</strong>
                      <p>Check your draft against these communication points:</p>
                      {customerReviewItems.map(item => (
                        <label className="scenario-choice" key={item.id}>
                          <input
                            type="checkbox"
                            checked={checks[item.id] ?? false}
                            onChange={event => updatePracticeState(previous => ({
                              ...previous,
                              customerChecks: {
                                ...previous.customerChecks,
                                [scenario.scenario_id]: {
                                  ...checks,
                                  [item.id]: event.target.checked,
                                },
                              },
                            }))}
                          />
                          <span>{item.label}</span>
                        </label>
                      ))}
                      <ul>
                        {customerReviewItems
                          .filter(item => !checks[item.id])
                          .map(item => <li key={item.id}>{item.suggestion}</li>)}
                      </ul>
                      <p className="response-template">
                        Possible structure: acknowledge the concern, state a practical
                        next step, and avoid promising an outcome you cannot control.
                      </p>
                    </div>
                  )}
                </article>
              )
            })}
          </div>
        )}
      </div>
    )
  }

  function renderWellbeing() {
    const categories = Array.from(
      new Set(wellbeingResources.map(resource => resource.category)),
    ).sort()

    return (
      <div className="page-content partner-development-page">
        {renderHeader(
          'Wellbeing Support',
          'Explore voluntary wellbeing resources at your own pace.',
        )}
        {renderError()}
        <section className="wellbeing-notice">
          <span className="eyebrow">VOLUNTARY SUPPORT</span>
          <p>
            Resources are available without registration. This module does not collect
            check-ins or connect wellbeing information to operational performance metrics.
          </p>
          <p>
            The optional exercises below are general suggestions, not official company
            guidance, counselling, or emergency services. Skip or stop at any time. No
            personal details or exercise history are collected.
          </p>
        </section>
        <section className="wellbeing-exercises" aria-labelledby="wellbeing-exercises-title">
          <h2 id="wellbeing-exercises-title">Optional practical exercises</h2>
          <p>Choose any exercise to read it. You do not need to complete or record anything.</p>
          {wellbeingExercises.map(exercise => (
            <details className="wellbeing-exercise" key={exercise.title}>
              <summary>{exercise.title}</summary>
              <ol>
                {exercise.steps.map(step => <li key={step}>{step}</li>)}
              </ol>
            </details>
          ))}
        </section>
        <div className="section-heading partner-section-heading">
          <div>
            <span className="eyebrow">AVAILABLE SUPPORT</span>
            <h2>{wellbeingResources.length} resources</h2>
          </div>
          {renderRefreshButton()}
        </div>
        {loading ? (
          <div className="empty-state">Loading wellbeing resources...</div>
        ) : wellbeingResources.length === 0 ? (
          <div className="empty-state">No wellbeing resources are currently available.</div>
        ) : (
          <div className="partner-card-grid">
            {wellbeingResources.map(resource => (
              <article className="partner-card" key={resource.resource_id}>
                <span className="eyebrow">{resource.category}</span>
                <h3>{resource.title}</h3>
                <p>{resource.description}</p>
                <span className="partner-tag">
                  {resource.estimated_reading_time} min read
                </span>
                <details className="resource-details">
                  <summary>Open resource</summary>
                  <p>{resource.content}</p>
                </details>
              </article>
            ))}
          </div>
        )}
        {categories.length > 0 && (
          <p className="partner-inline-message">
            Resource categories: {categories.join(', ')}
          </p>
        )}
      </div>
    )
  }

  switch (module) {
    case 'learning':
      return renderLearning()
    case 'safety':
      return renderSafety()
    case 'customer':
      return renderCustomer()
    case 'wellbeing':
      return renderWellbeing()
  }
}

export default PartnerDevelopment
