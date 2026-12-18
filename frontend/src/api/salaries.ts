import { get, post, put, del } from "./index"
import type { PaginatedData, SuccessResponse } from "@/types/api"

export interface SalaryRecordItem {
  id: string; employee_id: string; employee_no?: string | null; employee_name?: string | null
  month: string; base_salary: number; overtime_pay?: number | null; bonus?: number | null
  commission?: number | null; subsidy?: number | null; deduction?: number | null
  net_salary: number; payment_status: string; paid_at?: string | null
  remark?: string | null; created_at?: string | null; updated_at?: string | null
}

export interface SalaryGenerateResult {
  month: string
  created: number
  skipped_no_rule: number
  skipped_exists: number
  errors: string[]
}

export function getSalaries(params: { page?: number; page_size?: number; employee_id?: string; month?: string; payment_status?: string }) {
  return get<PaginatedData<SalaryRecordItem>>("/salaries/", { params })
}
export function createSalary(data: Partial<SalaryRecordItem>) {
  return post<SalaryRecordItem>("/salaries/", data)
}
export function getSalary(id: string) {
  return get<SalaryRecordItem>("/salaries/" + id)
}
export function updateSalary(id: string, data: Partial<SalaryRecordItem>) {
  return put<SalaryRecordItem>("/salaries/" + id, data)
}
export function deleteSalary(id: string) {
  return del<SuccessResponse>("/salaries/" + id)
}
export function generateSalaries(month: string, employee_ids?: string[]) {
  return post<SalaryGenerateResult>("/salaries/generate", { month, employee_ids })
}

export interface SalaryReportRow {
  employee_no: string | null; department: string | null; employee_name: string | null
  attend_days: number; missed_days: number; attendance_bonus: number; performance: number; absent_days: number
  base_salary: number; overtime_hours: number; overtime_pay: number; total_salary: number
  performance_wage: number; meal_subsidy: number; attendance_phone_subsidy: number
  gross: number; social_deduction: number; net_salary: number; social_insurance: number; actual_gross: number
  remark: string | null; prev_month_net: number | null
}
export interface SalaryReportResult { month: string; title: string; rows: SalaryReportRow[] }

export function getSalaryReport(month: string) {
  return get<SalaryReportResult>("/salaries/report", { params: { month } })
}

/* ── 工资网格（考勤式）：指标列 + 可编辑公式 + 单元格 ─────────────────── */

export interface SalaryItem {
  id: string
  key: string
  label: string
  formula: string
  sort_order: number
  is_active: boolean
  is_builtin: boolean
  is_manual: boolean
  group1: string | null
  group2: string | null
}

export interface SalaryGridRow {
  employee_id: string
  salary_id?: string | null
  employee_no: string | null
  employee_name: string
  department: string | null
  values: Record<string, number | null>
  payment_status: string | null
  remark: string | null
  paid_at: string | null
  lock_reason?: string | null
  locked?: boolean
  has_snapshot?: boolean
  expense_id?: string | null
  paid_amount?: number
  remaining_amount?: number
}

export interface SalaryGridResult {
  month: string
  items: SalaryItem[]
  rows: SalaryGridRow[]
}

export interface SalaryComputeResult {
  month: string
  computed: number
  skipped_locked?: number
  warnings?: string[]
  errors: string[]
}

export interface SalarySaveResult {
  month: string
  saved: number
  errors: string[]
}

export function getSalaryItems() {
  return get<SalaryItem[]>("/salaries/items")
}
export function createSalaryItem(data: { key: string; label: string; formula: string; sort_order: number; is_manual?: boolean; group1?: string | null; group2?: string | null }) {
  return post<SalaryItem>("/salaries/items", data)
}
export function updateSalaryItem(id: string, data: { label?: string; formula?: string; sort_order?: number; is_active?: boolean; is_manual?: boolean; group1?: string | null; group2?: string | null }) {
  return put<SalaryItem>("/salaries/items/" + id, data)
}
export function deleteSalaryItem(id: string) {
  return del<unknown>("/salaries/items/" + id)
}

/* ── 工资指标设置模板（命名保存的指标快照，一键应用）──────────────────────── */

