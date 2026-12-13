import { useEffect, useState } from 'react'
import { getSlaOrderRowKey, type SLAOrder } from './slaRisk'

type ApiRequest = <T>(
  endpoint: string,
  options?: RequestInit,
) => Promise<T>

type CopilotProps = {
  apiRequest: ApiRequest
}

type DashboardData = {
  total_orders: number
  pending_orders: number
  active_deliveries: number
  open_exceptions: number
}

type ExceptionRecord = {
  exception_id: string
  order_id: string
  exception_type: string
  severity: string
  description: string
  exception_status: string
  detected_at: string
  resolved_at: string | null
}

type CopilotData = {
  dashboard: DashboardData
  orders: SLAOrder[]
  exceptions: ExceptionRecord[]
}

function getErrorMessage(error: unknown) {
  return error instanceof Error ? error.message : 'Unable to load operational data.'
}

function formatTimestamp(value: string | null) {
  if (!value) return 'Not recorded'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? 'Unrecognized timestamp' : date.toLocaleString()
}

function readableStatus(value: string) {
  return value.replaceAll('_', ' ').toLowerCase()
    .replace(/\b\w/g, character => character.toUpperCase())
}

function compareOrderNumbers(left: SLAOrder, right: SLAOrder) {
  return left.order_number.localeCompare(right.order_number)
}

function getBreachedOrders(orders: SLAOrder[]) {
  return orders
    .filter(order => order.sla_status.toUpperCase() === 'BREACHED')
    .sort((left, right) => {
      const leftOverdue = left.minutes_overdue ?? (
        left.minutes_remaining !== null && left.minutes_remaining < 0
          ? Math.abs(left.minutes_remaining)
          : null
      )
      const rightOverdue = right.minutes_overdue ?? (
        right.minutes_remaining !== null && right.minutes_remaining < 0
          ? Math.abs(right.minutes_remaining)
          : null
      )

      if (leftOverdue === null && rightOverdue !== null) return 1
      if (rightOverdue === null && leftOverdue !== null) return -1
      if (leftOverdue !== null && rightOverdue !== null && leftOverdue !== rightOverdue) {
        return rightOverdue - leftOverdue
      }
      return compareOrderNumbers(left, right)
    })
}

function getAtRiskOrders(orders: SLAOrder[]) {
  return orders
    .filter(order => ['AT_RISK', 'AT RISK'].includes(order.sla_status.toUpperCase()))
    .sort((left, right) => {
      const leftRemaining = left.minutes_remaining ?? Number.POSITIVE_INFINITY
      const rightRemaining = right.minutes_remaining ?? Number.POSITIVE_INFINITY
      return leftRemaining - rightRemaining || compareOrderNumbers(left, right)
    })
}

function getUnknownSlaOrders(orders: SLAOrder[]) {
  return orders.filter(order => order.sla_status.toUpperCase() === 'UNKNOWN')
}

function getUnresolvedExceptions(exceptions: ExceptionRecord[]) {
  const severityOrder: Record<string, number> = {
    CRITICAL: 0,
    HIGH: 1,
    MEDIUM: 2,
    LOW: 3,
  }

  return exceptions
    .filter(exception => ['OPEN', 'IN_PROGRESS'].includes(exception.exception_status.toUpperCase()))
    .sort((left, right) => {
      const severityDifference =
        (severityOrder[left.severity.toUpperCase()] ?? 4) -
        (severityOrder[right.severity.toUpperCase()] ?? 4)
      if (severityDifference !== 0) return severityDifference

      const statusDifference =
        Number(left.exception_status.toUpperCase() !== 'OPEN') -
        Number(right.exception_status.toUpperCase() !== 'OPEN')
      if (statusDifference !== 0) return statusDifference

      const leftDetected = new Date(left.detected_at).getTime()
      const rightDetected = new Date(right.detected_at).getTime()
      const leftValid = Number.isNaN(leftDetected) ? null : leftDetected
      const rightValid = Number.isNaN(rightDetected) ? null : rightDetected
      if (leftValid === null && rightValid !== null) return 1
      if (rightValid === null && leftValid !== null) return -1
      if (leftValid !== null && rightValid !== null && leftValid !== rightValid) {
        return leftValid - rightValid
      }
      return left.exception_id.localeCompare(right.exception_id)
    })
}

