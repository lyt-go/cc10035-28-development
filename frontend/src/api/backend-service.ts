import { fetchJson, request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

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

// ==================== 入站核准专属接口 ====================

const INBOUND_BASE = '/api/inbound_approval'

export type FieldDecision = {
  field: string
  actual_value: number | string
  decision: '允许' | '拒绝'
  catalog_rev: string
  catalog_snapshot: {
    model: string
    catalog_rev: string
    qualified_fields: string[]
    effective_at: string | null
    decided_at: string
  }
  basis: string
  decided_at: string
}

export type RejectedEvidence = {
  field: string
  actual_value: number | string
  reason: string
  catalog_snapshot: FieldDecision['catalog_snapshot']
}

export type ApprovalOrder = {
  order_id: string
  frame_id: string
  device: { device_id: string; model: string; protocol: string; device_name: string }
  protocol: string
  raw_hex: string
  received_at: string
  parsed_fields: Record<string, number>
  admitted_catalog: {
    model: string
    rev: string
    qualified_fields: string[]
    effective_at: string | null
  }
  field_decisions: FieldDecision[]
  rejected_evidence: RejectedEvidence[]
  revision: {
    admitted_rev: string
    draft_rev: string | null
    draft_fields: string[]
    published_rev: string | null
    recheck_fields: string[]
    notice: string
  }
  sampled_fields: string[]
  status: string
  pending: boolean
  abnormal: boolean
  timeline: { at: string; event: string; detail: string }[]
  related_samples: {
    sample_id: string
    device_id: string
    model: string
    field: string
    value: number
    qualification_rev: string
    source_order: string
    sampled_at: string
  }[]
}

export type CatalogRevision = {
  rev: string
  qualified_fields: string[]
  effective_at: string | null
  status: string
  change_note: string
}

export type Catalog = {
  model: string
  model_name: string
  revisions: CatalogRevision[]
}

export type InboundSample = {
  sample_id: string
  device_id: string
  model: string
  field: string
  value: number
  qualification_rev: string
  qualification_basis: string
  source_order: string
  source_frame: string
  sampled_at: string
}

async function inboundPost<T>(path: string): Promise<T> {
  const response = await request(`${INBOUND_BASE}${path}`, { method: 'POST' })
  if (!response.ok) {
    const detail = (await response.json().catch(() => null))?.detail ?? '操作未被接受'
    throw new Error(detail)
  }
  return (await response.json()) as T
}

export function resetInboundDemo(): Promise<{ ok: boolean; message: string }> {
  return inboundPost('/demo/reset')
}

export async function fetchInboundCatalogs(): Promise<Catalog[]> {
  return (await fetchJson<{ items: Catalog[] }>(`${INBOUND_BASE}/catalogs`)).items
}

export function fetchOrderDetail(orderId: string): Promise<ApprovalOrder> {
  return fetchJson<ApprovalOrder>(`${INBOUND_BASE}/orders/${orderId}/detail`)
}

export function confirmInboundOrder(orderId: string) {
  return inboundPost<{ ok: boolean; message: string; order: ApprovalOrder }>(
    `/orders/${orderId}/actions/confirm`,
  )
}

export function reviewInboundRevision(orderId: string) {
  return inboundPost<{ ok: boolean; message: string; order: ApprovalOrder }>(
    `/orders/${orderId}/actions/review-revision`,
  )
}

export function recheckInboundOrder(orderId: string) {
  return inboundPost<{ ok: boolean; message: string; order: ApprovalOrder }>(
    `/orders/${orderId}/actions/recheck`,
  )
}

export function publishCatalogRevision(model: string, revId: string) {
  return inboundPost<{
    ok: boolean
    message: string
    effective_at: string
    affected_orders: string[]
  }>(`/catalogs/${model}/revisions/${revId}/publish`)
}

export async function ingestInboundFrame(
  deviceId: string,
  values: Record<string, number>,
  rawHex?: string,
): Promise<{ ok: boolean; message: string; order: ApprovalOrder }> {
  const response = await request(`${INBOUND_BASE}/frames`, {
    method: 'POST',
    body: JSON.stringify({ device_id: deviceId, values, raw_hex: rawHex ?? null }),
  })
  if (!response.ok) {
    const detail = (await response.json().catch(() => null))?.detail ?? '帧入站失败'
    throw new Error(detail)
  }
  return await response.json()
}

export async function fetchInboundSamples(deviceId?: string): Promise<InboundSample[]> {
  const query = deviceId ? `?device_id=${encodeURIComponent(deviceId)}` : ''
  return (await fetchJson<{ items: InboundSample[] }>(`${INBOUND_BASE}/samples${query}`)).items
}
