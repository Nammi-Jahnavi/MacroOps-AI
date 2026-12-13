import { useEffect, useRef, useState } from 'react'
import './DeliveryManagement.css'

type ApiRequest = <T>(
  endpoint: string,
  options?: RequestInit,
) => Promise<T>

type RiderSummary = {
  partner_code: string
  partner_name: string
  availability_status: string
  total_deliveries: number
  active_deliveries: number
  completed_deliveries: number
}

type ManagedDelivery = {
  delivery_id: string
  order_number: string
  order_status: string
  delivery_status: string
  partner_code: string | null
  partner_name: string | null
  partner_assigned: boolean
  assigned_at: string | null
  dispatched_at: string | null
  delivered_at: string | null
  promised_delivery_at: string | null
  sla_status: 'BREACHED' | 'AT_RISK' | 'ON_TIME' | 'UNKNOWN'
  minutes_remaining: number | null
  minutes_overdue: number
  order_delivery_record_count?: number
  order_delivery_record_index?: number
  multiple_delivery_records?: boolean
}

type OperationalInsight = {
  type: 'sla_breached' | 'approaching_deadline' | 'unassigned_active'
  count: number
  order_numbers: string[]
}

type DeliveryManagementOverview = {
  generated_at: string
  summary: {
    total_riders: number
    available_riders: number
    total_deliveries: number
    active_deliveries: number
    sla_breached_deliveries: number
    late_completed_deliveries: number
    currently_overdue_deliveries: number
    approaching_deadline_deliveries: number
    completed_deliveries: number
    on_time_completed_deliveries: number
    unknown_delivery_status_deliveries: number
    unknown_sla_status_deliveries: number
    missing_or_unmatched_partner_active_deliveries: number
    unassigned_active_deliveries: number
    assigned_active_deliveries: number
  }
  partners: RiderSummary[]
  deliveries: ManagedDelivery[]
  pagination: {
    offset: number
    limit: number
    total_records: number
    has_more: boolean
  }
  operational_insights: OperationalInsight[]
  data_limitations: string[]
}

type Props = {
  apiRequest: ApiRequest
}

function formatTimestamp(value: string | null): string {
  if (!value) return '—'
  const timestamp = new Date(value)
  return Number.isNaN(timestamp.getTime())
    ? '—'
    : timestamp.toLocaleString()
}

function deadlineText(delivery: ManagedDelivery): string {
  if (delivery.sla_status === 'UNKNOWN') return 'Unavailable'
  if (delivery.minutes_remaining === null) {
    return delivery.minutes_overdue > 0
      ? `${delivery.minutes_overdue} min overdue`
      : 'Delivered'
  }
  if (delivery.minutes_remaining < 0) {
    return `${Math.abs(delivery.minutes_remaining)} min overdue`
  }
  return `${delivery.minutes_remaining} min remaining`
}

function insightTitle(type: OperationalInsight['type']): string {
  if (type === 'sla_breached') return 'SLA-breached deliveries'
  if (type === 'approaching_deadline') return 'Approaching deadline'
  return 'Active deliveries without a linked rider'
}

function insightDetail(insight: OperationalInsight): string {
  if (insight.type === 'sla_breached') {
    return 'This combined count includes late completed records and currently overdue undelivered records. Delay causes are not recorded here.'
  }
  if (insight.type === 'approaching_deadline') {
    return 'These undelivered records are inside the existing 60-minute SLA risk window.'
  }
  return 'These active delivery records have no linked delivery partner.'
}

