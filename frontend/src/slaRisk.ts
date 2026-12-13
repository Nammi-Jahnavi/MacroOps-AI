export type SLAOrder = {
  delivery_id?: string | null
  order_id: string
  order_number: string
  order_status: string
  promised_delivery_at: string | null
  delivered_at: string | null
  sla_status: string
  minutes_remaining: number | null
  minutes_overdue?: number
}

export type SLARiskPrediction = {
  order_id: string
  order_number: string
  predicted_breach: boolean
  breach_probability: number
  prediction_timestamp: string
}

export type SLARiskPredictionData = {
  model_identifier: string
  prediction_point: string
  threshold: number
  total_orders_examined: number
  scored: number
  skipped: number
  skipped_reason_counts: Record<string, number>
  predictions: SLARiskPrediction[]
  experimental_notice: string
}

export type ApiRequest = <T>(
  endpoint: string,
  options?: RequestInit,
) => Promise<T>

export function getSlaOrderRowKey(order: SLAOrder, index: number): string {
  if (order.delivery_id) return `delivery:${order.delivery_id}`
  if (order.delivery_id === null) return `order:${order.order_id}`
  return `order:${order.order_id}:${index}`
}

export function getSlaDeliveryLabel(order: SLAOrder): string {
  if (order.delivery_id === null) return 'No delivery record'
  return order.delivery_id?.trim() || 'Delivery ID unavailable'
}

export function matchRiskPredictionByOrderId(
  predictions: SLARiskPrediction[],
  orderId: string,
) {
  return predictions.find(prediction => prediction.order_id === orderId)
}

export async function loadSLAMonitoringData(apiRequest: ApiRequest) {
  const slaData = await apiRequest<{ orders: SLAOrder[] }>('/api/sla/orders')
  if (!Array.isArray(slaData.orders)) {
    throw new Error('SLA response is missing the orders list.')
  }
  const orders = slaData.orders

  let predictions: SLARiskPredictionData | null = null
  let predictionError = ''

  try {
    predictions = await apiRequest<SLARiskPredictionData>(
      '/api/sla/risk-predictions',
    )
  } catch (error) {
    predictionError = error instanceof Error
      ? error.message
      : 'Unable to load experimental SLA risk predictions.'
  }

  return {
    orders,
    predictions,
    predictionError,
  }
}
