import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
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
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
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

export type ReceiptItemInput = {
  回执编号: string
  关联租约: string
  轮次: string
  回执状态?: string
}

export type ReceiptBatchResult = {
  ok: boolean
  message: string
  批次编号?: string
  items: {
    回执编号: string
    关联租约: string
    轮次: string
    签收结果: string
    签收单编号: string
    结案编号: string
    附注: string
  }[]
}

/** 执行器批次提交：后端逐项核验，单项错误不影响同批其他租约。 */
export async function submitReceiptBatch(
  批次编号: string,
  items: ReceiptItemInput[],
  负责人 = '',
): Promise<ReceiptBatchResult> {
  const response = await request('/api/receipt/batches', {
    method: 'POST',
    body: JSON.stringify({ 批次编号, 负责人, items }),
  })
  if (!response.ok) throw new Error('批次签收提交失败')
  return await response.json()
}

/** 重连恢复：批次内未结案项继续办理，已结案项沿用原结案编号。 */
export async function recoverReceiptBatch(批次编号: string): Promise<ReceiptBatchResult> {
  const response = await request(`/api/receipt/batches/${encodeURIComponent(批次编号)}/recover`, {
    method: 'POST',
  })
  if (!response.ok) throw new Error('批次恢复失败')
  return await response.json()
}

/** 执行器补交实际清理凭据，在原签收关联上继续核验。 */
export async function submitReceiptEvidence(
  回执编号: string,
  清理凭据: string,
): Promise<{ ok: boolean; message: string }> {
  const response = await request('/api/receipt/evidence', {
    method: 'POST',
    body: JSON.stringify({ 回执编号, 清理凭据 }),
  })
  if (!response.ok) throw new Error('清理凭据补录失败')
  return await response.json()
}

export type ReturnableStatus = {
  ok: boolean
  回执编号: string
  可退回: string
  结案编号: string
  清理凭据: string
}

/** 网关查询：已签收并清理原结果的回执不可再退回补报。 */
export async function fetchReturnableStatus(回执编号: string): Promise<ReturnableStatus> {
  const response = await request(`/api/receipt/receipts/${encodeURIComponent(回执编号)}/returnable`)
  if (!response.ok) throw new Error('可退回状态查询失败')
  return await response.json()
}
