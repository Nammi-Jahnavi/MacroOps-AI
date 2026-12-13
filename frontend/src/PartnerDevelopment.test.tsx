import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import PartnerDevelopment from './PartnerDevelopment'
import App from './App'

const safetyScenario = {
  scenario_id: 'safety-1',
  title: 'Unsafe roadside conditions',
  situation: 'You notice a hazard near the delivery location.',
  question: 'What would you consider before proceeding?',
  category: 'Road safety',
  difficulty_level: 'Beginner',
}

const customerScenario = {
  ...safetyScenario,
  scenario_id: 'customer-1',
  title: 'Customer reports a delayed delivery',
  situation: 'The delivery is taking longer than expected.',
  question: 'How would you respond?',
  category: 'Delivery communication',
  customer_message: 'I have been waiting longer than expected.',
}

const learningResources = [
  {
    resource_id: 'learning-1',
    title: 'Safe delivery basics',
    description: 'Practical reminders for a delivery shift.',
    category: 'SAFETY',
    learning_content: 'Check the route and surroundings before proceeding.',
    difficulty_level: 'BEGINNER',
    estimated_duration_minutes: 8,
  },
  {
    resource_id: 'learning-2',
    title: 'Clear customer updates',
    description: 'Communicate clearly when plans change.',
    category: 'CUSTOMER_SERVICE',
    learning_content: 'Use confirmed information and avoid unsupported promises.',
    difficulty_level: 'INTERMEDIATE',
    estimated_duration_minutes: 12,
  },
]

const wellbeingResource = {
  resource_id: 'wellbeing-1',
  title: 'Taking a pause',
  description: 'A short optional reflection.',
  category: 'GENERAL',
  content: 'Take a moment at your own pace.',
  estimated_reading_time: 2,
}

const responseTemplates = [
  {
    id: 'delayed-delivery',
    label: 'Delayed delivery',
    expected: 'taking longer than expected',
  },
  {
    id: 'frustrated-customer',
    label: 'Frustrated or angry customer',
    expected: 'this is frustrating',
  },
  {
    id: 'missing-incorrect-items',
    label: 'Missing or incorrect items',
    expected: 'appears to be missing or incorrect',
  },
  {
    id: 'communication-difficulties',
    label: 'Communication difficulties',
    expected: 'understand you correctly',
  },
  {
    id: 'operational-support',
    label: 'Requesting operational support',
    expected: 'cannot confirm this on my own',
  },
]

