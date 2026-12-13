import { fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'

describe('exception write access', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    window.sessionStorage.clear()
  })

  it('sends the entered token only with exception write requests', async () => {
    window.sessionStorage.clear()
    const fetchMock = vi.fn(async (
      input: string | URL | Request,
      init?: RequestInit,
    ) => {
      const url = new URL(String(input))
      const method = init?.method ?? 'GET'

      if (url.pathname === '/health') {
        return new Response(JSON.stringify({ status: 'ok' }), { status: 200 })
      }
      if (url.pathname === '/api/dashboard/overview') {
        return new Response(JSON.stringify({
          sla_performance: {
            on_time_rate: null,
            completed_deliveries: 0,
            on_time_completed_deliveries: 0,
            late_completed_deliveries: 0,
            at_risk_deliveries: 0,
            breached_deliveries: 0,
          },
        }), { status: 200 })
      }
      if (url.pathname === '/api/exceptions/' && method === 'POST') {
        return new Response(JSON.stringify({ message: 'Created' }), { status: 200 })
      }
      if (url.pathname === '/api/exceptions/') {
        return new Response(JSON.stringify({ exceptions: [] }), { status: 200 })
      }
      return new Response(JSON.stringify({}), { status: 200 })
    })
    vi.stubGlobal('fetch', fetchMock)
    render(<App />)

    fireEvent.click(
      within(screen.getByRole('navigation')).getByRole('button', { name: /Exceptions/ }),
    )
    expect(await screen.findByRole('heading', { name: 'Exception Management' }))
      .toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Local API write token'), {
      target: { value: 'operator-token-not-stored' },
    })
    fireEvent.click(screen.getByRole('button', { name: /Record an operational issue/ }))
    fireEvent.change(screen.getByPlaceholderText('Existing order UUID'), {
      target: { value: '10000000-0000-0000-0000-000000000001' },
    })
    fireEvent.change(screen.getByPlaceholderText('For example: DELIVERY_DELAY'), {
      target: { value: 'DELIVERY_DELAY' },
    })
    fireEvent.change(screen.getByPlaceholderText('Describe the operational issue...'), {
      target: { value: 'Recorded delay for follow-up.' },
    })
    fireEvent.click(screen.getByRole('button', {
      name: /^Create exception$/,
    }))

    expect(await screen.findByText('Exception created successfully.'))
      .toBeInTheDocument()
    const writeCall = fetchMock.mock.calls.find(([input, options]) => (
      options?.method === 'POST' &&
      String(input).includes('/api/exceptions/')
    ))
    expect(writeCall?.[1]?.headers).toMatchObject({
      Authorization: 'Bearer operator-token-not-stored',
    })

    const readCalls = fetchMock.mock.calls.filter(([input, options]) => (
      String(input).includes('/api/exceptions/') &&
      options?.method !== 'POST'
    ))
    expect(readCalls.length).toBeGreaterThan(0)
    for (const [, options] of readCalls) {
      expect(options?.headers).not.toHaveProperty('Authorization')
    }
    expect(window.sessionStorage.length).toBe(0)
  })
})
