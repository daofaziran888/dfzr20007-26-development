import { request } from './client'
import type { HandoverRow, HandoverSummary } from '@/data/types'

export async function fetchHandoverSummary(reportId?: string): Promise<HandoverSummary> {
  const query = reportId ? `?report_id=${encodeURIComponent(reportId)}` : ''
  const response = await request(`/api/bottle-handovers${query}`)
  if (!response.ok) throw new Error('瓶样交接读取失败')
  return await response.json()
}

export async function submitHandover(values: Record<string, string>): Promise<{ ok: boolean; message: string; handover?: HandoverRow }> {
  const response = await request('/api/bottle-handovers', {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runHandoverAction(
  id: string,
  action: string,
  values: Record<string, string> = {},
): Promise<{ ok: boolean; message: string; handover?: HandoverRow }> {
  const response = await request(`/api/bottle-handovers/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action, ...values }),
  })
  return await response.json()
}
