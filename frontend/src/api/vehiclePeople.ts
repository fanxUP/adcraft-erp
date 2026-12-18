import { get, post, patch } from './index'

export interface EmployeeOption { id: string; name: string; employee_no: string }
export const roles = { driver: '驾驶员', operator: '操作员', assistant: '助手' }
export interface Assignment {
  id: string
  name: string
  plate_number: string
  role: keyof typeof roles
  aerial_vehicle_id?: string
  start_date: string
  end_date?: string
  version: number
  cancelled: boolean
  is_default: boolean
}
const path = '/employee-vehicle-assignments'
export const employeeOptions = (keyword: string) =>
  get<EmployeeOption[]>('/employees/vehicle-options', { params: { keyword } })
export const assignments = (params: Record<string, string>) => get<Assignment[]>(path, { params })
export const addAssignment = (data: Record<string, unknown>) => post(path, data)
export const endAssignment = (id: string, data: Record<string, unknown>) => patch(path + '/' + id, data)

export function period(row: Assignment, today: string) {
  if (row.cancelled) return '已取消'
  if (row.start_date > today) return '待生效'
  return row.end_date && row.end_date < today ? '已结束' : '任职中'
}
