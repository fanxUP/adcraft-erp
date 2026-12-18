import { expect, it, vi } from 'vitest'
import { period, type Assignment } from './vehiclePeople'
vi.mock('./index', () => ({}))

it('任职包含起止日，取消优先于期间', () => {
  const row = { start_date: '2026-01-02', end_date: '2026-01-03' } as Assignment
  expect(['01', '02', '03', '04'].map(d => period(row, '2026-01-' + d)))
    .toEqual(['待生效', '任职中', '任职中', '已结束'])
  expect(period({ ...row, cancelled: true }, '2026-01-02')).toBe('已取消')
})
