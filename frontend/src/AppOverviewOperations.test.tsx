import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import Operations from './Operations'

describe('executive Overview and fulfillment Operations', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  describe('Exception Management creation workflow', () => {
    afterEach(() => {
      vi.unstubAllGlobals()
    })

    function newException(overrides: Record<string, unknown> = {}) {
      return {
        exception_id: '30000000-0000-0000-0000-000000000101',
        order_id: '30000000-0000-0000-0000-000000000001',
        delivery_id: null,
        exception_type: 'DELIVERY_DELAY',
        severity: 'HIGH',
        description: 'Delivery is delayed.',
        exception_status: 'OPEN',
        detected_at: '2026-12-12T12:00:00Z',
        resolved_at: null,
        ...overrides,
      }
    }

    async function openExceptions(fetchMock: ReturnType<typeof vi.fn>) {
      vi.stubGlobal('fetch', fetchMock)
      render(<App />)
      fireEvent.click(
        within(screen.getByRole('navigation')).getByRole('button', { name: /Exceptions/ }),
      )
      await screen.findByRole('heading', { name: 'Exception Management' })
    }

    it('validates required fields and UUIDs, and defaults severity to MEDIUM', async () => {
      const fetchMock = vi.fn(async (input: string | URL | Request) => {
        const url = String(input)
        if (url.endsWith('/health')) {
          return new Response(JSON.stringify({ status: 'healthy' }), { status: 200 })
        }
        if (url.includes('/api/exceptions/')) {
          return new Response(JSON.stringify({ exceptions: [] }), { status: 200 })
        }
        return new Response(JSON.stringify({}), { status: 200 })
      })

      await openExceptions(fetchMock)
      fireEvent.click(screen.getByRole('button', { name: /Create exception/i }))

      expect(screen.getByLabelText('Severity')).toHaveValue('MEDIUM')
      fireEvent.click(screen.getByRole('button', { name: 'Create exception' }))

      expect(screen.getByText('Order ID is required.')).toBeInTheDocument()
      expect(screen.getByText('Exception type is required.')).toBeInTheDocument()
      expect(screen.getByText('Description is required.')).toBeInTheDocument()

      fireEvent.change(screen.getByPlaceholderText('Existing order UUID'), {
        target: { value: 'not-a-uuid' },
      })
      fireEvent.change(screen.getByPlaceholderText('Existing delivery UUID'), {
        target: { value: 'also-invalid' },
      })
      fireEvent.change(screen.getByPlaceholderText('For example: DELIVERY_DELAY'), {
        target: { value: 'TRANSIT_DELAY' },
      })
      fireEvent.change(screen.getByPlaceholderText('Describe the operational issue...'), {
        target: { value: 'Transit issue.' },
      })
      fireEvent.click(screen.getByRole('button', { name: 'Create exception' }))

      expect(screen.getByText('Enter a valid order UUID.')).toBeInTheDocument()
      expect(screen.getByText('Enter a valid delivery UUID.')).toBeInTheDocument()
    })

    it('does not present an invalid exception response as an empty successful list', async () => {
      const fetchMock = vi.fn(async (input: string | URL | Request) => {
        const url = String(input)
        if (url.endsWith('/health')) {
          return new Response(JSON.stringify({ status: 'healthy' }), { status: 200 })
        }
        if (url.endsWith('/api/exceptions/')) {
          return new Response(JSON.stringify({}), { status: 200 })
        }
        return new Response(JSON.stringify({}), { status: 200 })
      })

      await openExceptions(fetchMock)

      expect(await screen.findByRole('alert')).toHaveTextContent(
        'Exceptions response is missing the exceptions list.',
      )
      expect(screen.queryByText('No exception records available.')).not.toBeInTheDocument()
      expect(screen.getByRole('status')).toHaveTextContent(
        'Exception records could not be loaded.',
      )
    })

    it('creates with encoded query parameters, omits delivery_id, refreshes, and resets', async () => {
      let exceptionList: ReturnType<typeof newException>[] = []
      const fetchMock = vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
        const url = String(input)
        if (url.endsWith('/health')) {
          return new Response(JSON.stringify({ status: 'healthy' }), { status: 200 })
        }
        if (url.includes('/api/exceptions/') && init?.method === 'POST') {
          const parsed = new URL(url)
          expect(parsed.searchParams.get('order_id')).toBe(
            '30000000-0000-0000-0000-000000000001',
          )
          expect(parsed.searchParams.get('exception_type')).toBe('DELIVERY & WEATHER')
          expect(parsed.searchParams.get('description')).toBe('Delay near dock')
          expect(parsed.searchParams.get('severity')).toBe('HIGH')
          expect(parsed.searchParams.has('delivery_id')).toBe(false)
          exceptionList = [newException({
            exception_type: 'DELIVERY & WEATHER',
            description: 'Delay near dock',
            severity: 'HIGH',
          })]
          return new Response(JSON.stringify({
            message: 'Exception created successfully',
            exception_id: '30000000-0000-0000-0000-000000000101',
          }), { status: 200 })
        }
        if (url.endsWith('/api/exceptions/')) {
          return new Response(JSON.stringify({ exceptions: exceptionList }), { status: 200 })
        }
        return new Response(JSON.stringify({}), { status: 200 })
      })

      await openExceptions(fetchMock)
      fireEvent.click(screen.getByRole('button', { name: /Create exception/i }))

      fireEvent.change(screen.getByPlaceholderText('Existing order UUID'), {
        target: { value: ' 30000000-0000-0000-0000-000000000001 ' },
      })
      fireEvent.change(screen.getByPlaceholderText('For example: DELIVERY_DELAY'), {
        target: { value: ' DELIVERY & WEATHER ' },
      })
      fireEvent.change(screen.getByLabelText('Severity'), {
        target: { value: 'HIGH' },
      })
      fireEvent.change(screen.getByPlaceholderText('Describe the operational issue...'), {
        target: { value: ' Delay near dock ' },
      })
      fireEvent.click(screen.getByRole('button', { name: 'Create exception' }))

      expect(await screen.findByText('Exception created successfully.')).toBeInTheDocument()
      expect(await screen.findByText('DELIVERY & WEATHER')).toBeInTheDocument()

      fireEvent.click(screen.getByRole('button', { name: /Create exception/i }))
      expect(screen.getByPlaceholderText('Existing order UUID')).toHaveValue('')
      expect(screen.getByPlaceholderText('For example: DELIVERY_DELAY')).toHaveValue('')
      expect(screen.getByPlaceholderText('Describe the operational issue...')).toHaveValue('')
    })

    it('distinguishes creation success from list refresh failure', async () => {
      let postCount = 0
      const fetchMock = vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
        const url = String(input)
        if (url.endsWith('/health')) {
          return new Response(JSON.stringify({ status: 'healthy' }), { status: 200 })
        }
        if (url.includes('/api/exceptions/') && init?.method === 'POST') {
          postCount += 1
          return new Response(JSON.stringify({ message: 'Exception created successfully' }), { status: 200 })
        }
        if (url.endsWith('/api/exceptions/')) {
          return new Response(JSON.stringify({ detail: 'Refresh unavailable' }), { status: 503 })
        }
        return new Response(JSON.stringify({}), { status: 200 })
      })

      await openExceptions(fetchMock)
      fireEvent.click(screen.getByRole('button', { name: /Create exception/i }))
      fireEvent.change(screen.getByPlaceholderText('Existing order UUID'), {
        target: { value: '30000000-0000-0000-0000-000000000001' },
      })
      fireEvent.change(screen.getByPlaceholderText('For example: DELIVERY_DELAY'), {
        target: { value: 'TRANSIT_DELAY' },
      })
      fireEvent.change(screen.getByPlaceholderText('Describe the operational issue...'), {
        target: { value: 'Transit issue.' },
      })
      fireEvent.click(screen.getByRole('button', { name: 'Create exception' }))
      expect(await screen.findByRole('button', { name: 'Creating...' })).toBeDisabled()

      expect(await screen.findByText(/Exception created successfully, but the exception list could not be refreshed/)).toBeInTheDocument()
      expect(postCount).toBe(1)
    })

    it('preserves existing listing and status-update behavior', async () => {
      let status = 'OPEN'
      const fetchMock = vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
        const url = String(input)
        if (url.endsWith('/health')) {
          return new Response(JSON.stringify({ status: 'healthy' }), { status: 200 })
        }
        if (url.includes('/api/exceptions/') && init?.method === 'PATCH') {
          status = 'IN_PROGRESS'
          return new Response(JSON.stringify({
            message: 'Exception status updated successfully',
            exception_status: status,
          }), { status: 200 })
        }
        if (url.endsWith('/api/exceptions/')) {
          return new Response(JSON.stringify({
            exceptions: [newException({ exception_status: status })],
          }), { status: 200 })
        }
        return new Response(JSON.stringify({}), { status: 200 })
      })

      await openExceptions(fetchMock)
      expect(await screen.findByText('DELIVERY_DELAY')).toBeInTheDocument()
      fireEvent.click(screen.getByRole('button', { name: 'Start handling' }))
      expect(await screen.findByText('IN_PROGRESS')).toBeInTheDocument()
    })

    it('distinguishes a successful status update from a failed list refresh', async () => {
      let listRequests = 0
      const fetchMock = vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
        const url = String(input)
        if (url.endsWith('/health')) {
          return new Response(JSON.stringify({ status: 'healthy' }), { status: 200 })
        }
        if (url.includes('/api/exceptions/') && init?.method === 'PATCH') {
          return new Response(JSON.stringify({
            message: 'Exception status updated successfully',
            exception_status: 'IN_PROGRESS',
          }), { status: 200 })
        }
        if (url.endsWith('/api/exceptions/')) {
          listRequests += 1
          if (listRequests > 1) {
            return new Response(JSON.stringify({ detail: 'Refresh unavailable' }), { status: 503 })
          }
          return new Response(JSON.stringify({
            exceptions: [newException()],
          }), { status: 200 })
        }
        return new Response(JSON.stringify({}), { status: 200 })
      })

      await openExceptions(fetchMock)
      fireEvent.click(screen.getByRole('button', { name: 'Start handling' }))

      expect(await screen.findByText(/Exception status updated successfully/)).toHaveTextContent(
        'Exception status updated successfully, but the exception list could not be refreshed',
      )
      expect(screen.queryByRole('alert')).not.toBeInTheDocument()
      expect(screen.getByText('OPEN')).toBeInTheDocument()
    })
  })

  it('labels previously loaded Operations data as stale after refresh fails', async () => {
    const operationsData = {
      generated_at: '2025-01-01T12:00:00Z',
      order_status_distribution: [{ status: 'PROCESSING', count: 12 }],
      warehouses: [],
      pick_pack_progress: [],
      fulfillment_workload: {
        total_tasks: 0,
        pending_tasks: 0,
        in_progress_tasks: 0,
        completed_tasks: 0,
        open_tasks_by_warehouse: [],
      },
      inventory_summary: {
        inventory_records: 0,
        available_units: 0,
        reserved_units: 0,
        zero_available_records: 0,
        shortage_signal: 'No zero-available inventory records.',
      },
      zero_available_inventory: [],
      daily_activity: [],
      data_limitations: [],
    }
    let requests = 0
    const apiRequest = vi.fn(async () => {
      requests += 1
      if (requests === 1) return operationsData
      throw new Error('Operations endpoint unavailable.')
    }) as never

    render(<Operations apiRequest={apiRequest} />)
    expect(await screen.findByText('12 orders')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '↻ Refresh' }))

    expect(await screen.findByRole('status')).toHaveTextContent(
      'Showing previously loaded data, which may be out of date.',
    )
    expect(screen.getByText('12 orders')).toBeInTheDocument()
  })

  it('renders distinct SLA deliveries and explains unavailable delivery IDs', async () => {
    const sharedOrder = {
      order_id: 'order-shared',
      order_number: 'ORD-SHARED',
      order_status: 'IN_PROGRESS',
      promised_delivery_at: '2026-12-14T10:00:00Z',
      delivered_at: null,
      sla_status: 'UNKNOWN',
      minutes_remaining: null,
    }
    const slaResponse = {
      total_orders: 4,
      orders: [
        { ...sharedOrder, delivery_id: 'delivery-a' },
        { ...sharedOrder, delivery_id: 'delivery-b' },
        {
          ...sharedOrder,
          order_id: 'order-null-delivery',
          order_number: 'ORD-NULL-DELIVERY',
          delivery_id: null,
        },
        {
          ...sharedOrder,
          order_id: 'order-legacy-response',
          order_number: 'ORD-LEGACY',
        },
      ],
    }
    const fetchMock = vi.fn(async (input: string | URL | Request) => {
      const url = String(input)
      if (url.endsWith('/health')) {
        return new Response(JSON.stringify({ status: 'healthy' }), { status: 200 })
      }
      if (url.endsWith('/api/dashboard/overview')) {
        return new Response(JSON.stringify({}), { status: 200 })
      }
      if (url.endsWith('/api/sla/orders')) {
        return new Response(JSON.stringify(slaResponse), { status: 200 })
      }
      if (url.endsWith('/api/sla/risk-predictions')) {
        return new Response(JSON.stringify({
          model_identifier: 'synthetic_sla_risk_v1',
          prediction_point: 'pack_completion',
          threshold: 0.5,
          total_orders_examined: 0,
          scored: 0,
          skipped: 0,
          skipped_reason_counts: {},
          predictions: [],
          experimental_notice: 'Experimental model trained on synthetic data.',
        }), { status: 200 })
      }
      return new Response(JSON.stringify({}), { status: 200 })
    })
    vi.stubGlobal('fetch', fetchMock)
    render(<App />)

    fireEvent.click(
      within(screen.getByRole('navigation')).getByRole('button', { name: /SLA Monitoring/ }),
    )
    expect(await screen.findByText('Delivery: delivery-a')).toBeInTheDocument()
    expect(screen.getByText('Delivery: delivery-b')).toBeInTheDocument()
    expect(screen.getByText('Delivery: No delivery record')).toBeInTheDocument()
    expect(screen.getByText('Delivery: Delivery ID unavailable')).toBeInTheDocument()
    expect(screen.getAllByText('ORD-SHARED')).toHaveLength(2)
  })

  it('shows executive metrics on Overview and loads fulfillment data on Operations', async () => {
    const fetchMock = vi.fn(async (input: string | URL | Request) => {
      const url = String(input)

      if (url.endsWith('/health')) {
        return new Response(JSON.stringify({ status: 'healthy' }), { status: 200 })
      }
      if (url.endsWith('/api/dashboard/overview')) {
        return new Response(JSON.stringify({
          total_orders: 120,
          pending_orders: 18,
          active_deliveries: 24,
          open_exceptions: 7,
          available_delivery_partners: 22,
          total_delivery_partners: 28,
          inventory_records: 340,
          total_deliveries: 96,
          available_inventory_units: 1250,
          reserved_inventory_units: 320,
          zero_available_inventory_records: 4,
          sla_performance: {
            on_time_rate: 91.7,
            completed_deliveries: 60,
            on_time_completed_deliveries: 55,
            late_completed_deliveries: 5,
            at_risk_deliveries: 9,
            breached_deliveries: 8,
            sla_evaluable_completed_deliveries: 60,
            unclassified_completed_deliveries: 0,
          },
        }), { status: 200 })
      }
      if (url.endsWith('/api/operations/overview')) {
        return new Response(JSON.stringify({
          generated_at: '2025-01-01T12:00:00Z',
          order_status_distribution: [{ status: 'PROCESSING', count: 12 }],
          warehouses: [],
          pick_pack_progress: [],
          fulfillment_workload: {
            total_tasks: 0,
            pending_tasks: 0,
            in_progress_tasks: 0,
            completed_tasks: 0,
            open_tasks_by_warehouse: [],
          },
          inventory_summary: {
            inventory_records: 0,
            available_units: 0,
            reserved_units: 0,
            zero_available_records: 0,
            shortage_signal: 'No zero-available inventory records.',
          },
          zero_available_inventory: [],
          daily_activity: [],
          data_limitations: ['No task status history is available.'],
        }), { status: 200 })
      }
      return new Response(JSON.stringify({}), { status: 200 })
    })
    vi.stubGlobal('fetch', fetchMock)

    render(<App />)

    expect(await screen.findByText('91.7%')).toBeInTheDocument()
    expect(screen.queryByLabelText(/synthetic data notice/)).not.toBeInTheDocument()
    expect(screen.queryByText(/Source-data freshness/)).not.toBeInTheDocument()
    expect(screen.queryByText('LIVE OVERVIEW')).not.toBeInTheDocument()
    expect(
      screen.getByText(/55 of 60 completed records with classifiable SLA timestamps/),
    ).toBeInTheDocument()
    expect(screen.getByText('Total Deliveries')).toBeInTheDocument()
    expect(screen.getByText('Available Partners')).toBeInTheDocument()
    expect(screen.getByText('Zero-Available Stock Records')).toBeInTheDocument()

    fireEvent.click(
      within(screen.getByRole('navigation')).getByRole('button', { name: /Operations/ }),
    )

    expect(await screen.findByRole('heading', { name: 'Order processing pipeline' }))
      .toBeInTheDocument()
    expect(screen.queryByText('Executive summary')).not.toBeInTheDocument()
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        'http://localhost:8000/api/operations/overview',
        expect.any(Object),
      )
    })
    expect(
      fetchMock.mock.calls.filter(([url]) => String(url).endsWith('/api/dashboard/overview')),
    ).toHaveLength(1)
    expect(screen.getByText(/API response time:/)).toBeInTheDocument()
    expect(screen.queryByText(/source-data freshness/i)).not.toBeInTheDocument()

    fireEvent.click(
      within(screen.getByRole('navigation')).getByRole('button', { name: /SLA Monitoring/ }),
    )
    expect(await screen.findByRole('heading', { name: 'SLA Monitoring' })).toBeInTheDocument()
    expect(screen.queryByLabelText(/synthetic data notice/)).not.toBeInTheDocument()
    expect(
      screen.getByText(/Experimental model trained on synthetic data/),
    ).toBeInTheDocument()

    fireEvent.click(
      within(screen.getByRole('navigation')).getByRole('button', { name: /Exceptions/ }),
    )
    expect(await screen.findByRole('heading', { name: 'Exception Management' })).toBeInTheDocument()
    expect(screen.queryByLabelText(/synthetic data notice/)).not.toBeInTheDocument()

    fireEvent.click(
      within(screen.getByRole('navigation')).getByRole('button', { name: /AI Assistant/ }),
    )
    expect(screen.queryByLabelText(/synthetic data notice/)).not.toBeInTheDocument()

    fireEvent.click(
      within(screen.getByRole('navigation')).getByRole('button', { name: /AI Copilot/ }),
    )
    expect(screen.queryByLabelText(/synthetic data notice/)).not.toBeInTheDocument()

    fireEvent.click(
      within(screen.getByRole('navigation')).getByRole('button', { name: /Delivery Management/ }),
    )
    expect(screen.queryByLabelText(/synthetic data notice/)).not.toBeInTheDocument()
  })

  it('labels the health check as API reachability rather than full system health', async () => {
    const fetchMock = vi.fn(async (input: string | URL | Request) => {
      if (String(input).endsWith('/health')) {
        return new Response(JSON.stringify({ status: 'healthy' }), { status: 200 })
      }
      return new Response(JSON.stringify({}), { status: 200 })
    })
    vi.stubGlobal('fetch', fetchMock)

    render(<App />)

    expect(await screen.findAllByText('API reachable')).toHaveLength(3)
    expect(screen.queryByText('System connected')).not.toBeInTheDocument()
  })
})
