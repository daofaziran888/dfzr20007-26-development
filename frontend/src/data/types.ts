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
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}

/** 瓶样交接：挂在验收报告下的一只实物瓶从交样到归档的完整记录。 */
export type HandoverRow = {
  id: number
  交接单号: string
  报告登记号: string
  委托编号: string
  瓶号: string
  铅封编号: string
  回执编号: string
  交样类型: string
  更正类型: string
  状态: string
  可否送测: boolean | null
  领瓶人: string
  封条证据: string
  双人交样单: string
  登记号补正: { 状态?: string; 补正单号?: string; 原因?: string; 签收人?: string }
  留样准备: Record<string, string | boolean> | null
  退回信息: Record<string, string> | null
  取消信息: Record<string, string> | null
  归档保留: Record<string, string | number | null> | null
  [key: string]: unknown
}

export type HandoverSummary = {
  items: HandoverRow[]
  total: number
  claimable: HandoverRow[]
  reports_with_k2: HandoverRow[]
  reusable_prep: HandoverRow[]
  cancelled: HandoverRow[]
  returns: HandoverRow[]
  archived: HandoverRow[]
}

