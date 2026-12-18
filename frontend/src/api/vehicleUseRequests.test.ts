import { expect, it, vi } from 'vitest'
import { get, post } from './index'
import { getVehicleUseRequests, createVehicleUseRequest } from './vehicleUseRequests'
import { getResponsibleOptions } from './vehicles'

vi.mock('./index', () => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() }))

it('uses the registered collection route for both list and create', async () => {
  await getVehicleUseRequests({ page: 1 })
  await createVehicleUseRequest({ reason: '外勤' })
  expect(get).toHaveBeenCalledWith('/vehicle-use-requests/', { params: { page: 1 } })
  expect(post).toHaveBeenCalledWith('/vehicle-use-requests/', { reason: '外勤' })
})

it('loads only the vehicle responsible person projection', async () => {
  await getResponsibleOptions()
  expect(get).toHaveBeenCalledWith('/vehicles/responsible-options')
})
