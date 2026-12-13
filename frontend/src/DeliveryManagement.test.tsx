import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import DeliveryManagement from './DeliveryManagement'

const overview = {
  generated_at: '2026-12-12T10:00:00Z',
  summary: {
    total_riders: 2,
    available_riders: 1,
    total_deliveries: 3,
    active_deliveries: 2,
    sla_breached_deliveries: 2,
    late_completed_deliveries: 1,
    currently_overdue_deliveries: 1,
    approaching_deadline_deliveries: 1,
    completed_deliveries: 1,
    on_time_completed_deliveries: 0,
    unknown_delivery_status_deliveries: 0,
    unknown_sla_status_deliveries: 0,
    missing_or_unmatched_partner_active_deliveries: 0,
    unassigned_active_deliveries: 1,
    assigned_active_deliveries: 1,
  },
  partners: [
    {
      partner_code: 'R-1',
      partner_name: 'Rider One',
      availability_status: 'AVAILABLE',
      total_deliveries: 1,
      active_deliveries: 1,
      completed_deliveries: 0,
    },
    {
      partner_code: 'R-2',
      partner_name: 'Rider Two',
      availability_status: 'BUSY',
      total_deliveries: 0,
      active_deliveries: 0,
      completed_deliveries: 0,
    },
  ],
  deliveries: [
    {
      delivery_id: 'delivery-1',
      order_number: 'ORD-LATE',
      order_status: 'IN_TRANSIT',
      delivery_status: 'IN_TRANSIT',
      partner_code: 'R-1',
      partner_name: 'Rider One',
      partner_assigned: true,
      assigned_at: '2026-12-12T08:00:00Z',
      dispatched_at: '2026-12-12T08:15:00Z',
      delivered_at: null,
      promised_delivery_at: '2026-12-12T09:00:00Z',
      sla_status: 'BREACHED' as const,
      minutes_remaining: -60,
      minutes_overdue: 60,
    },
    {
      delivery_id: 'delivery-2',
      order_number: 'ORD-RISK',
      order_status: 'IN_TRANSIT',
      delivery_status: 'ASSIGNED',
      partner_code: null,
      partner_name: null,
      partner_assigned: false,
      assigned_at: '2026-12-12T09:30:00Z',
      dispatched_at: null,
      delivered_at: null,
      promised_delivery_at: '2026-12-12T10:30:00Z',
      sla_status: 'AT_RISK' as const,
      minutes_remaining: 30,
      minutes_overdue: 0,
    },
    {
      delivery_id: 'delivery-3',
      order_number: 'ORD-COMPLETE-LATE',
      order_status: 'DELIVERED',
      delivery_status: 'DELIVERED',
      partner_code: 'R-1',
      partner_name: 'Rider One',
      partner_assigned: true,
      assigned_at: '2026-12-12T08:00:00Z',
      dispatched_at: '2026-12-12T09:00:00Z',
      delivered_at: '2026-12-12T10:00:00Z',
      promised_delivery_at: '2026-12-12T09:00:00Z',
      sla_status: 'BREACHED' as const,
      minutes_remaining: null,
      minutes_overdue: 60,
    },
  ],
  pagination: {
    offset: 0,
    limit: 50,
    total_records: 3,
    has_more: false,
  },
  operational_insights: [
    {
      type: 'sla_breached' as const,
      count: 2,
      order_numbers: ['ORD-LATE', 'ORD-COMPLETE-LATE'],
    },
    { type: 'approaching_deadline' as const, count: 1, order_numbers: ['ORD-RISK'] },
    { type: 'unassigned_active' as const, count: 1, order_numbers: ['ORD-RISK'] },
  ],
  data_limitations: [
    'Rider availability is a stored status only, not real-time availability; live location and capacity are not recorded.',
    'Unknown statuses and status/timestamp contradictions are excluded from active, completed, and SLA-derived counts; total delivery counts remain record counts. Assigned records without a matching partner cannot be attributed to a listed partner. Delay causes and live tracking are unavailable; generated_at is response time, not source-data freshness.',
  ],
}

