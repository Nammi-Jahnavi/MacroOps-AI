import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'


describe('RAG multilingual interaction', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('keeps navigation controls labeled when their text is visually collapsed', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => (
      new Response(JSON.stringify({ status: 'healthy' }), { status: 200 })
    )))
    render(<App />)
    fireEvent.click(screen.getByRole('button', { name: 'Toggle navigation' }))

    expect(
      within(screen.getByRole('navigation')).getByRole('button', {
        name: 'Frontline Assistant',
      }),
    ).toBeInTheDocument()
  })

  it('offers localized voice controls without changing text submission', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL | Request) => {
      const url = String(input)
      if (url.endsWith('/health')) {
        return new Response(JSON.stringify({ status: 'healthy' }), { status: 200 })
      }
      return new Response(JSON.stringify({}), { status: 200 })
    }))

    render(<App />)
    const assistantLabels = await screen.findAllByText('AI Assistant')
    fireEvent.click(assistantLabels[0].closest('button') as HTMLElement)
    expect(screen.queryByLabelText('AI Assistant synthetic data notice')).not.toBeInTheDocument()

    const language = screen.getByLabelText('RAG Assistant language')
    fireEvent.change(language, { target: { value: 'te' } })

    expect(
      screen.getByRole('button', { name: 'సందేశం పంపండి' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'మాటలతో ప్రశ్న చెప్పండి' }),
    ).toBeInTheDocument()
    expect(
      screen.getByText(/బ్రౌజర్ స్పీచ్ గుర్తింపు ఆడియోను/),
    ).toBeInTheDocument()
  })

  it('defaults to English and sends selected Telugu language', async () => {
    const fetchMock = vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
      const url = String(input)
      if (url.endsWith('/health')) {
        return new Response(JSON.stringify({ status: 'healthy' }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      }
      if (url.endsWith('/api/rag/ask')) {
        const body = JSON.parse(String(init?.body ?? '{}'))
        expect(body.language).toBe('te')
        return new Response(JSON.stringify({
          question: body.question,
          language: 'te',
          answer: 'సారాంశం\nడెలివరీ స్థితి IN_PROGRESS.',
        }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      }
      return new Response(JSON.stringify({}), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    })
    vi.stubGlobal('fetch', fetchMock)

    render(<App />)
    const assistantLabels = await screen.findAllByText('AI Assistant')
    fireEvent.click(assistantLabels[0].closest('button') as HTMLElement)

    const language = screen.getByLabelText('RAG Assistant language')
    expect(language).toHaveValue('en')
    expect(
      screen.getByRole('button', { name: 'Send message' }),
    ).toBeInTheDocument()
    fireEvent.change(language, { target: { value: 'te' } })
    expect(language).toHaveValue('te')

    fireEvent.change(
      screen.getByPlaceholderText('ఆర్డర్లు, డెలివరీలు, SLA లేదా సమస్యల గురించి అడగండి...'),
      { target: { value: 'ఆర్డర్ స్థితి ఏమిటి?' } },
    )
    fireEvent.click(screen.getByRole('button', { name: 'సందేశం పంపండి' }))

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        'http://localhost:8000/api/rag/ask',
        expect.objectContaining({ method: 'POST' }),
      )
    })
    await screen.findByText('డెలివరీ స్థితి IN_PROGRESS.')
  })

  it('renders only the synthesized RAG answer, not evidence metadata', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL | Request) => {
      const url = String(input)
      if (url.endsWith('/health')) {
        return new Response(JSON.stringify({ status: 'healthy' }), { status: 200 })
      }
      if (url.endsWith('/api/rag/ask')) {
        return new Response(JSON.stringify({
          question: 'Summarize delivery partner performance.',
          language: 'en',
          answer: 'Summary\nNorth Road is at 75%; City Courier is at 80%.',
          evidence: [
            'Evidence kind: computed',
            'Source tool: rag.partner_records',
            'Retrieved at: 2026-12-12T10:00:00+00:00',
          ],
        }), { status: 200 })
      }
      return new Response(JSON.stringify({}), { status: 200 })
    }))

    render(<App />)
    const assistantLabels = await screen.findAllByText('AI Assistant')
    fireEvent.click(assistantLabels[0].closest('button') as HTMLElement)
    fireEvent.change(
      screen.getByPlaceholderText('Ask about orders, deliveries, SLA, or exceptions...'),
      { target: { value: 'Summarize delivery partner performance.' } },
    )
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }))

    expect(await screen.findByText(/North Road is at 75%; City Courier is at 80%\./))
      .toBeInTheDocument()
    expect(screen.queryByText(/Evidence kind:|Source tool:|Retrieved at:/))
      .not.toBeInTheDocument()
  })

  it('shows the synthetic-data notice on Frontline Assistant', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => (
      new Response(JSON.stringify({ status: 'healthy' }), { status: 200 })
    )))

    render(<App />)
    fireEvent.click(screen.getByRole('button', { name: /Frontline Assistant/ }))

    expect(await screen.findByRole('heading', { name: 'Frontline AI Assistant' }))
      .toBeInTheDocument()
    expect(
      screen.getByLabelText('Frontline Assistant synthetic data notice'),
    ).toHaveTextContent('SYNTHETIC / DEMO DATA')
  })

  it('keeps Hindi selection for subsequent questions', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL | Request) => {
      const url = String(input)
      if (url.endsWith('/health')) {
        return new Response(JSON.stringify({ status: 'healthy' }), { status: 200 })
      }
      if (url.endsWith('/api/rag/ask')) {
        return new Response(JSON.stringify({
          question: 'मिश्रित सवाल',
          language: 'hi',
          answer: 'सारांश\nडिलीवरी स्थिति उपलब्ध है.',
        }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      }
      return new Response(JSON.stringify({}), { status: 200 })
    }))

    render(<App />)
    const assistantLabels = await screen.findAllByText('AI Assistant')
    fireEvent.click(assistantLabels[0].closest('button') as HTMLElement)
    fireEvent.change(
      screen.getByLabelText('RAG Assistant language'),
      { target: { value: 'hi' } },
    )

    fireEvent.change(
      screen.getByPlaceholderText('ऑर्डर, डिलीवरी, SLA या समस्याओं के बारे में पूछें...'),
      { target: { value: 'मिश्रित सवाल' } },
    )
    fireEvent.click(screen.getByRole('button', { name: 'संदेश भेजें' }))

    await screen.findByText('सारांश')
  })
})
