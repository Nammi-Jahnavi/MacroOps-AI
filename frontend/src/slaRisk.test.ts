import { describe, expect, it, vi } from 'vitest'
import {
  getSlaDeliveryLabel,
  getSlaOrderRowKey,
  loadSLAMonitoringData,
  matchRiskPredictionByOrderId,
  type SLAOrder,
  type SLARiskPredictionData,
} from './slaRisk'

const actualOrders: SLAOrder[] = [
  {
    order_id: 'uuid-a',
    order_number: 'ORD-A',
    order_status: 'DELIVERED',
    promised_delivery_at: '2026-01-01T10:00:00Z',
    delivered_at: '2026-01-01T11:00:00Z',
    sla_status: 'BREACHED',
    minutes_remaining: null,
  },
  {
    order_id: 'uuid-b',
    order_number: 'ORD-B',
    order_status: 'IN_PROGRESS',
    promised_delivery_at: '2026-01-02T10:00:00Z',
    delivered_at: null,
    sla_status: 'ON_TIME',
    minutes_remaining: 120,
  },
]

const predictionData: SLARiskPredictionData = {
  model_identifier: 'synthetic_sla_risk_v1',
  prediction_point: 'pack_completion',
  threshold: 0.5,
  total_orders_examined: 2,
  scored: 2,
  skipped: 0,
  skipped_reason_counts: {},
  predictions: [
    {
      order_id: 'uuid-b',
      order_number: 'ORD-B',
      predicted_breach: false,
      breach_probability: 0.25,
      prediction_timestamp: '2026-01-01T09:30:00Z',
    },
    {
      order_id: 'uuid-a',
      order_number: 'ORD-A',
      predicted_breach: true,
      breach_probability: 0.75,
      prediction_timestamp: '2026-01-01T09:15:00Z',
    },
  ],
  experimental_notice:
    'Experimental model trained on synthetic data. Scores are not calibrated production estimates.',
}

describe('SLA risk frontend integration', () => {
  it('creates unique row keys for multiple deliveries and missing-ID fallbacks', () => {
    const joinedRows: SLAOrder[] = [
      { ...actualOrders[0], delivery_id: 'delivery-a' },
      { ...actualOrders[0], delivery_id: 'delivery-b' },
      { ...actualOrders[1], delivery_id: null },
      actualOrders[1],
    ]
    const keys = joinedRows.map(getSlaOrderRowKey)

    expect(keys).toEqual([
      'delivery:delivery-a',
      'delivery:delivery-b',
      'order:uuid-b',
      'order:uuid-b:3',
    ])
    expect(new Set(keys).size).toBe(joinedRows.length)
    expect(getSlaOrderRowKey(joinedRows[2], 99)).toBe('order:uuid-b')
  })

  it('distinguishes no delivery from an unavailable delivery ID', () => {
    expect(getSlaDeliveryLabel({ ...actualOrders[0], delivery_id: null }))
      .toBe('No delivery record')
    expect(getSlaDeliveryLabel(actualOrders[0]))
      .toBe('Delivery ID unavailable')
    expect(getSlaDeliveryLabel({ ...actualOrders[0], delivery_id: 'delivery-a' }))
      .toBe('delivery-a')
  })

  it('loads successful prediction data without changing actual SLA orders', async () => {
    const apiRequest = vi.fn(async (endpoint: string) => {
      if (endpoint === '/api/sla/orders') return { orders: actualOrders }
      if (endpoint === '/api/sla/risk-predictions') return predictionData
      throw new Error(`Unexpected endpoint: ${endpoint}`)
    }) as never

    const result = await loadSLAMonitoringData(apiRequest)

    expect(result.orders).toEqual(actualOrders)
    expect(result.predictions).toEqual(predictionData)
    expect(result.predictionError).toBe('')
  })

  it('matches predictions by order UUID instead of array position', () => {
    const match = matchRiskPredictionByOrderId(
      predictionData.predictions,
      'uuid-a',
    )

    expect(match?.order_id).toBe('uuid-a')
    expect(match?.breach_probability).toBe(0.75)
  })

  it('returns no prediction for an order with no matching UUID', () => {
    expect(
      matchRiskPredictionByOrderId(predictionData.predictions, 'uuid-missing'),
    ).toBeUndefined()
  })

  it('keeps actual SLA records and reports prediction API failure separately', async () => {
    const apiRequest = vi.fn(async (endpoint: string) => {
      if (endpoint === '/api/sla/orders') return { orders: actualOrders }
      if (endpoint === '/api/sla/risk-predictions') {
        throw new Error('SLA risk model is unavailable.')
      }
      throw new Error(`Unexpected endpoint: ${endpoint}`)
    }) as never

    const result = await loadSLAMonitoringData(apiRequest)

    expect(result.orders).toEqual(actualOrders)
    expect(result.orders[0].sla_status).toBe('BREACHED')
    expect(result.predictions).toBeNull()
    expect(result.predictionError).toContain('unavailable')
  })

  it('rejects a successful response that omits its required orders list', async () => {
    const apiRequest = vi.fn(async () => ({})) as never

    await expect(loadSLAMonitoringData(apiRequest)).rejects.toThrow(
      'SLA response is missing the orders list.',
    )
  })

  it('includes the experimental synthetic-data notice', () => {
    expect(predictionData.experimental_notice).toContain(
      'trained on synthetic data',
    )
  })

  it('does not infer low risk when a prediction is missing', () => {
    const match = matchRiskPredictionByOrderId(
      predictionData.predictions,
      'uuid-not-scored',
    )

    expect(match).toBeUndefined()
  })
})
