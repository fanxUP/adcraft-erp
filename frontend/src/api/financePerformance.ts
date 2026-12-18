import { get, apiClient } from './index'

export type FinancePerformanceObjectType = 'all' | 'vehicle' | 'aerial'

export interface FinancePerformanceItem {
  vehicle_type: 'vehicle' | 'aerial'
  object_id: string
  plate_number: string
  vehicle_name: string
  business_revenue: string
  included_or_free_amount: string
  received_amount: string
  receivable_amount: string
  direct_cost: string
  independent_cost: string
  labor_cost: string
  confirmed_cost: string
  operating_profit: string | null
  cash_inflow: string
  cash_outflow: string
  cash_net: string
  pending_cost: string
  dispatch_count: number
  job_count: number
  mileage_km: string
  cost_breakdown: Record<string, string>
}

export interface FinancePerformanceResponse {
  period: { start_date: string; end_date: string }
  items: FinancePerformanceItem[]
  unallocated?: {
    bank_entries: { count: number; amount: string }
    expenses: { count: number; amount: string }
    amounts_are_separate_by_source?: boolean
  }
  coverage?: Record<string, string | boolean>
}

export interface FinancePerformanceDetail {
  category: string
  source_id: string
  business_date: string
  amount: string
  status: string
  description?: string | null
  received_amount?: string
  receivable_amount?: string
  settlement_type?: string
  component?: string
  employee_id?: string
}

export interface FinancePerformanceDetailsResponse {
  period: { start_date: string; end_date: string }
  summary: FinancePerformanceItem
  details: FinancePerformanceDetail[]
}

export interface PersonnelActivityItem {
  employee_id: string
  employee_no: string
  employee_name: string
  activity_count: number
  business_days: number
  work_hours: string
  aerial_job_amount_reference: string
  vehicle_distance_km: string
  allocated_labor_cost: string
  activity_details: Array<{
    source_type: string
    source_id: string
    business_date: string
    start_time?: string | null
    end_time?: string | null
    job_amount_reference: string
    distance_km: string
  }>
  amount_is_not_personal_revenue: true
}

export async function getFinanceVehiclePerformance(params: {
  start_date: string
  end_date: string
  object_type?: FinancePerformanceObjectType
}) {
  return get<FinancePerformanceResponse>('/finance/vehicle-performance', { params })
}

export async function getFinanceVehiclePerformanceDetails(params: {
  object_type: 'vehicle' | 'aerial'
  object_id: string
  start_date: string
  end_date: string
}) {
  return get<FinancePerformanceDetailsResponse>('/finance/vehicle-performance/details', { params })
}

export async function getPersonnelActivity(params: {
  start_date: string
  end_date: string
  employee_id?: string
}) {
  return get<{ period: { start_date: string; end_date: string }; items: PersonnelActivityItem[] }>(
    '/finance/personnel-activity', { params },
  )
}

export async function downloadFinanceVehiclePerformance(params: {
  start_date: string
  end_date: string
  object_type?: FinancePerformanceObjectType
}) {
  return apiClient.get('/finance/vehicle-performance/export', { params, responseType: 'blob' })
}
