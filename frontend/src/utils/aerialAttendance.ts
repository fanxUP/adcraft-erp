import type { AerialVehicle, AerialLedger, AerialAttendanceRecord } from '@/api/aerial'

export function vehicleRoster(
  vehicles: Pick<AerialVehicle, 'id' | 'status' | 'plate_number' | 'vehicle_name'>[],
  jobs: Pick<AerialLedger, 'aerial_vehicle_id' | 'plate_number'>[],
  records: Pick<AerialAttendanceRecord, 'vehicle_id'>[],
) {
  const history = new Map<string, string>()
  for (const job of jobs) {
    if (job.aerial_vehicle_id) history.set(job.aerial_vehicle_id, job.plate_number || history.get(job.aerial_vehicle_id) || '')
  }
  for (const { vehicle_id: id } of records) {
    if (id && !history.has(id)) history.set(id, '')
  }
  const rows = []
  for (const vehicle of vehicles) {
    const { id, status, plate_number, vehicle_name } = vehicle
    const readOnly = !['available', 'in_use', 'maintenance'].includes(status)
    if (readOnly && !history.has(id)) continue
    rows.push({ id, name: plate_number + ' ' + vehicle_name, readOnly })
    history.delete(id)
  }
  for (const [id, plate] of history) {
    rows.push({ id, name: plate || '历史车辆 ' + id.slice(0, 8), readOnly: true })
  }
  return rows
}
