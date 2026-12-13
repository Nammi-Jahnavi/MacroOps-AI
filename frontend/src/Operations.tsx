import { useEffect, useRef, useState } from 'react'
import './Operations.css'

type ApiRequest = <T>(
  endpoint: string,
  options?: RequestInit,
) => Promise<T>

type OrderStatusCount = {
  status: string
  count: number
}

type WarehouseActivity = {
  warehouse_code: string
  warehouse_name: string
  city: string
  order_count: number
  task_count: number
  open_task_count: number
  task_status_counts: Record<string, Record<string, number>>
  inventory_records: number
  available_units: number
  reserved_units: number
  zero_available_records: number
}

type TaskProgress = {
  task_type: string
  total: number
  status_counts: Record<string, number>
}

type ZeroAvailableInventory = {
  warehouse_code: string
  warehouse_name: string
  product_code: string
  product_name: string
  available_quantity: number
  reserved_quantity: number
  updated_at: string | null
}

type DailyActivity = {
  date: string
  orders_created: number
  tasks_created: number
}

type OperationsOverviewData = {
  generated_at: string
  order_status_distribution: OrderStatusCount[]
  warehouses: WarehouseActivity[]
  pick_pack_progress: TaskProgress[]
  fulfillment_workload: {
    total_tasks: number
    pending_tasks: number
    in_progress_tasks: number
    completed_tasks: number
    open_tasks_by_warehouse: Array<{
      warehouse_code: string
      warehouse_name: string
      open_task_count: number
    }>
  }
  inventory_summary: {
    inventory_records: number
    available_units: number
    reserved_units: number
    zero_available_records: number
    shortage_signal: string
  }
  zero_available_inventory: ZeroAvailableInventory[]
  daily_activity: DailyActivity[]
  data_limitations: string[]
}

type Props = {
  apiRequest: ApiRequest
}

function formatUpdatedAt(value: string | null): string {
  if (!value) return '—'
  const timestamp = new Date(value)
  return Number.isNaN(timestamp.getTime())
    ? '—'
    : timestamp.toLocaleString()
}

function taskCount(
  warehouse: WarehouseActivity,
  type: string,
  status: string,
): number {
  return warehouse.task_status_counts[type]?.[status] ?? 0
}