export interface SalaryItemSnapshot {
  key: string; label: string; formula: string; sort_order: number
  is_active: boolean; is_manual: boolean; group1: string | null; group2: string | null
}

export interface SalaryItemTemplate {
  id: string; name: string; item_count: number
}

export function getSalaryTemplates() {
  return get<SalaryItemTemplate[]>("/salaries/templates")
}
export function createSalaryTemplate(name: string, items: SalaryItemSnapshot[]) {
  return post<SalaryItemTemplate>("/salaries/templates", { name, items })
}
export function updateSalaryTemplate(id: string, data: { name?: string; items?: SalaryItemSnapshot[] }) {
  return put<SalaryItemTemplate>("/salaries/templates/" + id, data)
}
export function deleteSalaryTemplate(id: string) {
  return del<unknown>("/salaries/templates/" + id)
}
export function applySalaryTemplate(id: string) {
  return post<SalaryItem[]>("/salaries/templates/" + id + "/apply")
}

/* ── 工资参数（每月手工填一个值，公式可引用） ─────────────────────────────── */

export interface SalaryParam {
  id: string
  key: string
  label: string
  sort_order: number
  value: number | null
}

export interface SalaryParamsResult {
  month: string
  params: SalaryParam[]
}

export interface SalaryParamSaveResult {
  month: string
  saved: number
  errors: string[]
}

export function getSalaryParams(month: string) {
  return get<SalaryParamsResult>("/salaries/params", { params: { month } })
}
export function createSalaryParam(data: { key: string; label: string; sort_order: number }) {
  return post<{ id: string; key: string; label: string; sort_order: number }>("/salaries/params", data)
}
export function updateSalaryParam(id: string, data: { label?: string; sort_order?: number }) {
  return put<{ id: string; key: string; label: string; sort_order: number }>("/salaries/params/" + id, data)
}
export function deleteSalaryParam(id: string) {
  return del<unknown>("/salaries/params/" + id)
}
export function saveSalaryParamValues(month: string, values: { key: string; value: number | null }[]) {
  return post<SalaryParamSaveResult>("/salaries/params/save", { month, values })
}
export function getSalaryGrid(month: string) {
  return get<SalaryGridResult>("/salaries/grid", { params: { month } })
}
export function computeSalaryGrid(month: string, employee_ids?: string[]) {
  return post<SalaryComputeResult>("/salaries/grid/compute", { month, employee_ids })
}
export function saveSalaryGrid(
  month: string,
  cells?: { employee_id: string; item_key: string; value: number | null }[],
  payments?: { employee_id: string; payment_status: string }[],
  remarks?: { employee_id: string; remark: string | null }[],
) {
  return post<SalarySaveResult>("/salaries/grid/save", { month, cells, payments, remarks })
}

export function registerSalaryPayment(data: { month: string; employee_id: string; amount: number; paid_at: string; payment_account_id: string; payment_method: string; idempotency_key: string }) {
  return post<unknown>('/salaries/payments', data)
}

export interface SalaryClaimCandidateEntry {
  id: string
  entry_date: string
  amount: number
  available_amount: number
  counterparty_name: string | null
  summary: string | null
}

export interface SalaryClaimCandidateRecord {
  salary_id: string
  employee_id: string
  employee_name: string
  month: string
  net_salary: number
  paid_amount: number
  remaining_amount: number
  payment_status: string
  entry_date: string
  entry_amount: number
  entry_available_amount: number
  counterparty_name: string | null
  entry_summary: string | null
}

export interface SalaryClaimPreview {
  salary_id: string
  employee_name: string
  salary_month: string
  salary_total: number
  already_paid: number
  salary_available_before: number
  bank_entry_id: string
  bank_entry_date: string
  bank_entry_amount: number
  bank_entry_claimed: number
  bank_entry_available_before: number
  claim_amount: number
  salary_available_after: number
  bank_entry_available_after: number
  writes_cash: false
}

export interface SalaryPaymentHistoryItem {
  id: string
  kind: 'payable_payment' | 'historical_claim'
  amount: number
  paid_at: string | null
  status: 'active' | 'voided'
  payment_method: string | null
  remark: string | null
  bank_entry_id: string | null
  counterparty_name?: string | null
}

