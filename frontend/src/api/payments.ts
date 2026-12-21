import type { PaymentAccountKind } from './companyAccounts'
import { apiClient, get, post, put, patch, del } from './index'
import { PaginatedData, PaymentResponse, StatementResponse, StatementDetailResponse, ExpenseResponse, ExpenseDeleteConfirmedResponse, SuccessResponse, UploadResponse, DashboardData, DailyReportData, MonthlyReportData, CustomerDebtItem, ProjectCostResponse, ProjectCostImportResponse, ProjectCostSummaryResponse, ProjectCostItemSummaryResponse, AttachmentResponse, DebtResponse, QuoteCostResponse, TaskCompletionDetailsResponse, TaskCompletionKind, TaskCompletionPeriod, TaskCompletionSummary, TaskCompletionType, PayableResponse } from '@/types/api'

type ReceiptFilter = { page?: number; page_size?: number; order_id?: string; contract_id?: string; customer_id?: string }
export function getPayments(params?: ReceiptFilter & { status?: string; archived?: boolean; exclude_bank_receipts?: boolean }) { return get<PaginatedData<PaymentResponse>>('/payments/', { params }) }
export function getPayment(id: string) { return get<PaymentResponse>(`/payments/${id}`) }
export function createPayment(data: Omit<Partial<PaymentResponse>, 'id' | 'payment_no' | 'created_at' | 'created_by'>) { return post<PaymentResponse>('/payments/', data) }
export function voidPayment(id: string, data: { void_reason: string }) { return post<SuccessResponse>(`/payments/${id}/void`, data) }
export type BankReceiptStatus = 'unlinked' | 'linked' | 'review'
export interface BankReceipt {
  id: string
  account_id: string
  account_name: string
  account_last_four: string | null
  entry_date: string
  counterparty_name: string | null
  summary: string | null
  amount: number | string
  order_id: string | null
  order_no: string | null
  payment_id: string | null
  payment_no: string | null
  contract_id: string | null
  contract_no: string | null
  contract_pending_amount?: number | string
  customer_name: string | null
  status: BankReceiptStatus
}
export function getBankReceipts(params: ReceiptFilter & {
  account_id?: string; status?: BankReceiptStatus; start_date?: string; end_date?: string; keyword?: string; entry_id?: string
}) { return get<PaginatedData<BankReceipt>>('/payments/bank-receipts', { params }) }
export function linkBankReceipt(entryId: string, data: {
  contract_id: string; order_id?: string; expected_amount: string | number; expected_date: string
}) { return post<PaymentResponse>(`/payments/bank-receipts/${entryId}/link`, data) }
export interface BankReceiptUnlinkPreview {
  payment_id: string
  payment_no: string
  entry_date: string
  amount: string
  allocations: Array<{ contract_no: string | null; order_no: string | null; amount: string }>
  blocked_reason: string | null
  revision: string
}
export function previewBankReceiptUnlink(entryId: string) {
  return get<BankReceiptUnlinkPreview>(`/payments/bank-receipts/${entryId}/unlink-preview`)
}
export function unlinkBankReceipt(entryId: string, data: { payment_id: string; reason: string; expected_revision: string }) {
  return post<PaymentResponse>(`/payments/bank-receipts/${entryId}/unlink`, data)
}

export interface ContractAllocationPlanLine {
  order_id: string | null
  order_no: string
  project_name: string | null
  amount: string
}

export interface ContractAllocationPlanOrder {
  id: string
  order_no: string
  project_name: string
  department: string | null
  status: string
  total_amount: string
  paid_amount: string
  unpaid_amount: string
  fixed_paid_amount: string
}

export interface ContractAllocationPlanPayment {
  payment_id: string
  payment_no: string
  amount: string
  allocated_total: string
  unallocated_amount: string
  paid_at: string | null
  bank_sourced: boolean
  remark: string | null
  editable: boolean
  lock_reason: string | null
  inferred_legacy: boolean
  allocations: ContractAllocationPlanLine[]
}

export interface ContractAllocationPlan {
  revision: string
  contract: {
    id: string
    contract_no: string
    customer_name: string
    project_name: string
    total_amount: string
    paid_amount: string
    unpaid_amount: string
  }
  orders: ContractAllocationPlanOrder[]
  payments: ContractAllocationPlanPayment[]
}

export function getContractAllocationPlan(contractId: string, paymentId?: string) {
  return get<ContractAllocationPlan>(`/payments/contracts/${contractId}/allocation-adjustments`, { params: { payment_id: paymentId } })
}

export function adjustContractAllocationPlan(contractId: string, data: {
  payment_id?: string
  expected_revision: string
  reason: string
  orders: Array<{ order_id: string; paid_amount: string }>
  contract_unallocated_amount: string
}) {
  return patch<ContractAllocationPlan>(`/payments/contracts/${contractId}/allocation-adjustments`, data)
}