describe('Delivery Management', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('shows stored rider availability, active workload, SLA timing and evidence notes', async () => {
    const apiRequest = vi.fn().mockResolvedValue(overview)
    render(<DeliveryManagement apiRequest={apiRequest} />)

    expect(await screen.findByText('Rider availability and workload')).toBeInTheDocument()
    expect(screen.getByText('Late completed deliveries')).toBeInTheDocument()
    expect(screen.getByText('Currently overdue deliveries')).toBeInTheDocument()
    expect(screen.getByText('SLA-breached deliveries')).toBeInTheDocument()
    expect(screen.getAllByText('Approaching deadline')).toHaveLength(2)
    expect(screen.getAllByText('Rider One')).toHaveLength(3)
    expect(screen.getByText('AVAILABLE')).toBeInTheDocument()
    expect(screen.getByText('ORD-LATE')).toBeInTheDocument()
    expect(screen.getByText('ORD-COMPLETE-LATE')).toBeInTheDocument()
    expect(
      screen.getByText(/3 total delivery records · showing 3 on this page/),
    ).toBeInTheDocument()
    expect(screen.getAllByText('60 min overdue')).toHaveLength(2)
    expect(screen.getByText('Showing 1–3 of 3')).toBeInTheDocument()
    expect(screen.getByText(/API response time:/)).toBeInTheDocument()
    expect(screen.queryByText(/source-data freshness/i)).not.toBeInTheDocument()
    expect(screen.getByText(/not real-time availability/)).toBeInTheDocument()
    expect(screen.getByText(/Delay causes and live tracking are unavailable/)).toBeInTheDocument()
    expect(screen.getByText('100% (1/1)')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /assign|dispatch/i })).not.toBeInTheDocument()
    expect(apiRequest).toHaveBeenCalledWith(
      '/api/delivery-management/overview?limit=50&offset=0',
    )
  })

  it('does not calculate workload share when no deliveries are assigned and active', async () => {
    const noAssignedWorkload = {
      ...overview,
      summary: { ...overview.summary, assigned_active_deliveries: 0 },
      partners: overview.partners.map(partner => ({
        ...partner,
        active_deliveries: 0,
      })),
    }
    const apiRequest = vi.fn().mockResolvedValue(noAssignedWorkload)
    render(<DeliveryManagement apiRequest={apiRequest} />)

    await screen.findByText('Rider availability and workload')

    const partnerTable = screen.getAllByRole('table')[0]
    const riderRow = within(partnerTable).getByRole('row', { name: /Rider One/ })
    expect(within(riderRow).getByText('—')).toBeInTheDocument()
  })

  it('shows unknown statuses and unavailable SLA data without presenting them as valid values', async () => {
    const invalidRecordOverview = {
      ...overview,
      partners: overview.partners.map((partner, index) => (
        index === 0
          ? { ...partner, availability_status: 'UNKNOWN' }
          : partner
      )),
      deliveries: overview.deliveries.map((delivery, index) => (
        index === 0
          ? {
              ...delivery,
              delivery_status: 'UNKNOWN',
              sla_status: 'UNKNOWN' as const,
              partner_assigned: true,
              partner_code: null,
              partner_name: null,
              promised_delivery_at: null,
              minutes_remaining: null,
              minutes_overdue: 0,
            }
          : delivery
      )),
    }
    const apiRequest = vi.fn().mockResolvedValue(invalidRecordOverview)
    render(<DeliveryManagement apiRequest={apiRequest} />)

    await screen.findByText('Rider availability and workload')

    expect(screen.getAllByText('UNKNOWN')).toHaveLength(3)
    expect(screen.getByText('Unavailable')).toBeInTheDocument()
    expect(screen.getByText('Linked rider unavailable')).toBeInTheDocument()
  })

  it('shows separate unknown counts, the workload denominator, and unmatched active references', async () => {
    const transparentOverview = {
      ...overview,
      summary: {
        ...overview.summary,
        unknown_delivery_status_deliveries: 2,
        unknown_sla_status_deliveries: 3,
        missing_or_unmatched_partner_active_deliveries: 1,
        assigned_active_deliveries: 4,
      },
    }
    render(<DeliveryManagement apiRequest={vi.fn().mockResolvedValue(transparentOverview)} />)

    const unknownDeliveryCard = await screen.findByText('UNKNOWN delivery status')
    const unknownSlaCard = screen.getByText('UNKNOWN SLA status')
    expect(within(unknownDeliveryCard.closest('article')!).getByText('2')).toBeInTheDocument()
    expect(within(unknownSlaCard.closest('article')!).getByText('3')).toBeInTheDocument()
    expect(screen.getByText(/workload share denominator: 4 assigned active deliveries/)).toBeInTheDocument()
    expect(screen.getByText(/unresolved partner reference/)).toBeInTheDocument()
  })

  it('shows repeated order numbers as separate indexed delivery records', async () => {
    const duplicateOverview = {
      ...overview,
      deliveries: [
        {
          ...overview.deliveries[0],
          delivery_id: 'delivery-a',
          order_delivery_record_count: 2,
          order_delivery_record_index: 1,
          multiple_delivery_records: true,
        },
        {
          ...overview.deliveries[0],
          delivery_id: 'delivery-b',
          order_delivery_record_count: 2,
          order_delivery_record_index: 2,
          multiple_delivery_records: true,
        },
      ],
      pagination: {
        offset: 0,
        limit: 50,
        total_records: 2,
        has_more: false,
      },
    }
    render(<DeliveryManagement apiRequest={vi.fn().mockResolvedValue(duplicateOverview)} />)

    expect(await screen.findAllByText(/Multiple delivery records ·/)).toHaveLength(2)
    expect(screen.getByText('Multiple delivery records · 1 of 2')).toBeInTheDocument()
    expect(screen.getByText('Multiple delivery records · 2 of 2')).toBeInTheDocument()
    expect(screen.getByText('Record: delivery-a')).toBeInTheDocument()
    expect(screen.getByText('Record: delivery-b')).toBeInTheDocument()
  })

  it('keeps existing data and clearly marks it stale after refresh failure', async () => {
    const apiRequest = vi.fn()
      .mockResolvedValueOnce(overview)
      .mockRejectedValueOnce(new Error('Refresh unavailable'))

    render(<DeliveryManagement apiRequest={apiRequest} />)

    expect(await screen.findByText('ORD-LATE')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '↻ Refresh' }))

    expect(await screen.findByText(/Refresh failed\. Showing stale data/)).toBeInTheDocument()
    expect(screen.getByText('ORD-LATE')).toBeInTheDocument()
  })

  it('is reachable from navigation and loads the read-only overview endpoint', async () => {
    const fetchMock = vi.fn(async (input: string | URL | Request) => {
      const url = String(input)
      const body = url.endsWith('/health')
        ? { status: 'healthy' }
        : url.includes('/api/delivery-management/overview')
          ? overview
          : {}
      return new Response(JSON.stringify(body), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    })
    vi.stubGlobal('fetch', fetchMock)
    render(<App />)

    fireEvent.click(await screen.findByRole('button', { name: /Delivery Management/ }))

    expect(await screen.findByText('Rider availability and workload')).toBeInTheDocument()
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        expect.stringMatching(
          /^http:\/\/localhost:8000\/api\/delivery-management\/overview\?limit=50&offset=0$/,
        ),
        expect.any(Object),
      )
    })
  })

  it('preserves page groups and AI navigation order', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 200 })))
    render(<App />)

    const navigation = screen.getByRole('navigation')
    const groups = Array.from(navigation.querySelectorAll('.nav-group'))
    const structure = groups.map(group => ({
      heading: group.querySelector('.nav-heading')?.textContent,
      items: Array.from(group.querySelectorAll('.nav-label'))
        .map(label => label.textContent),
    }))

    expect(structure).toEqual([
      {
        heading: 'WORKSPACE',
        items: ['Overview', 'Operations', 'SLA Monitoring', 'Exceptions'],
      },
      {
        heading: 'INTELLIGENCE',
        items: ['AI Assistant', 'Frontline Assistant', 'AI Copilot'],
      },
      {
        heading: 'PARTNER & DELIVERY OPERATIONS',
        items: [
          'Learning Hub',
          'Safety Learning',
          'Customer Practice',
          'Wellbeing',
          'Delivery Management',
        ],
      },
    ])
    expect(
      within(navigation).queryByRole('button', { name: 'MacroOps AI' }),
    ).not.toBeInTheDocument()
    for (const label of structure.flatMap(group => group.items)) {
      expect(
        within(navigation).getByRole('button', { name: new RegExp(label) }),
      ).toBeInTheDocument()
    }
  })
})