export default function DeliveryManagement({ apiRequest }: Props) {
  const [overview, setOverview] = useState<DeliveryManagementOverview | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)
  const [offset, setOffset] = useState(0)
  const [staleData, setStaleData] = useState(false)
  const hasLoadedOverview = useRef(false)

  useEffect(() => {
    let active = true

    async function loadOverview() {
      setLoading(true)
      setError('')
      try {
        const result = await apiRequest<DeliveryManagementOverview>(
          `/api/delivery-management/overview?limit=50&offset=${offset}`,
        )
        if (active) {
          setOverview(result)
          hasLoadedOverview.current = true
          setStaleData(false)
        }
      } catch (loadError) {
        if (active) {
          setError(
            loadError instanceof Error
              ? loadError.message
              : 'Unable to load delivery management data.',
          )
          setStaleData(hasLoadedOverview.current)
        }
      } finally {
        if (active) setLoading(false)
      }
    }

    void loadOverview()
    return () => {
      active = false
    }
  }, [apiRequest, offset, refreshKey])

  const summary = overview?.summary
  const assignedActiveTotal = summary?.assigned_active_deliveries ?? 0
  const visibleInsights = overview?.operational_insights.filter(
    insight => insight.count > 0,
  ) ?? []

  return (
    <div className="page-content delivery-management-page">
      <div className="page-title">
        <span className="eyebrow">WORKSPACE / DELIVERY OPERATIONS</span>
        <h1>Delivery Management</h1>
        <p>Review stored rider availability, delivery workload, and SLA deadlines.</p>
      </div>

      {error && <div className="error-banner" role="alert">{error}</div>}
      {staleData && overview && (
        <div className="stale-data-banner" role="status">
          Refresh failed. Showing stale data.
          {' '}Last successful API response: {formatTimestamp(overview.generated_at)}
        </div>
      )}

      {loading && !overview ? (
        <div className="empty-state" role="status">Loading delivery operations...</div>
      ) : overview ? (
        <>
          <section className="delivery-management-metrics" aria-label="Delivery summary">
            <article className="delivery-metric">
              <span>Available riders</span>
              <strong>{summary?.available_riders ?? 0}</strong>
              <small>of {summary?.total_riders ?? 0} recorded riders</small>
            </article>
            <article className="delivery-metric">
              <span>Active deliveries</span>
              <strong>{summary?.active_deliveries ?? 0}</strong>
              <small>Assigned, dispatched, or in transit</small>
            </article>
            <article className="delivery-metric">
              <span>Completed deliveries</span>
              <strong>{summary?.completed_deliveries ?? 0}</strong>
              <small>Valid completed delivery records</small>
            </article>
            <article className="delivery-metric">
              <span>On-time completed deliveries</span>
              <strong>{summary?.on_time_completed_deliveries ?? 0}</strong>
              <small>Completed within the promised time</small>
            </article>
            <article className="delivery-metric delivery-metric-alert">
              <span>Late completed deliveries</span>
              <strong>{summary?.late_completed_deliveries ?? 0}</strong>
              <small>Delivered after the promised time</small>
            </article>
            <article className="delivery-metric delivery-metric-alert">
              <span>Currently overdue deliveries</span>
              <strong>{summary?.currently_overdue_deliveries ?? 0}</strong>
              <small>Undelivered records past the promised time</small>
            </article>
            <article className="delivery-metric delivery-metric-warning">
              <span>Approaching deadline</span>
              <strong>{summary?.approaching_deadline_deliveries ?? 0}</strong>
              <small>Within the existing 60-minute risk window</small>
            </article>
            <article className="delivery-metric">
              <span>UNKNOWN delivery status</span>
              <strong>{summary?.unknown_delivery_status_deliveries ?? 0}</strong>
              <small>Excluded from active and completed counts</small>
            </article>
            <article className="delivery-metric">
              <span>UNKNOWN SLA status</span>
              <strong>{summary?.unknown_sla_status_deliveries ?? 0}</strong>
              <small>Excluded from on-time, breach, and at-risk counts</small>
            </article>
          </section>

          <section className="delivery-insights" aria-labelledby="delivery-insights-title">
            <div className="delivery-section-heading">
              <div>
                <span className="eyebrow">RECORD-BASED OVERVIEW</span>
                <h2 id="delivery-insights-title">Operational insights</h2>
              </div>
              <button
                className="refresh-button"
                type="button"
                onClick={() => setRefreshKey(current => current + 1)}
                disabled={loading}
              >
                {loading ? 'Refreshing...' : '↻ Refresh'}
              </button>
            </div>
            {visibleInsights.length > 0 ? (
              <div className="delivery-insight-grid">
                {visibleInsights.map(insight => (
                  <article className="delivery-insight-card" key={insight.type}>
                    <strong>{insightTitle(insight.type)}</strong>
                    <span className="delivery-insight-count">{insight.count}</span>
                    <p>{insightDetail(insight)}</p>
                    {insight.order_numbers.length > 0 && (
                      <small>Example orders: {insight.order_numbers.join(', ')}</small>
                    )}
                  </article>
                ))}
              </div>
            ) : (
              <p className="delivery-no-insights">
                No breached, approaching-deadline, or unassigned active delivery records were returned.
              </p>
            )}
            {(summary?.missing_or_unmatched_partner_active_deliveries ?? 0) > 0 && (
              <p className="delivery-unmatched-warning">
                {summary?.missing_or_unmatched_partner_active_deliveries} active
                {' '}deliver{summary?.missing_or_unmatched_partner_active_deliveries === 1 ? 'y' : 'ies'}
                {' '}have an unresolved partner reference and are not attributed to a rider.
              </p>
            )}
          </section>

          <section className="table-card delivery-table-card">
            <div className="table-heading">
              <div>
                <h2>Rider availability and workload</h2>
                <p>
                  {overview.partners.length} recorded riders ·
                  {' '}workload share denominator: {assignedActiveTotal} assigned active deliveries
                </p>
              </div>
            </div>
            {overview.partners.length === 0 ? (
              <div className="empty-state">No rider records are available.</div>
            ) : (
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Rider</th>
                      <th>Stored availability</th>
                      <th>Active deliveries</th>
                      <th>Workload share</th>
                      <th>Total deliveries</th>
                      <th>Completed</th>
                    </tr>
                  </thead>
                  <tbody>
                    {overview.partners.map(partner => (
                      <tr key={partner.partner_code}>
                        <td>
                          <strong>{partner.partner_name}</strong>
                          <small className="delivery-partner-code">{partner.partner_code}</small>
                        </td>
                        <td>
                          <span className={`delivery-availability ${partner.availability_status.toLowerCase()}`}>
                            {partner.availability_status}
                          </span>
                        </td>
                        <td>{partner.active_deliveries}</td>
                        <td>
                          {assignedActiveTotal > 0
                            ? `${Math.round((partner.active_deliveries / assignedActiveTotal) * 100)}% (${partner.active_deliveries}/${assignedActiveTotal})`
                            : '—'}
                        </td>
                        <td>{partner.total_deliveries}</td>
                        <td>{partner.completed_deliveries}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="table-card delivery-table-card">
            <div className="table-heading">
              <div>
                <h2>Delivery deadlines and status</h2>
                <p>
                  {overview.pagination.total_records} total delivery records ·
                  {' '}showing {overview.deliveries.length} on this page ·
                  {' '}ordered by promised delivery time
                </p>
              </div>
            </div>
            {overview.deliveries.length === 0 ? (
              <div className="empty-state">No delivery records are available.</div>
            ) : (
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Order</th>
                      <th>Rider</th>
                      <th>Delivery status</th>
                      <th>SLA status</th>
                      <th>Assigned at</th>
                      <th>Dispatched at</th>
                      <th>Promised delivery</th>
                      <th>Deadline</th>
                      <th>Delivered at</th>
                    </tr>
                  </thead>
                  <tbody>
                    {overview.deliveries.map(delivery => (
                      <tr key={delivery.delivery_id}>
                        <td>
                          <strong>{delivery.order_number}</strong>
                          <small className="delivery-partner-code">{delivery.order_status}</small>
                          {delivery.multiple_delivery_records && (
                            <small className="delivery-multiple-record">
                              Multiple delivery records · {delivery.order_delivery_record_index} of {delivery.order_delivery_record_count}
                            </small>
                          )}
                          <small className="delivery-partner-code">Record: {delivery.delivery_id}</small>
                        </td>
                        <td>
                          {delivery.partner_assigned
                            ? delivery.partner_name ?? delivery.partner_code ?? 'Linked rider unavailable'
                            : 'Not linked'}
                        </td>
                        <td>
                          <span className={`delivery-status ${delivery.delivery_status.toLowerCase()}`}>
                            {delivery.delivery_status}
                          </span>
                        </td>
                        <td>
                          <span className={`status-tag ${delivery.sla_status.toLowerCase().replaceAll('_', '-')}`}>
                            {delivery.sla_status}
                          </span>
                        </td>
                        <td>{formatTimestamp(delivery.assigned_at)}</td>
                        <td>{formatTimestamp(delivery.dispatched_at)}</td>
                        <td>{formatTimestamp(delivery.promised_delivery_at)}</td>
                        <td>{deadlineText(delivery)}</td>
                        <td>{formatTimestamp(delivery.delivered_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <div className="delivery-pagination">
                  <span>
                    Showing {overview.pagination.total_records === 0
                      ? 0
                      : overview.pagination.offset + 1}
                    –{Math.min(
                      overview.pagination.offset + overview.pagination.limit,
                      overview.pagination.total_records,
                    )} of {overview.pagination.total_records}
                  </span>
                  <div>
                    <button
                      type="button"
                      className="refresh-button"
                      onClick={() => setOffset(current => Math.max(0, current - 50))}
                      disabled={loading || overview.pagination.offset === 0}
                    >
                      Previous
                    </button>
                    <button
                      type="button"
                      className="refresh-button"
                      onClick={() => setOffset(current => current + 50)}
                      disabled={loading || !overview.pagination.has_more}
                    >
                      Next
                    </button>
                  </div>
                </div>
              </div>
            )}
          </section>

          <div className="delivery-data-limitations">
            <strong>Data limitations</strong>
            <ul>
              {overview.data_limitations.map(limitation => (
                <li key={limitation}>
                  {limitation.replace(
                    /; generated_at is response time, not source-data freshness\.?$/,
                    '',
                  )}
                </li>
              ))}
            </ul>
            <small>API response time: {formatTimestamp(overview.generated_at)}</small>
          </div>
        </>
      ) : !error ? (
        <div className="empty-state">No delivery management data is available.</div>
      ) : null}
    </div>
  )
}