export function uploadReceipt(paymentId: string, file: File) {
  const form = new FormData()
  form.append('file', file)
  return post<UploadResponse>(`/payments/${paymentId}/upload-receipt`, form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
}

export function getStatements(params?: { page?: number; page_size?: number; customer_id?: string; status?: string }) { return get<PaginatedData<StatementResponse>>('/statements/', { params }) }
export function getStatement(id: string) { return get<StatementDetailResponse>(`/statements/${id}`) }
export function createStatement(data: Omit<Partial<StatementResponse>, 'id' | 'statement_no' | 'created_at'>) { return post<StatementResponse>('/statements/', data) }
export function confirmStatement(id: string) { return post<StatementResponse>(`/statements/${id}/confirm`) }

export function getExpenses(params?: { page?: number; page_size?: number; category?: string; start_date?: string; end_date?: string }) { return get<PaginatedData<ExpenseResponse>>('/expenses/', { params }) }
export function getExpense(id: string) { return get<ExpenseResponse>(`/expenses/${id}`) }

export type ExpenditureSource = 'expense' | 'project_cost' | 'outsource'
export type ExpenditureView = 'ledger' | 'disbursements'
export interface ExpenditureRow {
  row_key: string
  source_type: ExpenditureSource
  source_kind: 'expense' | 'project_cost' | 'outsource_task' | 'outsource_payment'
  source_id: string
  source_no: string
  document_id: string | null
  document_type: string | null
  doc_no: string | null
  project_name: string | null
  department: string | null
  supplier_id: string | null
  supplier_name: string | null
  category: string | null
  description: string | null
  source_date: string | null
  last_payment_date: string | null
  source_status: string
  amount: number
  business_amount?: number
  paid_amount?: number
  remaining_amount?: number
  undated_paid_amount?: number
  payment_kind?: 'historical' | 'payable' | 'outsource' | 'reconciled_legacy'
  payment_no?: string | null
  paid_at?: string | null
  payment_method?: string | null
  payment_account_id?: string | null
  payment_account_name?: string | null
  payment_account_active?: boolean | null
  account_assignment_kind?: PaymentAccountKind | null
  account_assignment_id?: string | null
  date_status?: 'confirmed' | 'unverified'
  reconciliation_id?: string | null
  reconciliation_source_type?: 'expense' | 'project_cost' | 'outsource_task' | 'outsource_payment' | null
  reconciliation_source_id?: string | null
  evidence_type?: FinanceEvidenceType | null
  evidence_reference?: string | null
  reconciliation_note?: string | null
}
export interface ExpenditureResult {
  items: ExpenditureRow[]
  total: number
  page: number
  page_size: number
  available_sources: ExpenditureSource[]
  summary: {
    amount: number
    paid_amount?: number
    remaining_amount?: number
    undated_paid_amount?: number
    confirmed_paid_amount?: number
    unverified_paid_amount?: number
    unverified_count?: number
  }
}
export function getExpenditure(view: ExpenditureView, params: {
  page: number; page_size: number; source_type?: ExpenditureSource; keyword?: string
  category?: string; supplier_id?: string; document_id?: string; payment_account_id?: string; account_unassigned?: boolean; outstanding_only?: boolean
  start_date?: string; end_date?: string; date_status?: 'all' | 'confirmed' | 'unverified'
}) {
  return get<ExpenditureResult>(`/expenses/${view}`, { params })
}

export interface FinanceCashflowSummary {
  period: { count: number; amount: number }
  undated: { count: number; amount: number }
  source: 'payments' | 'payments_and_bank_ledger'
  date_basis: 'paid_at'
}

export interface FinanceCostOverlapCandidate {
  row_key: string
  document_id: string
  cost_id: string
  cost_no: string
  category: string
  cost_amount: number
  document_no: string
  project_name: string
  task_id: string
  task_no: string
  task_type: string
  task_status: string
  task_amount: number
  completed_at: string | null
  supplier_name: string
  match_rule: string
  review_status: FinanceCostOverlapDecision | 'pending'
  review_id: string | null
  evidence_type: FinanceEvidenceType | null
  evidence_reference: string | null
  review_note: string | null
  reviewed_at: string | null
}

export type FinanceEvidenceType = 'bank_statement' | 'payment_voucher' | 'other'
export type FinanceCostOverlapDecision = 'confirmed_duplicate' | 'confirmed_not_duplicate' | 'needs_evidence'

export interface FinancePaymentDateReconciliationCreate {
  source_type: 'expense' | 'project_cost' | 'outsource_task' | 'outsource_payment'
  source_id: string
  amount: number
  paid_at: string
  evidence_type: FinanceEvidenceType
  evidence_reference: string
  note?: string
}

export interface FinancePaymentDateReconciliation {
  id: string
  source_type: FinancePaymentDateReconciliationCreate['source_type']
  source_id: string
  amount: number
  paid_at: string
  evidence_type: FinanceEvidenceType
  evidence_reference: string
  note: string | null
  voided_at?: string | null
  void_reason?: string | null
  remaining_undated_amount?: number
}

export interface FinanceCostOverlapReview {
  id: string
  cost_id: string
  task_id: string
  decision: FinanceCostOverlapDecision
  evidence_type: FinanceEvidenceType | null
  evidence_reference: string | null
  note: string | null
  reviewed_at: string | null
}

export interface FinanceCostOverlapReviewWrite {
  cost_id: string
  task_id: string
  decision: FinanceCostOverlapDecision
  evidence_type?: FinanceEvidenceType
  evidence_reference?: string
  note?: string
}

export function getFinanceCashflow(params: { start_date: string; end_date: string }) {
  return get<FinanceCashflowSummary>('/finance-center/cashflow', { params })
}

export function getFinanceCostOverlaps(params: { page: number; page_size: number }) {
  return get<PaginatedData<FinanceCostOverlapCandidate>>('/finance-center/cost-overlaps', { params })
}

export function createFinancePaymentDateReconciliation(data: FinancePaymentDateReconciliationCreate) {
  return post<FinancePaymentDateReconciliation>('/finance-center/payment-reconciliations', data)
}

export function voidFinancePaymentDateReconciliation(id: string, data: { reason: string }) {
  return post<FinancePaymentDateReconciliation>(`/finance-center/payment-reconciliations/${id}/void`, data)
}

export function reviewFinanceCostOverlap(data: FinanceCostOverlapReviewWrite) {
  return post<FinanceCostOverlapReview>('/finance-center/cost-overlaps/reviews', data)
}

export type ExpenseWritePayload = Partial<Omit<ExpenseResponse, 'id' | 'expense_no' | 'created_by' | 'created_at'>> & {
  /** 登记时支付金额；总金额由它与 payable_amount 相加得到。 */
  paid_amount?: number
}

export function createExpense(data: ExpenseWritePayload) { return post<ExpenseResponse>('/expenses/', data) }
export function updateExpense(id: string, data: ExpenseWritePayload) { return put<ExpenseResponse>(`/expenses/${id}`, data) }
export function deleteExpense(id: string) { return del<SuccessResponse>(`/expenses/${id}`) }
export function deleteExpenseConfirmed(
  id: string,
  data: { expected_payment_count: number; expected_paid_amount: number },
) {
  return post<ExpenseDeleteConfirmedResponse>(`/expenses/${id}/delete-confirmed`, data)
}

export function getExpenseAttachments(expenseId: string) {
  return get<AttachmentResponse[]>(`/expenses/${expenseId}/attachments`)
}

export function uploadExpenseAttachment(expenseId: string, file: File) {
  const form = new FormData()
  form.append('file', file)
  return post<AttachmentResponse>(`/expenses/${expenseId}/attachments`, form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
}

export async function downloadExpenseAttachment(
  expenseId: string,
  attachmentId: string,
  download = false,
): Promise<Blob> {
  const response = await apiClient.get(`/expenses/${expenseId}/attachments/${attachmentId}/file`, {
    params: { download },
    responseType: 'blob',
  })
  return response.data as Blob
}

export function deleteExpenseAttachment(expenseId: string, attachmentId: string) {
  return del<SuccessResponse>(`/expenses/${expenseId}/attachments/${attachmentId}`)
}

// ── Payables ──

export function getPayables(params?: {
  page?: number
  page_size?: number
  keyword?: string
  status?: string
  source_type?: string
  supplier_id?: string
}) {
  return get<PaginatedData<PayableResponse>>('/payables/', { params })
}

export function getPayable(sourceType: string, sourceId: string) {
  return get<PayableResponse>(`/payables/${sourceType}/${sourceId}`)
}

export function createPayablePayment(
  sourceType: string,
  sourceId: string,
  data: {
    request_id: string
    amount: number
    payment_account_id: string
    payment_method: string
    paid_at: string
    remark?: string
    receipt_url?: string
  },
) {
  return post<PayableResponse>(`/payables/${sourceType}/${sourceId}/payments`, data)
}

export function voidPayablePayment(
  sourceType: string,
  sourceId: string,
  paymentId: string,
  data: { void_reason: string },
) {
  return post<PayableResponse>(
    `/payables/${sourceType}/${sourceId}/payments/${paymentId}/void`,
    data,
  )
}

export function getDashboard() { return get<DashboardData>('/reports/dashboard') }
export function getDailyReport(date?: string) { return get<DailyReportData>('/reports/daily', { params: { date } }) }
export function getMonthlyReport(year?: number, month?: number) { return get<MonthlyReportData>('/reports/monthly', { params: { year, month } }) }
export function getCustomerDebt() { return get<CustomerDebtItem[]>('/reports/customer-debt') }
export function getTaskCompletionSummary(period: TaskCompletionPeriod) {
  return get<TaskCompletionSummary>('/reports/task-completion/summary', { params: { period } })
}
export function getTaskCompletionDetails(params: {
  period: TaskCompletionPeriod
  kind: TaskCompletionKind
  employee_id?: string
  task_type?: TaskCompletionType
  page?: number
  page_size?: number
}) {
  return get<TaskCompletionDetailsResponse>('/reports/task-completion/details', { params })
}

// ── Project Costs ──

export function getProjectCosts(params?: { page?: number; page_size?: number; order_id?: string; order_item_id?: string; quote_id?: string; category?: string; date_from?: string; date_to?: string }) {
  return get<PaginatedData<ProjectCostResponse>>('/project-costs/', { params })
}
export type ProjectCostCreatePayload = Omit<Partial<ProjectCostResponse>, 'id' | 'cost_no' | 'customer_id' | 'customer_name' | 'project_name' | 'created_by' | 'created_at' | 'cost_date'> & {
  cost_date: string
  quote_id?: string
  order_item_ids?: string[]
}
export function createProjectCost(data: ProjectCostCreatePayload) {
  return post<ProjectCostResponse>('/project-costs/', data)
}
export function updateProjectCost(id: string, data: Partial<Omit<ProjectCostResponse, 'id' | 'cost_no' | 'customer_id' | 'customer_name' | 'project_name' | 'created_by' | 'created_at'>>) {
  return put<ProjectCostResponse>(`/project-costs/${id}`, data)
}
export function deleteProjectCost(id: string) {
  return del<SuccessResponse>(`/project-costs/${id}`)
}

export function batchDeleteProjectCosts(ids: string[]) {
  return del<SuccessResponse>(`/project-costs/batch?cost_ids=${ids.join(',')}`)
}
export function getProjectCostSummary(orderIds: string[]) {
  return get<ProjectCostSummaryResponse>('/project-costs/summary', { params: { order_ids: orderIds.join(',') } })
}
export function getOrderProjectCostItemSummary(orderId: string) {
  return get<ProjectCostItemSummaryResponse>(`/project-costs/orders/${orderId}/item-summary`)
}
export function importProjectCosts(file: File, orderId?: string, quoteId?: string, sourceType: string = 'order', paymentAccountId?: string) {
  const form = new FormData()
  form.append('file', file)
  const params: Record<string, string> = { source_type: sourceType }
  if (paymentAccountId) params.payment_account_id = paymentAccountId
  if (orderId) params.order_id = orderId
  if (quoteId) params.quote_id = quoteId
  return post<ProjectCostImportResponse>('/project-costs/import', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
    params,
  })
}

export function getProjectCostAttachments(costId: string) {
  return get<AttachmentResponse[]>(`/project-costs/${costId}/attachments`)
}

export function uploadProjectCostAttachment(costId: string, file: File) {
  const form = new FormData()
  form.append('file', file)
  // Let the browser/Axios add the multipart boundary automatically.
  return post<AttachmentResponse>(`/project-costs/${costId}/upload`, form)
}

export function deleteProjectCostAttachment(attachmentId: string) {
  return del<SuccessResponse>(`/project-costs/attachments/${attachmentId}`)
}

// ── Cost Debts ──

export function getQuotesForCost(params?: { page?: number; page_size?: number; keyword?: string }) {
  return get<PaginatedData<QuoteCostResponse>>('/project-costs/quotes', { params })
}

export function getProjectCostDocuments(params?: {
  page?: number
  page_size?: number
  source?: 'all' | 'order' | 'quote'
  keyword?: string
  status?: string
}) {
  return get<PaginatedData<import('@/types/api').ProjectCostDocumentResponse>>('/project-costs/documents', { params })
}

export function getCostDebts(params?: { page?: number; page_size?: number; keyword?: string; is_settled?: boolean }) {
  return get<PaginatedData<DebtResponse>>('/project-costs/debts/list', { params })
}

export function settleCostDebt(costId: string, data: { request_id: string; paid_at: string; settle_amount: number; payment_account_id: string; payment_method: string; remark?: string }) {
  return post<ProjectCostResponse>(`/project-costs/${costId}/settle-debt`, data)
}
