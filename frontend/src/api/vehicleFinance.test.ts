import { expect, it, vi } from 'vitest'
import { csvCell, draft, payload } from './vehicleFinance'
vi.mock('./index', () => ({}))
it('提交只含引用和属性，不回写快照和金额', () => {
  const d = draft({
    vehicle_allocations: [
      { plate: '旧车', amount: 120, vehicle_id: 'abc', vehicle_type: 'aerial', nature: '工资' },
    ],
    personnel_links: [{ kind: 'employee', person_id: 'e', role: '收款人', name: '匿名' }],
  })
  expect(payload(d).vehicle_allocations[0]).not.toHaveProperty('amount')
  expect(payload(d).vehicle_allocations[0]).not.toHaveProperty('plate')
  expect(payload(d).personnel_links[0]).not.toHaveProperty('name')
  expect(payload(draft())).toEqual({ vehicle_allocations: [], personnel_links: [], pending_reason: null })
})
it('导出转义公式及引号', () => {
  expect(csvCell('=1')).toBe('"\'=1"')
  expect(csvCell('a"b')).toBe('"a""b"')
})