export interface SalaryPaymentHistory {
  salary_id: string
  employee_name: string
  month: string
  net_salary: number
  summary: { status: string; paid_amount: number; remaining_amount: number; claimed_amount: number; actual_paid_amount: number; paid_at: string | null }
  payments: SalaryPaymentHistoryItem[]
}

export interface SalaryPaymentMonthRow {
  id: string
  employee_id: string
  employee_name: string
  cost_month: string
  payment_date: string
  payment_month: string
  payment_amount: number
  payment_kind: string
  reference_id: string
}

export interface SalaryPaymentMonthReport {
  payment_month: string
  total_amount: number
  count: number
  rows: SalaryPaymentMonthRow[]
}

export interface SalaryAllocationComponent {
  key: string
  label: string
  amount: number
  allocated_amount: number
  unallocated_amount: number
}

export interface SalaryCostAllocation {
  id?: string
  component_key: string
  cost_month: string
  target_type: 'vehicle' | 'aerial' | 'department'
  vehicle_id?: string | null
  aerial_vehicle_id?: string | null
  department?: string | null
  target_name: string
  allocation_method: 'percentage' | 'hours' | 'fixed' | 'manual'
  weight?: number | null
  amount: number
  reason?: string
}

export interface SalaryAllocationPreview {
  salary_record_id: string
  employee_id: string
  employee_name: string
  payroll_month: string
  payment_status: string
  locked: boolean
  snapshot: Record<string, unknown>
  components: SalaryAllocationComponent[]
  version: number
  reason: string | null
  allocations: SalaryCostAllocation[]
}

export interface SalaryAllocationVehicleOption {
  kind: 'vehicle' | 'aerial'
  id: string
  plate: string
  name: string
  status: string
}

export interface SalaryCostAllocationInput {
  component_key: string
  cost_month?: string
  target_type: 'vehicle' | 'aerial' | 'department'
  vehicle_id?: string | null
  aerial_vehicle_id?: string | null
  department?: string | null
  allocation_method: 'percentage' | 'hours' | 'fixed' | 'manual'
  weight?: number
  amount?: number
}

export function getSalaryClaimCandidatesForSalary(salaryId: string) {
  return get<SalaryClaimCandidateEntry[]>(`/salaries/${salaryId}/payment-claims/candidates`)
}

export function getSalaryClaimCandidatesForEntry(bankEntryId: string) {
  return get<SalaryClaimCandidateRecord[]>('/salaries/payment-claims/candidates', { params: { bank_ledger_entry_id: bankEntryId } })
}

export function previewSalaryPaymentClaim(salaryId: string, data: { bank_ledger_entry_id: string; amount: number }) {
  return post<SalaryClaimPreview>(`/salaries/${salaryId}/payment-claims/preview`, data)
}

export function createSalaryPaymentClaim(salaryId: string, data: { bank_ledger_entry_id: string; amount: number; request_id: string }) {
  return post<{ id: string; salary_record_id: string; bank_ledger_entry_id: string; amount: number; is_voided: boolean }>(`/salaries/${salaryId}/payment-claims`, data)
}

export function voidSalaryPaymentClaim(claimId: string, data: { request_id: string; reason: string }) {
  return post<{ id: string; is_voided: boolean }>(`/salary-payment-claims/${claimId}/void`, data)
}

export function getSalaryPaymentHistory(salaryId: string) {
  return get<SalaryPaymentHistory>(`/salaries/${salaryId}/payment-history`)
}

export function getSalaryPaymentMonthReport(month: string) {
  return get<SalaryPaymentMonthReport>('/salaries/payment-month-report', { params: { month } })
}

export function getSalaryAllocationPreview(salaryId: string) {
  return get<SalaryAllocationPreview>(`/salaries/${salaryId}/allocation-preview`)
}

export function saveSalaryCostAllocations(salaryId: string, data: { reason: string; allocations: SalaryCostAllocationInput[] }) {
  return put<SalaryAllocationPreview>(`/salaries/${salaryId}/cost-allocations`, data)
}

export function getSalaryAllocationVehicleOptions(keyword = '', page = 1) {
  return get<SalaryAllocationVehicleOption[]>('/salaries/allocation-options/vehicles', { params: { keyword, page } })
}
