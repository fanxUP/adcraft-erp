import { expect, it, vi } from 'vitest'
import { get } from './index'
import { getAttendanceBusinessSources } from './attendance'

vi.mock('./index', () => ({ get: vi.fn() }))

it.each(['', 'pending', 'confirmed', 'rejected'])('filters business evidence with status "%s"', async status => {
  const dates = { date_from: '2026-12-01', date_to: '2026-12-18' }
  await getAttendanceBusinessSources({ ...dates, status })
  expect(get).toHaveBeenLastCalledWith('/attendance/business-sources', {
    params: status ? { ...dates, status } : dates,
  })
})
