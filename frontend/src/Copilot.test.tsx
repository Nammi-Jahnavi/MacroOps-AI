import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import Copilot from './Copilot'

describe('Copilot dashboard metrics', () => {
  it('documents the shared active-delivery status definition', async () => {
    const responses: Record<string, unknown> = {
      '/api/dashboard/overview': {
        total_orders: 0,
        pending_orders: 0,
        active_deliveries: 3,
        open_exceptions: 0,
      },
      '/api/sla/orders': { orders: [] },
      '/api/exceptions/': { exceptions: [] },
    }
    const apiRequest = async <T,>(endpoint: string): Promise<T> => {
      return responses[endpoint] as T
    }

    render(<Copilot apiRequest={apiRequest} />)

    expect(
      await screen.findByText('Assigned, dispatched, or in transit'),
    ).toBeInTheDocument()
    expect(screen.queryByText(/live operational records/i)).not.toBeInTheDocument()
  })

  it('reports a missing required API list instead of showing an empty result', async () => {
    const responses: Record<string, unknown> = {
      '/api/dashboard/overview': {},
      '/api/sla/orders': {},
      '/api/exceptions/': { exceptions: [] },
    }
    const apiRequest = async <T,>(endpoint: string): Promise<T> => {
      return responses[endpoint] as T
    }

    render(<Copilot apiRequest={apiRequest} />)

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'SLA response is missing the orders list.',
    )
    expect(screen.queryByText('No SLA breaches found.')).not.toBeInTheDocument()
  })

  it('distinguishes unknown SLA records and keeps multiple delivery rows unique', async () => {
    const responses: Record<string, unknown> = {
      '/api/dashboard/overview': {
        total_orders: 2,
        pending_orders: 0,
        active_deliveries: 2,
        open_exceptions: 0,
      },
      '/api/sla/orders': {
        orders: [
          {
            order_id: 'uuid-shared',
            order_number: 'ORD-SHARED',
            order_status: 'IN_PROGRESS',
            promised_delivery_at: null,
            delivered_at: null,
            sla_status: 'BREACHED',
            minutes_remaining: null,
            minutes_overdue: 20,
            delivery_id: 'delivery-a',
          },
          {
            order_id: 'uuid-shared',
            order_number: 'ORD-SHARED',
            order_status: 'IN_PROGRESS',
            promised_delivery_at: null,
            delivered_at: null,
            sla_status: 'BREACHED',
            minutes_remaining: null,
            minutes_overdue: 10,
            delivery_id: 'delivery-b',
          },
          {
            order_id: 'uuid-unknown',
            order_number: 'ORD-UNKNOWN',
            order_status: 'IN_PROGRESS',
            promised_delivery_at: null,
            delivered_at: null,
            sla_status: 'UNKNOWN',
            minutes_remaining: null,
            minutes_overdue: 0,
            delivery_id: null,
          },
        ],
      },
      '/api/exceptions/': { exceptions: [] },
    }
    const apiRequest = async <T,>(endpoint: string): Promise<T> => {
      return responses[endpoint] as T
    }
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {})

    try {
      render(<Copilot apiRequest={apiRequest} />)

      expect(await screen.findAllByRole('heading', { name: 'Breached SLA' }))
        .toHaveLength(2)
      const unknownMetric = screen.getByText('UNKNOWN SLA records').closest('article')
      expect(unknownMetric?.querySelector('strong')?.textContent).toBe('1')
      expect(screen.getByText('Not counted as breached or at risk'))
        .toBeInTheDocument()
      expect(
        consoleError.mock.calls.flat().join(' '),
      ).not.toContain('same key')
    } finally {
      consoleError.mockRestore()
    }
  })
})