export default function Operations({ apiRequest }: Props) {
  const [data, setData] = useState<OperationsOverviewData | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)
  const [staleData, setStaleData] = useState(false)
  const hasLoadedData = useRef(false)

  useEffect(() => {
    let active = true

    async function loadOperations() {
      setLoading(true)
      setError('')
      try {
        const result = await apiRequest<OperationsOverviewData>(
          '/api/operations/overview',
        )
        if (active) {
          setData(result)
          hasLoadedData.current = true
          setStaleData(false)
        }
      } catch (loadError) {
        if (active) {
          setError(
            loadError instanceof Error
              ? loadError.message
              : 'Unable to load operations data.',
          )
          setStaleData(hasLoadedData.current)
        }
      } finally {
        if (active) setLoading(false)
      }
    }

    void loadOperations()
    return () => {
      active = false
    }
  }, [apiRequest, refreshKey])

  const taskStatuses = [...new Set(
    (data?.pick_pack_progress ?? []).flatMap(
      progress => Object.keys(progress.status_counts),
    ),
  )].sort()

  return (
    <div className="page-content operations-control-page">
      <div className="operations-page-heading">
        <div className="page-title">
          <span className="eyebrow">WORKSPACE / FULFILLMENT EXECUTION</span>
          <h1>Operations</h1>
          <p>Monitor order processing, warehouse workload, pick-and-pack progress, and stock availability.</p>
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

      {error && <div className="error-banner" role="alert">{error}</div>}
      {staleData && data && (
        <div className="stale-data-banner" role="status">
          Refresh failed. Showing previously loaded data, which may be out of date.
        </div>
      )}
      {loading && !data ? (
        <div className="empty-state" role="status">Loading fulfillment operations...</div>
      ) : data ? (
        <>
          <section className="operations-section" aria-labelledby="order-pipeline-title">
            <div className="operations-section-heading">
              <div>
                <span className="eyebrow">CURRENT ORDER RECORDS</span>
                <h2 id="order-pipeline-title">Order processing pipeline</h2>
              </div>
              <span className="operations-total">
                {data.order_status_distribution.reduce((total, item) => total + item.count, 0)} orders
              </span>
            </div>
            {data.order_status_distribution.length > 0 ? (
              <div className="order-pipeline-grid">
                {data.order_status_distribution.map(item => (
                  <article className="pipeline-status-card" key={item.status}>
                    <span>{item.status.replaceAll('_', ' ')}</span>
                    <strong>{item.count}</strong>
                  </article>
                ))}
              </div>
            ) : (
              <p className="operations-empty">No order records are available.</p>
            )}
          </section>

          <section className="operations-section" aria-labelledby="pick-pack-title">
            <div className="operations-section-heading">
              <div>
                <span className="eyebrow">TASK EXECUTION</span>
                <h2 id="pick-pack-title">Pick-and-pack task progress</h2>
              </div>
              <span className="operations-total">
                {data.fulfillment_workload.total_tasks} tasks
              </span>
            </div>
            <div className="task-workload-cards">
              <article>
                <span>Pending tasks</span>
                <strong>{data.fulfillment_workload.pending_tasks}</strong>
              </article>
              <article>
                <span>In-progress tasks</span>
                <strong>{data.fulfillment_workload.in_progress_tasks}</strong>
              </article>
              <article>
                <span>Completed tasks</span>
                <strong>{data.fulfillment_workload.completed_tasks}</strong>
              </article>
            </div>
            {data.pick_pack_progress.length > 0 ? (
              <div className="table-scroll operations-table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Task type</th>
                      <th>Total</th>
                      {taskStatuses.map(status => <th key={status}>{status}</th>)}
                    </tr>
                  </thead>
                  <tbody>
                    {data.pick_pack_progress.map(progress => (
                      <tr key={progress.task_type}>
                        <td><strong>{progress.task_type}</strong></td>
                        <td>{progress.total}</td>
                        {taskStatuses.map(status => (
                          <td key={status}>{progress.status_counts[status] ?? 0}</td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="operations-empty">No pick-and-pack task records are available.</p>
            )}
          </section>

          <section className="operations-section" aria-labelledby="warehouse-activity-title">
            <div className="operations-section-heading">
              <div>
                <span className="eyebrow">FULFILLMENT WORKLOAD</span>
                <h2 id="warehouse-activity-title">Warehouse activity</h2>
              </div>
            </div>
            {data.warehouses.length > 0 ? (
              <div className="table-scroll operations-table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Warehouse</th>
                      <th>City</th>
                      <th>Orders</th>
                      <th>Open pick/pack tasks</th>
                      <th>Pick pending / in progress / completed</th>
                      <th>Pack pending / in progress / completed</th>
                      <th>Inventory records</th>
                      <th>Available units</th>
                      <th>Reserved units</th>
                      <th>Zero-available records</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.warehouses.map(warehouse => (
                      <tr key={warehouse.warehouse_code}>
                        <td>
                          <strong>{warehouse.warehouse_name}</strong>
                          <small className="operations-subvalue">{warehouse.warehouse_code}</small>
                        </td>
                        <td>{warehouse.city}</td>
                        <td>{warehouse.order_count}</td>
                        <td>{warehouse.open_task_count}</td>
                        <td>
                          {taskCount(warehouse, 'PICK', 'PENDING')} /{' '}
                          {taskCount(warehouse, 'PICK', 'IN_PROGRESS')} /{' '}
                          {taskCount(warehouse, 'PICK', 'COMPLETED')}
                        </td>
                        <td>
                          {taskCount(warehouse, 'PACK', 'PENDING')} /{' '}
                          {taskCount(warehouse, 'PACK', 'IN_PROGRESS')} /{' '}
                          {taskCount(warehouse, 'PACK', 'COMPLETED')}
                        </td>
                        <td>{warehouse.inventory_records}</td>
                        <td>{warehouse.available_units}</td>
                        <td>{warehouse.reserved_units}</td>
                        <td>{warehouse.zero_available_records}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="operations-empty">No warehouse records are available.</p>
            )}
          </section>

          <div className="operations-two-column">
            <section className="operations-section" aria-labelledby="queues-title">
              <div className="operations-section-heading">
                <div>
                  <span className="eyebrow">PENDING + IN-PROGRESS TASKS</span>
                  <h2 id="queues-title">Fulfillment queues</h2>
                </div>
              </div>
              <p className="operations-context">
                Largest recorded open-task queues by warehouse. Counts identify workload, not its cause.
              </p>
              {data.fulfillment_workload.open_tasks_by_warehouse.length > 0 ? (
                <ol className="warehouse-queue-list">
                  {data.fulfillment_workload.open_tasks_by_warehouse.map(item => (
                    <li key={item.warehouse_code}>
                      <span>
                        <strong>{item.warehouse_name}</strong>
                        <small>{item.warehouse_code}</small>
                      </span>
                      <b>{item.open_task_count}</b>
                    </li>
                  ))}
                </ol>
              ) : (
                <p className="operations-empty">No pending or in-progress task queues were returned.</p>
              )}
            </section>

            <section className="operations-section" aria-labelledby="inventory-title">
              <div className="operations-section-heading">
                <div>
                  <span className="eyebrow">STOCK AVAILABILITY</span>
                  <h2 id="inventory-title">Potential shortages</h2>
                </div>
                <span className="operations-total">
                  {data.inventory_summary.zero_available_records} zero-available
                </span>
              </div>
              <p className="operations-context">{data.inventory_summary.shortage_signal}</p>
              {data.zero_available_inventory.length > 0 ? (
                <div className="table-scroll operations-table-scroll">
                  <table>
                    <thead>
                      <tr>
                        <th>Product</th>
                        <th>Warehouse</th>
                        <th>Available</th>
                        <th>Reserved</th>
                        <th>Inventory updated</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.zero_available_inventory.map(item => (
                        <tr key={`${item.warehouse_code}:${item.product_code}`}>
                          <td>
                            <strong>{item.product_name}</strong>
                            <small className="operations-subvalue">{item.product_code}</small>
                          </td>
                          <td>{item.warehouse_code}</td>
                          <td>{item.available_quantity}</td>
                          <td>{item.reserved_quantity}</td>
                          <td>{formatUpdatedAt(item.updated_at)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="operations-empty">No zero-available inventory records were returned.</p>
              )}
            </section>
          </div>

          <section className="operations-section" aria-labelledby="activity-title">
            <div className="operations-section-heading">
              <div>
                <span className="eyebrow">RECORD CREATION VOLUME · UTC</span>
                <h2 id="activity-title">Recent order and task activity</h2>
              </div>
            </div>
            <p className="operations-context">
              Counts use order and task creation timestamps for the last seven UTC dates; they are not status-transition trends.
            </p>
            <div className="table-scroll operations-table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>UTC date</th>
                    <th>Orders created</th>
                    <th>Pick/pack tasks created</th>
                  </tr>
                </thead>
                <tbody>
                  {data.daily_activity.map(day => (
                    <tr key={day.date}>
                      <td>{day.date}</td>
                      <td>{day.orders_created}</td>
                      <td>{day.tasks_created}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <div className="operations-data-note">
            <strong>Data limitations</strong>
            <ul>
              {data.data_limitations.map(note => <li key={note}>{note}</li>)}
            </ul>
            <small>API response time: {formatUpdatedAt(data.generated_at)}</small>
          </div>
        </>
      ) : !error ? (
        <div className="empty-state">No operations data is available.</div>
      ) : null}
    </div>
  )
}
