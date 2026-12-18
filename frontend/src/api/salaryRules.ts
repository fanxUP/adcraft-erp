import { get, post, put, del } from './index'
import type { PaginatedData, SuccessResponse } from '@/types/api'

export interface SalaryRuleItem {
  id: string
  employee_id: string
  employee_no?: string | null
  employee_name?: string | null
  effective_date: string
  base_salary: number
  social_insurance?: number | null
  remark?: string | null
  created_at?: string | null
  updated_at?: string | null
}

export type SalaryOperationRuleType = 'aerial_allowance' | 'commission' | 'dispatch_allowance'
export type SalaryOperationRuleMethod = 'fixed' | 'per_trip' | 'percentage'
export interface SalaryOperationRuleItem {
  id: string
  rule_type: SalaryOperationRuleType
  name: string
  calculation_method: SalaryOperationRuleMethod
  amount: string | number
  rate?: string | number | null
  monthly_cap?: string | number | null
  effective_from: string
  effective_to?: string | null
  is_enabled: false
  review_status: 'draft' | 'pending_review' | 'approved' | 'rejected'
  reason: string
  review_reason?: string | null
  created_by?: string | null
  reviewed_by?: string | null
  reviewed_at?: string | null
  payroll_effect: false
}

export interface SalaryOperationRuleDraft {
  rule_type: SalaryOperationRuleType
  name: string
  calculation_method: SalaryOperationRuleMethod
  amount: number
  rate?: number | null
  monthly_cap?: number | null
  effective_from: string
  effective_to?: string | null
  reason: string
}

export function getSalaryOperationRules() {
  return get<SalaryOperationRuleItem[]>('/salary-rules/operation-rules')
}

export function createSalaryOperationRule(data: SalaryOperationRuleDraft) {
  return post<SalaryOperationRuleItem>('/salary-rules/operation-rules', data)
}

export function updateSalaryOperationRule(id: string, data: SalaryOperationRuleDraft) {
  return put<SalaryOperationRuleItem>(`/salary-rules/operation-rules/${id}`, data)
}

export function submitSalaryOperationRule(id: string) {
  return post<SalaryOperationRuleItem>(`/salary-rules/operation-rules/${id}/submit`)
}

export function reviewSalaryOperationRule(id: string, decision: 'approved' | 'rejected', reason: string) {
  return post<SalaryOperationRuleItem>(`/salary-rules/operation-rules/${id}/review`, { decision, reason })
}

export function getSalaryRules(params: {
  page?: number
  page_size?: number
  employee_id?: string
}) {
  return get<PaginatedData<SalaryRuleItem>>('/salary-rules/', { params })
}

export function getEmployeeSalaryRule(employeeId: string) {
  return get<SalaryRuleItem>('/salary-rules/employee/' + employeeId)
}

export function createSalaryRule(data: Partial<SalaryRuleItem>) {
  return post<SalaryRuleItem>('/salary-rules/', data)
}

export function updateSalaryRule(id: string, data: Partial<SalaryRuleItem>) {
  return put<SalaryRuleItem>('/salary-rules/' + id, data)
}

export function deleteSalaryRule(id: string) {
  return del<SuccessResponse>('/salary-rules/' + id)
}
