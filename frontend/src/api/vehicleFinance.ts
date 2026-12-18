import { get } from './index'
export interface Option {
  kind: string
  id: string
  name: string
  plate?: string
  brand_model?: string
  status?: string
}
export interface Person {
  kind: string
  person_id: string
  role: string
  name?: string
}
export interface Allocation {
  vehicle_type: string
  vehicle_id: string
  nature: string
  month?: string
  reason?: string
  insurance?: string
  policy_start?: string
  policy_end?: string
  refund_of?: string
  plate?: string
  name?: string
}
export interface Linked {
  vehicle_allocations?: Allocation[]
  personnel_links?: Person[]
  pending_reason?: string
}
export interface Filters {
  vehicle_type?: string
  vehicle_id?: string
  person_id?: string
  ownership_month?: string
  link_state?: string
}
export const directory = async (resource: string) => {
  const list: Option[] = []
  for (let page = 1; ; page++) {
    const batch = await get<Option[]>('/company-accounts/ledger-options/' + resource, { params: { page } })
    list.push(...batch)
    if (batch.length < 50) return list
  }
}
export function draft(source: unknown = {}) {
  const row = source as Linked
  return {
    link: { vehicle_type: '', vehicle_id: '', nature: '', ...row.vehicle_allocations?.[0] },
    people: (row.personnel_links || []).map((p) => ({ ...p })),
    pending: row.pending_reason || '',
  }
}
export type Draft = ReturnType<typeof draft>
export function payload(d: Draft) {
  const a = d.link
  return {
    vehicle_allocations: a.vehicle_id
      ? [
          {
            vehicle_id: a.vehicle_id,
            vehicle_type: a.vehicle_type,
            nature: a.nature,
            month: a.month || null,
            reason: a.reason || null,
            insurance: a.insurance || null,
            policy_start: a.policy_start || null,
            policy_end: a.policy_end || null,
            refund_of: a.refund_of || null,
          },
        ]
      : [],
    personnel_links: d.people.map((p) => ({ kind: p.kind, person_id: p.person_id, role: p.role })),
    pending_reason: d.pending.trim() || null,
  }
}
export function description(row: Linked) {
  const a = row.vehicle_allocations?.[0]
  return [
    a
      ? '已关联 ' +
        [a.plate, a.name, a.nature, a.month, a.insurance, a.policy_start, a.policy_end, a.reason, a.refund_of]
          .filter(Boolean)
          .join(' ')
      : row.pending_reason
        ? '待分配 ' + row.pending_reason
        : '未关联',
    ...(row.personnel_links || []).map((p) => p.role + ' ' + p.name),
  ].join(' · ')
}
export function csvCell(value: unknown) {
  const s = String(value ?? '')
  return '"' + (/^[\s=+@-]/.test(s) ? "'" : '') + s.replace(/"/g, '""') + '"'
}
export function download(name: string, rows: unknown[][]) {
  const url = URL.createObjectURL(
    new Blob(['\ufeff' + rows.map((row) => row.map(csvCell).join(',')).join('\r\n')], {
      type: 'text/csv;charset=utf-8',
    }),
  )
  const a = document.createElement('a')
  a.href = url
  a.download = name + '.csv'
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export interface VehicleMatchBalance {
  source_kind?: string
  matched_amount?: string
  matchable_balance?: string
  allocated_amount?: string
}
