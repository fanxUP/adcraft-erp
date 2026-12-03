import { h } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { previewBankReceiptUnlink, unlinkBankReceipt } from '@/api/payments'
import { getErrorMessage } from '@/utils/error'
import { formatMoney } from '@/utils/format'

export async function confirmBankReceiptUnlink(entryId: string, expectedPaymentId?: string): Promise<boolean> {
  try {
    const impact = await previewBankReceiptUnlink(entryId)
    if (expectedPaymentId && impact.payment_id !== expectedPaymentId) {
      ElMessage.warning('流水关联已变更，请重新查看收款记录')
      return false
    }
    if (impact.blocked_reason) {
      await ElMessageBox.alert(impact.blocked_reason, '暂无法取消关联', { type: 'warning' })
      return false
    }
    const { value } = await ElMessageBox.prompt(
      h('div', [
        h('p', `${impact.entry_date} 收款 ${formatMoney(Number(impact.amount))} · ${impact.payment_no}`),
        h('p', '确认后流水恢复为待关联，以下合同和订单的已收金额会重新计算。原流水仍计入银行台账。'),
        h('ul', { style: { maxHeight: '180px', overflowY: 'auto', paddingInlineStart: '20px' } },
          impact.allocations.map(row => h('li', [
            row.contract_no, row.order_no || '合同待分配', formatMoney(Number(row.amount)),
          ].filter(Boolean).join(' · '))),
        ),
      ]),
      '取消关联',
      {
        type: 'warning',
        confirmButtonText: '确认取消关联',
        cancelButtonText: '返回',
        inputPlaceholder: '请输入取消关联原因',
        inputValidator: reason => (!!reason?.trim() && reason.trim().length <= 500) || '请输入不超过 500 字的原因',
      },
    )
    await unlinkBankReceipt(entryId, {
      payment_id: impact.payment_id, reason: value.trim(), expected_revision: impact.revision,
    })
    ElMessage.success('已取消关联，流水可重新关联')
    return true
  } catch (error) {
    if (error !== 'cancel' && error !== 'close' && !(error && typeof error === 'object' && 'status' in error)) {
      ElMessage.error(getErrorMessage(error, '取消关联失败'))
    }
    return false
  }
}