function Copilot({ apiRequest }: CopilotProps) {
  const [data, setData] = useState<CopilotData | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)
  const [visibleBreaches, setVisibleBreaches] = useState(10)
  const [visibleAtRisk, setVisibleAtRisk] = useState(10)
  const [visibleExceptions, setVisibleExceptions] = useState(10)
  const [visibleRecommendations, setVisibleRecommendations] = useState(10)

  useEffect(() => {
    let active = true

    async function loadOperationalData() {
      setLoading(true)
      setError('')
      setData(null)

      try {
        const [dashboard, sla, exceptionResponse] = await Promise.all([
          apiRequest<DashboardData>('/api/dashboard/overview'),
          apiRequest<{ orders: SLAOrder[] }>('/api/sla/orders'),
          apiRequest<{ exceptions: ExceptionRecord[] }>('/api/exceptions/'),
        ])
        if (!Array.isArray(sla.orders)) {
          throw new Error('SLA response is missing the orders list.')
        }
        if (!Array.isArray(exceptionResponse.exceptions)) {
          throw new Error('Exceptions response is missing the exceptions list.')
        }

        if (active) {
          setData({
            dashboard,
            orders: sla.orders,
            exceptions: exceptionResponse.exceptions,
          })
          setVisibleBreaches(10)
          setVisibleAtRisk(10)
          setVisibleExceptions(10)
          setVisibleRecommendations(10)
        }
      } catch (requestError) {
        if (active) setError(getErrorMessage(requestError))
      } finally {
        if (active) setLoading(false)
      }
    }

    void loadOperationalData()

    return () => {
      active = false
    }
  }, [apiRequest, refreshKey])

  const breachedOrders = data ? getBreachedOrders(data.orders) : []
  const atRiskOrders = data ? getAtRiskOrders(data.orders) : []
  const unknownSlaOrders = data ? getUnknownSlaOrders(data.orders) : []
  const unresolvedExceptions = data ? getUnresolvedExceptions(data.exceptions) : []
  const openExceptions = unresolvedExceptions.filter(
    exception => exception.exception_status.toUpperCase() === 'OPEN',
  ).length
  const inProgressExceptions = unresolvedExceptions.length - openExceptions

  return (
    <div className="page-content copilot-page">
      <div className="copilot-heading">
        <div className="page-title">
          <span className="eyebrow">INTELLIGENCE / OPERATIONS</span>
          <h1>AI Operations Copilot</h1>
          <p>Evidence-based operational priorities from retrieved order, SLA, and exception records.</p>
        </div>
        <button
          className="refresh-button copilot-refresh"
          onClick={() => setRefreshKey(previous => previous + 1)}
          disabled={loading}
          type="button"
        >
          {loading ? 'Refreshing...' : '↻ Refresh data'}
        </button>
      </div>

      {error && <div className="error-banner" role="alert">{error}</div>}

      {loading && !data ? (
        <div className="copilot-state" role="status">Loading retrieved operational records...</div>
      ) : data ? (
        <>
          <section aria-labelledby="copilot-summary-title">
            <div className="copilot-section-heading">
              <div>
                <span className="eyebrow">VERIFIED FACTS</span>
                <h2 id="copilot-summary-title">Operational summary</h2>
              </div>
              <span className="copilot-source-note">
                Counts are from the dashboard response and records returned by the SLA and exception APIs.
              </span>
            </div>

            <div className="copilot-metrics">
              <article className="copilot-metric">
                <span>Total orders</span>
                <strong>{data.dashboard.total_orders}</strong>
                <small>Dashboard count</small>
              </article>
              <article className="copilot-metric">
                <span>Pending orders</span>
                <strong>{data.dashboard.pending_orders}</strong>
                <small>Dashboard count</small>
              </article>
              <article className="copilot-metric">
                <span>Active deliveries</span>
                <strong>{data.dashboard.active_deliveries}</strong>
                <small>Assigned, dispatched, or in transit</small>
              </article>
              <article className="copilot-metric copilot-metric-alert">
                <span>Breached SLA records</span>
                <strong>{breachedOrders.length}</strong>
                <small>Of {data.orders.length} SLA records returned</small>
              </article>
              <article className="copilot-metric copilot-metric-warning">
                <span>At-risk SLA records</span>
                <strong>{atRiskOrders.length}</strong>
                <small>Of {data.orders.length} SLA records returned</small>
              </article>
              <article className="copilot-metric">
                <span>UNKNOWN SLA records</span>
                <strong>{unknownSlaOrders.length}</strong>
                <small>Not counted as breached or at risk</small>
              </article>
              <article className="copilot-metric">
                <span>Unresolved exceptions</span>
                <strong>{unresolvedExceptions.length}</strong>
                <small>{openExceptions} OPEN · {inProgressExceptions} IN_PROGRESS</small>
              </article>
              <article className="copilot-metric">
                <span>Dashboard open exceptions</span>
                <strong>{data.dashboard.open_exceptions}</strong>
                <small>Dashboard count includes OPEN only</small>
              </article>
            </div>
          </section>

          <section className="copilot-priority-note" aria-labelledby="priority-criteria-title">
            <div className="copilot-priority-icon" aria-hidden="true">!</div>
            <div>
              <h2 id="priority-criteria-title">Priority criteria</h2>
              <p>
                Breached SLA records appear first, with orders having the greatest actual or
                known overdue minutes at the top. Breached records without overdue duration
                follow because their lateness duration is unavailable. At-risk orders follow, ordered by
                least time remaining. Unresolved exceptions are ordered by severity
                (CRITICAL, HIGH, MEDIUM, LOW), then OPEN before IN_PROGRESS, then oldest detected
                timestamp where available. This is a review order, not a prediction of cause or impact.
              </p>
            </div>
          </section>

          <section aria-labelledby="sla-breaches-title">
            <div className="copilot-section-heading">
              <div>
                <span className="eyebrow">SLA INVESTIGATION</span>
                <h2 id="sla-breaches-title">Prioritized SLA breaches</h2>
              </div>
              <span className="copilot-record-count">{breachedOrders.length} records</span>
            </div>

            {breachedOrders.length === 0 ? (
              <div className="copilot-state">No breached SLA records were returned.</div>
            ) : (
              <div className="copilot-record-list">
                {breachedOrders.slice(0, visibleBreaches).map((order, index) => (
                  <article
                    className="copilot-record-card"
                    key={getSlaOrderRowKey(order, index)}
                  >
                    <div className="copilot-record-top">
                      <div>
                        <span className="copilot-record-kicker">Order {order.order_number}</span>
                        <h3>Breached SLA</h3>
                      </div>
                      <span className="status-tag breached">BREACHED</span>
                    </div>
                    <dl className="copilot-evidence">
                      <div><dt>Order ID</dt><dd>{order.order_id}</dd></div>
                      <div><dt>Order status</dt><dd>{readableStatus(order.order_status)}</dd></div>
                      <div><dt>Promised delivery</dt><dd>{formatTimestamp(order.promised_delivery_at)}</dd></div>
                      <div><dt>Delivered at</dt><dd>{formatTimestamp(order.delivered_at)}</dd></div>
                      <div>
                        <dt>Timing evidence</dt>
                        <dd>
                          {order.minutes_overdue != null
                            ? `${order.minutes_overdue} minutes overdue`
                            : order.minutes_remaining !== null && order.minutes_remaining < 0
                              ? `${Math.abs(order.minutes_remaining)} minutes overdue`
                              : 'Breach is recorded; lateness duration is unavailable in this response'}
                        </dd>
                      </div>
                    </dl>
                  </article>
                ))}
              </div>
            )}
            {breachedOrders.length > visibleBreaches && (
              <button
                className="copilot-expand-button"
                type="button"
                onClick={() => setVisibleBreaches(previous => previous + 10)}
              >
                Show 10 more ({breachedOrders.length - visibleBreaches} remaining)
              </button>
            )}
          </section>

          <section aria-labelledby="sla-risk-title">
            <div className="copilot-section-heading">
              <div>
                <span className="eyebrow">UPCOMING DEADLINES</span>
                <h2 id="sla-risk-title">At-risk orders</h2>
              </div>
              <span className="copilot-record-count">{atRiskOrders.length} records</span>
            </div>

            {atRiskOrders.length === 0 ? (
              <div className="copilot-state">No at-risk SLA records were returned.</div>
            ) : (
              <div className="copilot-record-list">
                {atRiskOrders.slice(0, visibleAtRisk).map((order, index) => (
                  <article
                    className="copilot-record-card"
                    key={getSlaOrderRowKey(order, index)}
                  >
                    <div className="copilot-record-top">
                      <div>
                        <span className="copilot-record-kicker">Order {order.order_number}</span>
                        <h3>At-risk SLA</h3>
                      </div>
                      <span className="status-tag at-risk">AT RISK</span>
                    </div>
                    <dl className="copilot-evidence">
                      <div><dt>Order ID</dt><dd>{order.order_id}</dd></div>
                      <div><dt>Order status</dt><dd>{readableStatus(order.order_status)}</dd></div>
                      <div><dt>Promised delivery</dt><dd>{formatTimestamp(order.promised_delivery_at)}</dd></div>
                      <div>
                        <dt>Time remaining</dt>
                        <dd>{order.minutes_remaining === null ? 'Unavailable' : `${order.minutes_remaining} minutes`}</dd>
                      </div>
                    </dl>
                  </article>
                ))}
              </div>
            )}
            {atRiskOrders.length > visibleAtRisk && (
              <button
                className="copilot-expand-button"
                type="button"
                onClick={() => setVisibleAtRisk(previous => previous + 10)}
              >
                Show 10 more ({atRiskOrders.length - visibleAtRisk} remaining)
              </button>
            )}
          </section>

          <section aria-labelledby="unresolved-exceptions-title">
            <div className="copilot-section-heading">
              <div>
                <span className="eyebrow">EXCEPTION INVESTIGATION</span>
                <h2 id="unresolved-exceptions-title">Unresolved exceptions</h2>
              </div>
              <span className="copilot-record-count">{unresolvedExceptions.length} records</span>
            </div>

            {unresolvedExceptions.length === 0 ? (
              <div className="copilot-state">No OPEN or IN_PROGRESS exceptions were returned.</div>
            ) : (
              <div className="copilot-record-list">
                {unresolvedExceptions.slice(0, visibleExceptions).map(exception => (
                  <article className="copilot-record-card" key={exception.exception_id}>
                    <div className="copilot-record-top">
                      <div>
                        <span className="copilot-record-kicker">{readableStatus(exception.exception_type)}</span>
                        <h3>Order ID: {exception.order_id}</h3>
                      </div>
                      <div className="copilot-record-tags">
                        <span className={`severity-tag ${exception.severity.toLowerCase()}`}>
                          {readableStatus(exception.severity)}
                        </span>
                        <span className="exception-status">{readableStatus(exception.exception_status)}</span>
                      </div>
                    </div>
                    <p className="copilot-exception-description">{exception.description}</p>
                    <dl className="copilot-evidence">
                      <div><dt>Exception ID</dt><dd>{exception.exception_id}</dd></div>
                      <div><dt>Detected</dt><dd>{formatTimestamp(exception.detected_at)}</dd></div>
                    </dl>
                  </article>
                ))}
              </div>
            )}
            {unresolvedExceptions.length > visibleExceptions && (
              <button
                className="copilot-expand-button"
                type="button"
                onClick={() => setVisibleExceptions(previous => previous + 10)}
              >
                Show 10 more ({unresolvedExceptions.length - visibleExceptions} remaining)
              </button>
            )}
          </section>

          <section aria-labelledby="recommendations-title">
            <div className="copilot-section-heading">
              <div>
                <span className="eyebrow">SUGGESTED NEXT STEPS</span>
                <h2 id="recommendations-title">Evidence-backed recommendations</h2>
              </div>
            </div>
            <p className="copilot-recommendation-disclaimer">
              These are recommendations only. No operational action has been executed.
            </p>
            {breachedOrders.length + atRiskOrders.length + unresolvedExceptions.length === 0 ? (
              <div className="copilot-state">
                No SLA breaches, at-risk records, or unresolved exceptions were returned; no record-specific recommendation is available.
              </div>
            ) : (
              <div className="copilot-recommendation-list">
                {breachedOrders.slice(0, visibleRecommendations).map((order, index) => (
                  <article
                    className="copilot-recommendation"
                    key={`breach-${getSlaOrderRowKey(order, index)}`}
                  >
                    <span className="recommendation-number">!</span>
                    <div>
                      <strong>Review breached order {order.order_number}</strong>
                      <p>
                        Order ID: {order.order_id}. Verify the delivery timeline and investigate
                        the breach using source operational records; the SLA response does not
                        provide a root cause.
                      </p>
                    </div>
                  </article>
                ))}
                {atRiskOrders.slice(0, visibleRecommendations).map((order, index) => (
                  <article
                    className="copilot-recommendation"
                    key={`risk-${getSlaOrderRowKey(order, index)}`}
                  >
                    <span className="recommendation-number">↗</span>
                    <div>
                      <strong>Check progress on at-risk order {order.order_number}</strong>
                      <p>
                        Order ID: {order.order_id}; {order.minutes_remaining === null
                          ? 'remaining time is unavailable.'
                          : `${order.minutes_remaining} minutes remain before the promised delivery.`}
                        {' '}Verify current progress and determine whether follow-up is needed.
                      </p>
                    </div>
                  </article>
                ))}
                {unresolvedExceptions.slice(0, visibleRecommendations).map(exception => (
                  <article className="copilot-recommendation" key={`exception-${exception.exception_id}`}>
                    <span className="recommendation-number">⚑</span>
                    <div>
                      <strong>
                        Review {readableStatus(exception.severity).toLowerCase()} exception for order {exception.order_id}
                      </strong>
                      <p>
                        Exception ID: {exception.exception_id}; status: {readableStatus(exception.exception_status)}.
                        {' '}Review its recorded description and confirm the appropriate next step.
                      </p>
                    </div>
                  </article>
                ))}
              </div>
            )}
            {(
              breachedOrders.length +
              atRiskOrders.length +
              unresolvedExceptions.length
            ) > visibleRecommendations && (
              <button
                className="copilot-expand-button"
                type="button"
                onClick={() => setVisibleRecommendations(previous => previous + 10)}
              >
                Show 10 more per category
              </button>
            )}
          </section>

          <p className="copilot-data-limit">
            Data limitation: SLA responses provide status and timing, but not breach causes.
            Recommendations are based only on the returned fields; no cause, missing metric,
            or completed action is inferred.
          </p>
        </>
      ) : !loading && !error ? (
        <div className="copilot-state">No operational data could be displayed.</div>
      ) : null}
    </div>
  )
}

export default Copilot
