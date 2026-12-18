import { expect, it } from 'vitest'
import { vehicleRoster } from './aerialAttendance'

it('可用、使用中、维修中可录入，停用和报废仅保留当月历史', () => {
  const vehicles = ['available', 'in_use', 'maintenance', 'disabled', 'scrapped'].map(status =>
    ({ id: status, status, plate_number: status, vehicle_name: '车' }))
  const rows = vehicleRoster(vehicles, [{ aerial_vehicle_id: 'disabled' }], [{ vehicle_id: 'scrapped' }])
  expect(rows.map(r => r.readOnly)).toEqual([false, false, false, true, true])
  expect(vehicleRoster(vehicles, [], []).map(r => r.id)).toEqual(['available', 'in_use', 'maintenance'])
})

it('已删除车辆按 ID 保留历史，重复作业和考勤不产生重复行', () => {
  const job = { aerial_vehicle_id: 'old', plate_number: '旧车牌' }
  const rows = vehicleRoster([], [job, job], [{ vehicle_id: 'old' }, { vehicle_id: 'other' }])
  expect(rows).toHaveLength(2)
  expect(rows[0]).toMatchObject({ id: 'old', name: '旧车牌', readOnly: true })
  expect(rows[1].readOnly).toBe(true)
})
