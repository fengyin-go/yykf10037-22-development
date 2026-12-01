/** 纯前端数据层的公共类型：与全栈版后端返回的结构保持一致，换回后端时页面不用改。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
  entry?: EntryRow | null
  detail?: Record<string, unknown>
}

export type SegmentRow = EntryRow & {
  路段?: string
  所属线路?: string
  现场结果?: string
  复查结果?: string
  复查结论?: string
  复查批次?: string
  通行核查联?: string
}

export type ClearanceCertificate = {
  cert_no: string
  '核查联号': string
  原件: boolean
  是否原件: boolean
  parent_no: string | null
  车辆编号: string | null
  路段: string
  batch_no: string
  status: string
  version: number
  issued_at: string
  consumed_at: string
  consumed_by: string
  note: string
}

export type ReviewBatch = {
  batch_no: string
  '批次号': string
  线路: string
  status: string
  状态: string
  segment_ids: number[]
  segments: Array<{
    patrol_id: number
    路段: string
    巡逻区域: string
    现场结果: string
    复查结果: string
    复查结论: string
    核查联号: string
    复查时间: string
    核查联: ClearanceCertificate[]
  }>
  done: boolean
  created_at: string
  completed_at: string
  operator: string
  remark: string
}

export type DispatchCheck = {
  路段: string
  是否放行: boolean
  原因: string
  原件核查联?: string
  车辆核查联?: string
  是否原件?: boolean
}

export type DispatchVerification = {
  ok: boolean
  message: string
  route: string[]
  checks: DispatchCheck[]
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