describe('Partner Development safety and customer practice', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
    window.localStorage.clear()
  })

  it('saves safety reflection in this browser without submitting it', async () => {
    const apiRequest = vi.fn().mockResolvedValue({ scenarios: [safetyScenario] })
    const { unmount } = render(
      <PartnerDevelopment module="safety" apiRequest={apiRequest} />,
    )

    expect(await screen.findByRole('heading', { name: 'Safety Learning' })).toBeInTheDocument()
    expect(screen.getByText('Safety comes before delivery speed')).toBeInTheDocument()
    expect(screen.getAllByRole('listitem')[0]).toHaveTextContent(
      'STOP: Do not continue into an unsafe situation.',
    )
    expect(screen.getAllByRole('listitem')[1]).toHaveTextContent(
      'ASSESS: Consider your immediate surroundings and hazards.',
    )
    expect(screen.getAllByRole('listitem')[2]).toHaveTextContent(
      'SEEK SUPPORT: Use the appropriate established operational or emergency support channel.',
    )
    expect(screen.getByText(/Official company SOPs and emergency contacts are not available/)).toBeInTheDocument()
    expect(screen.getByText(/Practical check/)).toBeInTheDocument()

    fireEvent.click(screen.getByLabelText('Pause and assess immediate safety'))
    expect(await screen.findByText(/You chose to assess risk before acting/)).toBeInTheDocument()
    expect(apiRequest).toHaveBeenCalledTimes(1)
    expect(apiRequest).toHaveBeenCalledWith('/api/safety-scenarios/')
    await waitFor(() => expect(
      JSON.parse(window.localStorage.getItem('macroops.partnerPractice.v1') ?? '{}')
        .safetyChoicesByScenario,
    ).toEqual({ 'safety-1': 'pause' }))

    unmount()
    render(<PartnerDevelopment module="safety" apiRequest={apiRequest} />)
    expect(await screen.findByLabelText('Pause and assess immediate safety'))
      .toBeChecked()
    expect(screen.getByText(/voluntary reflection, not a score or official answer/))
      .toBeInTheDocument()
    expect(apiRequest).toHaveBeenCalledTimes(2)
  })

  it('saves customer drafts and self-checks locally without submitting them', async () => {
    const apiRequest = vi.fn().mockResolvedValue({ scenarios: [customerScenario] })
    const { unmount } = render(
      <PartnerDevelopment module="customer" apiRequest={apiRequest} />,
    )

    const responseSelect = await screen.findByRole('combobox', {
      name: 'Response suggestion for Customer reports a delayed delivery',
    })
    const draft = screen.getByRole('textbox', { name: 'Draft your response' })

    for (const template of responseTemplates) {
      fireEvent.change(responseSelect, { target: { value: template.id } })
      expect((draft as HTMLTextAreaElement).value).toContain(template.expected)
      expect((draft as HTMLTextAreaElement).value).not.toMatch(
        /I promise|I guarantee|refund is approved|replacement is guaranteed|will arrive by/i,
      )
      expect(screen.getByText(
        new RegExp(`${template.label} suggestion added to the draft`),
      )).toHaveAttribute('role', 'status')
    }

    fireEvent.change(responseSelect, { target: { value: 'delayed-delivery' } })
    fireEvent.change(draft, { target: { value: 'My edited local draft.' } })
    expect(draft).toHaveValue('My edited local draft.')

    fireEvent.click(screen.getByRole('button', { name: 'Review my draft' }))
    const acknowledgment = screen.getByLabelText('I acknowledged the customer’s concern.')
    fireEvent.click(acknowledgment)
    expect(acknowledgment).toBeChecked()
    expect(screen.getByText(/Check your draft against these communication points/)).toBeInTheDocument()
    expect(screen.getByText(/Avoid entering real customer details/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /send|submit/i })).not.toBeInTheDocument()
    expect(apiRequest).toHaveBeenCalledTimes(1)
    expect(apiRequest).toHaveBeenCalledWith('/api/customer-interactions/')
    await waitFor(() => {
      const saved = JSON.parse(
        window.localStorage.getItem('macroops.partnerPractice.v1') ?? '{}',
      )
      expect(saved.customerDrafts['customer-1']).toBe('My edited local draft.')
      expect(saved.customerChecks['customer-1'].acknowledge).toBe(true)
    })

    unmount()
    render(<PartnerDevelopment module="customer" apiRequest={apiRequest} />)
    expect(await screen.findByRole('textbox', { name: 'Draft your response' }))
      .toHaveValue('My edited local draft.')
    expect(screen.getByLabelText('I acknowledged the customer’s concern.'))
      .toBeChecked()
    expect(screen.getByText(/Check your draft against these communication points/))
      .toBeInTheDocument()
    expect(apiRequest).toHaveBeenCalledTimes(2)
  })

  it('keeps customer template selection keyboard accessible', async () => {
    render(
      <PartnerDevelopment
        module="customer"
        apiRequest={vi.fn().mockResolvedValue({ scenarios: [customerScenario] })}
      />,
    )
    const responseSelect = await screen.findByRole('combobox', {
      name: 'Response suggestion for Customer reports a delayed delivery',
    })

    responseSelect.focus()
    expect(document.activeElement).toBe(responseSelect)
    fireEvent.keyDown(responseSelect, { key: 'ArrowDown' })
    fireEvent.change(responseSelect, { target: { value: 'operational-support' } })
    expect(
      (screen.getByRole('textbox', { name: 'Draft your response' }) as HTMLTextAreaElement).value,
    ).toContain('cannot confirm this on my own')
  })

  it('preserves loading, empty, and error states', async () => {
    let resolveRequest!: (response: unknown) => void
    const pendingRequest = new Promise<unknown>(resolve => {
      resolveRequest = resolve
    })
    const apiRequest = async <T,>(endpoint: string): Promise<T> => {
      void endpoint
      return (await pendingRequest) as T
    }
    const { rerender } = render(
      <PartnerDevelopment module="safety" apiRequest={apiRequest} />,
    )

    expect(screen.getByText('Loading safety scenarios...')).toBeInTheDocument()
    resolveRequest({ scenarios: [] })
    expect(await screen.findByText('No safety scenarios are currently available.')).toBeInTheDocument()

    rerender(
      <PartnerDevelopment
        module="customer"
        apiRequest={vi.fn().mockResolvedValue({ scenarios: [] })}
      />,
    )
    expect(await screen.findByText('No customer interaction scenarios are currently available.')).toBeInTheDocument()

    rerender(
      <PartnerDevelopment
        module="safety"
        apiRequest={vi.fn().mockRejectedValue(new Error('Scenario service unavailable'))}
      />,
    )
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent(
      'Scenario service unavailable',
    ))
  })

  it('labels previously loaded resources when a refresh fails', async () => {
    const apiRequest = vi.fn()
      .mockResolvedValueOnce({ resources: learningResources })
      .mockRejectedValueOnce(new Error('Learning service unavailable'))
    render(<PartnerDevelopment module="learning" apiRequest={apiRequest} />)

    expect(await screen.findByRole('heading', { name: 'Safe delivery basics' }))
      .toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '↻ Refresh' }))

    expect(await screen.findByText(/Previously loaded content may be out of date\./))
      .toHaveAttribute('role', 'status')
    expect(screen.getByRole('heading', { name: 'Safe delivery basics' }))
      .toBeInTheDocument()
  })

  it.each([
    ['learning', {}, 'Learning resource response is missing the resources list.'],
    ['safety', {}, 'Safety scenario response is missing the scenarios list.'],
    ['customer', {}, 'Customer interaction response is missing the scenarios list.'],
    ['wellbeing', {}, 'Wellbeing resource response is missing the resources list.'],
  ] as const)(
    'reports an invalid %s response instead of showing a successful empty state',
    async (module, response, expectedError) => {
      render(
        <PartnerDevelopment
          module={module}
          apiRequest={vi.fn().mockResolvedValue(response) as never}
        />,
      )

      expect(await screen.findByRole('alert')).toHaveTextContent(expectedError)
    },
  )

  it('keeps Safety and Customer Practice reachable through existing navigation', async () => {
    const fetchMock = vi.fn(async (
      input: string | URL | Request,
      init?: RequestInit,
    ) => {
      void init
      const url = String(input)
      if (url.endsWith('/api/safety-scenarios/')) {
        return new Response(JSON.stringify({ scenarios: [safetyScenario] }), { status: 200 })
      }
      if (url.endsWith('/api/customer-interactions/')) {
        return new Response(JSON.stringify({ scenarios: [customerScenario] }), { status: 200 })
      }
      return new Response(JSON.stringify({}), { status: 200 })
    })
    vi.stubGlobal('fetch', fetchMock)
    render(<App />)
    const navigation = within(screen.getByRole('navigation'))

    fireEvent.click(navigation.getByRole('button', { name: /Safety Learning/ }))
    expect(await screen.findByRole('heading', { name: 'Safety Learning' })).toBeInTheDocument()
    fireEvent.click(navigation.getByRole('button', { name: /Customer Practice/ }))
    expect(await screen.findByRole('heading', { name: 'Customer Interaction Practice' }))
      .toBeInTheDocument()

    for (const [url, options] of fetchMock.mock.calls.filter(([input]) => (
      String(input).includes('/api/safety-scenarios/') ||
      String(input).includes('/api/customer-interactions/')
    ))) {
      expect(String(url)).toMatch(/\/api\/(safety-scenarios|customer-interactions)\/$/)
      expect(options?.method).toBeUndefined()
    }
  })

  it('saves bookmarks and completion acknowledgements locally across remounts', async () => {
    const apiRequest = vi.fn().mockResolvedValue({ resources: learningResources })
    const { unmount } = render(
      <PartnerDevelopment module="learning" apiRequest={apiRequest} />,
    )
    await screen.findByRole('heading', { name: 'Safe delivery basics' })

    fireEvent.click(screen.getByRole('button', { name: 'Bookmark Safe delivery basics' }))
    fireEvent.click(screen.getByRole('button', {
      name: 'Mark complete locally Safe delivery basics',
    }))
    expect(screen.getByRole('button', { name: 'Remove bookmark for Safe delivery basics' }))
      .toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: 'Undo completion for Safe delivery basics' }))
      .toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByText('Completed locally')).toBeInTheDocument()
    expect(JSON.parse(window.localStorage.getItem('macroops.learningHub.bookmarks.v1') ?? '[]'))
      .toEqual(['learning-1'])
    expect(JSON.parse(window.localStorage.getItem('macroops.learningHub.completed.v1') ?? '[]'))
      .toEqual(['learning-1'])

    unmount()
    render(<PartnerDevelopment module="learning" apiRequest={apiRequest} />)
    await screen.findByRole('heading', { name: 'Safe delivery basics' })
    expect(screen.getByRole('button', { name: 'Remove bookmark for Safe delivery basics' }))
      .toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: 'Undo completion for Safe delivery basics' }))
      .toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByText(/not verified training completion or an official company record/))
      .toBeInTheDocument()
    expect(apiRequest).toHaveBeenCalledTimes(2)
    expect(apiRequest).toHaveBeenNthCalledWith(1, '/api/learning-resources/')
    expect(apiRequest).toHaveBeenNthCalledWith(2, '/api/learning-resources/')
  })

  it('filters bookmarked resources and supports unbookmarking from that view', async () => {
    const apiRequest = vi.fn().mockResolvedValue({ resources: learningResources })
    render(<PartnerDevelopment module="learning" apiRequest={apiRequest} />)
    await screen.findByRole('heading', { name: 'Safe delivery basics' })

    fireEvent.click(screen.getByRole('button', { name: 'Bookmark Safe delivery basics' }))
    fireEvent.change(screen.getByLabelText('Resource view'), {
      target: { value: 'bookmarked' },
    })
    expect(screen.getByRole('heading', { name: 'Safe delivery basics' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Clear customer updates' })).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Remove bookmark for Safe delivery basics' }))
    expect(screen.getByText('No bookmarked resources yet.')).toBeInTheDocument()
    expect(apiRequest).toHaveBeenCalledTimes(1)
  })

  it('preserves search, category, and difficulty resource filters', async () => {
    render(
      <PartnerDevelopment
        module="learning"
        apiRequest={vi.fn().mockResolvedValue({ resources: learningResources })}
      />,
    )
    await screen.findByRole('heading', { name: 'Safe delivery basics' })

    fireEvent.change(screen.getByLabelText('Search resources'), {
      target: { value: 'surroundings' },
    })
    fireEvent.change(screen.getByLabelText('Category'), {
      target: { value: 'SAFETY' },
    })
    fireEvent.change(screen.getByLabelText('Difficulty'), {
      target: { value: 'BEGINNER' },
    })

    expect(screen.getByRole('heading', { name: 'Safe delivery basics' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Clear customer updates' })).not.toBeInTheDocument()
  })

  it('ignores malformed and outdated local learning data safely', async () => {
    window.localStorage.setItem('macroops.learningHub.bookmarks.v1', '{malformed')
    window.localStorage.setItem(
      'macroops.learningHub.completed.v1',
      JSON.stringify(['removed-resource', 42]),
    )
    render(
      <PartnerDevelopment
        module="learning"
        apiRequest={vi.fn().mockResolvedValue({ resources: learningResources })}
      />,
    )
    await screen.findByRole('heading', { name: 'Safe delivery basics' })

    expect(screen.getByText(/could not be read and were ignored/)).toBeInTheDocument()
    expect(screen.getByText(/invalid saved learning choices were ignored/)).toBeInTheDocument()
    expect(screen.getByText(/resources no longer available are safely ignored/)).toBeInTheDocument()
    expect(screen.queryByText('Completed locally')).not.toBeInTheDocument()
  })

  it('ignores malformed practice reflections and lets the user clear saved practice', async () => {
    window.localStorage.setItem('macroops.partnerPractice.v1', '{malformed')
    render(<PartnerDevelopment module="safety" apiRequest={vi.fn().mockResolvedValue({
      scenarios: [safetyScenario],
    })} />)

    expect(await screen.findByText(/Saved practice data could not be read and was ignored/))
      .toBeInTheDocument()
    fireEvent.click(screen.getByLabelText('Pause and assess immediate safety'))
    await waitFor(() => expect(
      JSON.parse(window.localStorage.getItem('macroops.partnerPractice.v1') ?? '{}')
        .safetyChoicesByScenario,
    ).toEqual({ 'safety-1': 'pause' }))

    fireEvent.click(screen.getByRole('button', { name: 'Clear saved practice' }))
    await waitFor(() => expect(
      window.localStorage.getItem('macroops.partnerPractice.v1'),
    ).toBeNull())
    expect(screen.getByLabelText('Pause and assess immediate safety')).not.toBeChecked()
  })

  it('keeps reflection usable and reports when practice storage is unavailable', async () => {
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('Storage disabled')
    })
    render(
      <PartnerDevelopment
        module="safety"
        apiRequest={vi.fn().mockResolvedValue({ scenarios: [safetyScenario] })}
      />,
    )
    await screen.findByRole('heading', { name: 'Unsafe roadside conditions' })

    fireEvent.click(screen.getByLabelText('Pause and assess immediate safety'))

    expect(await screen.findByText(/You chose to assess risk before acting/))
      .toBeInTheDocument()
    expect(await screen.findByText(/Browser storage is unavailable/))
      .toBeInTheDocument()
  })

  it('explains when learning choices cannot be persisted', async () => {
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('Storage disabled')
    })
    render(
      <PartnerDevelopment
        module="learning"
        apiRequest={vi.fn().mockResolvedValue({ resources: learningResources })}
      />,
    )
    await screen.findByRole('heading', { name: 'Safe delivery basics' })

    fireEvent.click(screen.getByRole('button', { name: 'Bookmark Safe delivery basics' }))

    expect(await screen.findByText(/updated for this visit only because browser storage is unavailable/))
      .toBeInTheDocument()
    expect(screen.getByText(/Browser storage is unavailable/)).toBeInTheDocument()
  })

  it('preserves Learning Hub loading, empty, error, and refresh states', async () => {
    let resolveInitialRequest!: (response: unknown) => void
    const initialRequest = new Promise<unknown>(resolve => {
      resolveInitialRequest = resolve
    })
    let requestCount = 0
    const apiRequest = async <T,>(endpoint: string): Promise<T> => {
      void endpoint
      requestCount += 1
      if (requestCount === 1) return (await initialRequest) as T
      throw new Error('Learning resource refresh failed')
    }
    render(<PartnerDevelopment module="learning" apiRequest={apiRequest} />)

    expect(screen.getByText('Loading learning resources...')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Loading...' })).toBeDisabled()
    resolveInitialRequest({ resources: [] })
    expect(await screen.findByText('No learning resources are currently available.'))
      .toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: '↻ Refresh' }))
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent(
      'Learning resource refresh failed',
    ))
    expect(requestCount).toBe(2)
  })

  it('keeps the existing wellbeing resources and presents optional, non-persistent exercises', async () => {
    const apiRequest = vi.fn().mockResolvedValue({ resources: [wellbeingResource] })
    render(<PartnerDevelopment module="wellbeing" apiRequest={apiRequest} />)

    expect(await screen.findByRole('heading', { name: 'Wellbeing Support' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Optional practical exercises' })).toBeInTheDocument()
    expect(screen.getByText(/not official company guidance, counselling, or emergency services/))
      .toBeInTheDocument()
    expect(screen.getByText('Taking a pause')).toBeInTheDocument()
    fireEvent.click(screen.getByText('Open resource'))
    expect(screen.getByText('Take a moment at your own pace.')).toBeInTheDocument()

    const exerciseTitles = [
      'A short breathing and relaxation break',
      'Pause after a difficult delivery situation',
      'Manage a demanding workload one step at a time',
      'Reset before continuing',
      'When things start to feel overwhelming',
    ]
    for (const title of exerciseTitles) {
      expect(screen.getByText(title)).toBeInTheDocument()
    }

    fireEvent.click(screen.getByText('A short breathing and relaxation break'))
    expect(screen.getByText(/Stop at any time and return to your usual breathing/))
      .toBeInTheDocument()
    expect(window.localStorage.length).toBe(0)
    expect(apiRequest).toHaveBeenCalledTimes(1)
    expect(apiRequest).toHaveBeenCalledWith('/api/wellbeing/resources/')
  })
})
