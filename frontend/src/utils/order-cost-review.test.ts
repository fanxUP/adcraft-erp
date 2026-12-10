import { readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

const srcRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')

function readSource(relativePath: string) {
  return readFileSync(resolve(srcRoot, relativePath), 'utf8')
}

describe('订单与项目成本复核回归', () => {
  it('编辑旧订单时保留不在首批客户列表中的原客户 ID', () => {
    const source = readSource('views/orders/OrderEditor.vue')

    expect(source).toContain('value === order.value?.customer_id')
    expect(source).toContain('await includeLinkedCustomer(order.value?.customer_id)')
    expect(source).toContain('isExistingCustomer(form.customer_id) ? { customer_id: form.customer_id }')
  })

  it('订单成本汇总失败时显示未加载、排除错误合计并允许重试', () => {
    const source = readSource('views/payments/ProjectCostList.vue')

    expect(source).toContain("costSummaryStatus.value = 'error'")
    expect(source).toContain('costMap.value = {}')
    expect(source).toContain("costSummaryStatus === 'error' ? '未加载'")
    expect(source).toContain("costSummaryStatus.value === 'error' ? '未加载' : '加载中'")
    expect(source).toContain('金额未计入本页合计')
    expect(source).toContain('重试加载')
  })
})
