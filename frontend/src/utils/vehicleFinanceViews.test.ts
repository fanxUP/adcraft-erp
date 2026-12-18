import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const source = (path: string) => readFileSync(new URL('../' + path, import.meta.url), 'utf8')

describe('vehicle and aerial finance view contracts', () => {
  it('checks action permissions on the aerial ledger', () => {
    const page = source('views/aerial/AerialLedgerList.vue')
    for (const [handler, permission] of [
      ['handleCreate', 'create'], ['handleEdit', 'update'], ['handleDelete', 'delete'],
    ]) {
      const button = page.match(new RegExp('<el-button[^>]*@click="' + handler + '[^>]*>'))?.[0]
      expect(button).toContain("auth.can('aerial:" + permission + "')")
    }
  })

  it.each(['VehicleIncidentList', 'VehicleExpenseList'])('%s does not fetch the user directory', name => {
    const page = source('views/vehicles/' + name + '.vue')
    expect(page).not.toContain('@/api/users')
    expect(page).toContain('getResponsibleOptions()')
  })

  it('labels provisional profit and distinguishes aerial jobs from ordinary dispatches', () => {
    const page = source('components/finance/FinancePerformancePanel.vue')
    expect(page).toContain('暂估经营利润')
    expect(page).toContain("row.vehicle_type === 'aerial' ? row.job_count : row.dispatch_count")
  })

  it.each(['FinancePerformancePanel', 'PersonnelActivityPanel'])('%s uses the currency formatter once', name => {
    const page = source('components/finance/' + name + '.vue')
    expect(page).toContain('return formatMoney(')
    expect(page).not.toContain('¥${formatMoney(')
  })
})
