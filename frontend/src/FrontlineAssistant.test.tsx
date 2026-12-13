import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import FrontlineAssistant from './FrontlineAssistant'


const successfulResponse = {
  question: 'What is happening with this order?',
  language: 'en' as const,
  answer: [
    'Recorded Operational Facts',
    'Order ORD-1 is in transit.',
    'What Needs Attention',
    'The order has an unresolved exception.',
    'Missing Information',
    'No approved task assignment is available.',
    'Suggested Next Steps',
    'Review the delivery timestamp.',
    'SOP Guidance Availability',
    'No approved company SOP is currently available in the knowledge base for this issue.',
  ].join('\n'),
  recorded_facts: ['Order ORD-1 is in transit.'],
  what_needs_attention: ['The order has an unresolved exception.'],
  missing_information: ['No approved task assignment is available.'],
  suggested_next_steps: ['Review the delivery timestamp.'],
  sop_guidance_available: false,
  sop_guidance:
    'No approved company SOP is currently available in the knowledge base for this issue.',
}

describe('FrontlineAssistant', () => {
  it('offers localized Telugu voice controls and privacy notice', () => {
    render(<FrontlineAssistant apiRequest={vi.fn()} />)

    fireEvent.change(
      screen.getByLabelText('Frontline Assistant language'),
      { target: { value: 'te' } },
    )

    expect(
      screen.getByRole('button', { name: 'మాటలతో ప్రశ్న చెప్పండి' }),
    ).toBeInTheDocument()
    expect(
      screen.getByText(/బ్రౌజర్ స్పీచ్ గుర్తింపు ఆడియోను/),
    ).toBeInTheDocument()
  })
  it('renders an empty initial state', () => {
    render(<FrontlineAssistant apiRequest={vi.fn()} />)

    expect(
      screen.getByText('How can I help with this operation?'),
    ).toBeInTheDocument()
    expect(
      screen.getByText('What is the delivery and SLA status for this order?'),
    ).toBeInTheDocument()
  })

  it('sends a successful question and renders structured response', async () => {
    const apiRequest = vi.fn(async () => successfulResponse)

    render(<FrontlineAssistant apiRequest={apiRequest as never} />)

    fireEvent.change(
      screen.getByPlaceholderText(
        'Ask about an order, delivery, task, SLA, or exception...',
      ),
      { target: { value: 'What is happening with this order?' } },
    )
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    expect(
      await screen.findByText('Recorded Operational Facts'),
    ).toBeInTheDocument()
    expect(apiRequest).toHaveBeenCalledWith(
      '/api/frontline/ask',
      expect.objectContaining({ method: 'POST' }),
    )
    expect(
      screen.getByText(
        'No approved company SOP is currently available in the knowledge base for this issue.',
      ),
    ).toBeInTheDocument()
    expect(
      screen.getAllByText('SOP Guidance Availability'),
    ).toHaveLength(1)
  })

  it('renders a loading state', async () => {
    let resolveRequest: ((value: typeof successfulResponse) => void) | undefined
    const apiRequest = vi.fn(() => new Promise<typeof successfulResponse>(resolve => {
      resolveRequest = resolve
    }))

    render(<FrontlineAssistant apiRequest={apiRequest as never} />)
    fireEvent.change(
      screen.getByPlaceholderText(
        'Ask about an order, delivery, task, SLA, or exception...',
      ),
      { target: { value: 'Loading test question' } },
    )
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    expect(
      screen.getByText('Analyzing verified operational records...'),
    ).toBeInTheDocument()
    resolveRequest?.(successfulResponse)
  })

  it('renders an API error state', async () => {
    const apiRequest = vi.fn(async () => {
      throw new Error('Operational records could not be retrieved right now.')
    })

    render(<FrontlineAssistant apiRequest={apiRequest as never} />)
    fireEvent.change(
      screen.getByPlaceholderText(
        'Ask about an order, delivery, task, SLA, or exception...',
      ),
      { target: { value: 'Retrieve status' } },
    )
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    expect(
      await screen.findByRole('alert'),
    ).toHaveTextContent('Operational records could not be retrieved right now.')
  })

  it('shows unavailable SOP notice when guidance is absent', async () => {
    const apiRequest = vi.fn(async () => successfulResponse)

    render(<FrontlineAssistant apiRequest={apiRequest as never} />)
    fireEvent.click(
      screen.getByText('Explain the unresolved exception and safe next steps.'),
    )

    expect(
      await screen.findByText(
        'No approved company SOP is currently available in the knowledge base for this issue.',
      ),
    ).toBeInTheDocument()
  })

  it('defaults to English and sends selected Hindi language', async () => {
    const apiRequest = vi.fn(async () => successfulResponse)
    render(<FrontlineAssistant apiRequest={apiRequest as never} />)

    const language = screen.getByLabelText('Frontline Assistant language')
    expect(language).toHaveValue('en')
    fireEvent.change(language, { target: { value: 'hi' } })
    expect(language).toHaveValue('hi')

    fireEvent.change(
      screen.getByPlaceholderText(
        'ऑर्डर, डिलीवरी, SLA या समस्याओं के बारे में पूछें...',
      ),
      { target: { value: 'इस आदेश की स्थिति क्या है?' } },
    )
    fireEvent.click(screen.getByRole('button', { name: 'भेजें' }))

    await screen.findByText('Recorded Operational Facts')
    expect(apiRequest).toHaveBeenCalledWith(
      '/api/frontline/ask',
      expect.objectContaining({
        body: expect.stringContaining('"language":"hi"'),
      }),
    )
  })

  it('sends selected Telugu language', async () => {
    const apiRequest = vi.fn(async () => ({
      ...successfulResponse,
      language: 'te' as const,
      answer: 'రికార్డ్ చేసిన కార్యాచరణ వాస్తవాలు\nఆర్డర్ స్థితి',
    }))
    render(<FrontlineAssistant apiRequest={apiRequest as never} />)

    fireEvent.change(
      screen.getByLabelText('Frontline Assistant language'),
      { target: { value: 'te' } },
    )
    fireEvent.change(
      screen.getByPlaceholderText(
        'ఆర్డర్లు, డెలివరీలు, SLA లేదా సమస్యల గురించి అడగండి...',
      ),
      { target: { value: 'ఆర్డర్ స్థితి ఏమిటి?' } },
    )
    fireEvent.click(screen.getByRole('button', { name: 'పంపండి' }))

    await screen.findByText('రికార్డ్ చేసిన కార్యాచరణ వాస్తవాలు')
    expect(apiRequest).toHaveBeenCalledWith(
      '/api/frontline/ask',
      expect.objectContaining({
        body: expect.stringContaining('"language":"te"'),
      }),
    )
  })
})
