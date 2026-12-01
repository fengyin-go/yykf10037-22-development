import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type {
  ActionResult,
  ClearanceCertificate,
  DispatchVerification,
  EntryRow,
  OverviewResult,
  PageResult,
  ReviewBatch,
  SegmentRow,
} from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
  values: Record<string, unknown> = {},
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action, values }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

// 路段整组复查与通行核查联

export async function listSegments(): Promise<SegmentRow[]> {
  const response = await request('/api/patrol/segments')
  if (!response.ok) throw new Error('路段列表读取失败')
  const payload = (await response.json()) as { items: SegmentRow[] }
  return payload.items
}

export async function listBatches(): Promise<ReviewBatch[]> {
  const response = await request('/api/patrol/batches')
  if (!response.ok) throw new Error('复查批次读取失败')
  const payload = (await response.json()) as { items: ReviewBatch[] }
  return payload.items
}

export async function openBatch(patrolIds: number[], line?: string): Promise<ReviewBatch> {
  const response = await request('/api/patrol/batches', {
    method: 'POST',
    body: JSON.stringify({ patrol_ids: patrolIds, line: line ?? null }),
  })
  const payload = await response.json()
  if (!response.ok) throw new Error(payload?.detail ?? '打开复查批次失败')
  return payload.batch as ReviewBatch
}

export async function confirmBatch(
  batchNo: string,
  results: Array<{
    patrol_id: number
    现场结果?: string
    复查结果?: string
    复查结论?: string
  }>,
  operator = '',
): Promise<ReviewBatch> {
  const response = await request(`/api/patrol/batches/${encodeURIComponent(batchNo)}/confirm`, {
    method: 'POST',
    body: JSON.stringify({ results, operator }),
  })
  const payload = await response.json()
  if (!response.ok) throw new Error(payload?.detail ?? '批量确认复查失败')
  return payload.batch as ReviewBatch
}

export async function reviewSegment(
  patrolId: number,
  result: string,
  scene?: string,
): Promise<ReviewBatch> {
  const response = await request(`/api/patrol/segments/${patrolId}/review`, {
    method: 'POST',
    body: JSON.stringify({ 复查结果: result, 现场结果: scene ?? null }),
  })
  const payload = await response.json()
  if (!response.ok) throw new Error(payload?.detail ?? '登记复查结果失败')
  return payload.batch as ReviewBatch
}

export async function listClearances(query: {
  segment?: string
  vehicle_no?: string
  originals_only?: boolean
} = {}): Promise<ClearanceCertificate[]> {
  const params = new URLSearchParams()
  if (query.segment) params.set('segment', query.segment)
  if (query.vehicle_no) params.set('vehicle_no', query.vehicle_no)
  if (query.originals_only) params.set('originals_only', 'true')
  const response = await request(`/api/patrol/clearances?${params.toString()}`)
  if (!response.ok) throw new Error('通行核查联读取失败')
  const payload = (await response.json()) as { items: ClearanceCertificate[] }
  return payload.items
}

export async function preflightDispatch(entryId: number): Promise<DispatchVerification> {
  const response = await request(`/api/transport/${entryId}/preflight`)
  if (!response.ok) throw new Error('发车核验读取失败')
  return (await response.json()) as DispatchVerification
}

// 跨模块协同接口

export interface EventImpactResult {
  灾害事件: string
  事件状态: string
  发生地点: string
  影响范围: string
  关联模块: Array<{
    module: string
    count: number
    entries: Array<{
      id: number
      模块: string
      标识: string
      状态: string
      待处理: boolean
      异常: boolean
    }>
  }>
  总关联记录数: number
}

export async function getEventImpact(eventId: number): Promise<EventImpactResult> {
  const response = await request(`/api/cross-module/event-impact/${eventId}`)
  if (!response.ok) throw new Error('灾害影响链查询失败')
  return await response.json()
}

export interface StockCheckResult {
  请求数量: number
  可用储量: number
  是否充足: boolean
  匹配站点: Array<{
    站点名称: string
    现存数量: number
  }>
  短缺数量: number
}

export async function checkStock(material: string, quantity: number): Promise<StockCheckResult> {
  const response = await request(`/api/cross-module/stock-check?material_name=${encodeURIComponent(material)}&quantity=${quantity}`)
  if (!response.ok) throw new Error('储量查询失败')
  return await response.json()
}