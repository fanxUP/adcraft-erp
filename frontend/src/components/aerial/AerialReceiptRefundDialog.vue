<template>
  <el-dialog :model-value="modelValue" title="登记高空作业收款退款" width="min(96vw, 720px)" :close-on-click-modal="false" @update:model-value="emit('update:modelValue', $event)">
    <el-alert type="warning" :closable="false" show-icon title="退款会登记为所选账户的一笔支出，并冲减对应作业结算。退款流水作为审计记录保留。" />
    <el-form label-width="110px" class="refund-form">
      <el-form-item label="退款账户" required>
        <el-select v-model="form.account_id" placeholder="选择退款账户" style="width:100%" @change="markDirty">
          <el-option v-for="account in activeAccounts" :key="account.id" :value="account.id" :label="account.label || account.name" />
        </el-select>
      </el-form-item>
      <el-form-item label="退款日期" required>
        <el-date-picker v-model="form.entry_date" type="date" value-format="YYYY-MM-DD" style="width:100%" @change="markDirty" />
      </el-form-item>
      <el-form-item label="退款金额" required>
        <el-input v-model="form.amount" inputmode="decimal" placeholder="0.00" @input="markDirty"><template #prefix>¥</template></el-input>
      </el-form-item>
      <el-form-item label="对方户名">
        <el-input v-model="form.counterparty_name" maxlength="255" placeholder="选填" @input="markDirty" />
      </el-form-item>
      <el-form-item label="流水摘要" required>
        <el-input v-model="form.summary" maxlength="500" @input="markDirty" />
      </el-form-item>
      <el-form-item label="退款原因" required>
        <el-input v-model="form.reason" type="textarea" :rows="2" maxlength="500" show-word-limit @input="markDirty" />
      </el-form-item>
    </el-form>
    <el-button type="primary" plain :loading="previewLoading" :disabled="!canPreview" @click="loadPreview">预览退款影响</el-button>
    <el-descriptions v-if="preview" :column="2" border size="small" class="preview-card">
      <el-descriptions-item label="作业台账">{{ preview.ledger_no }}</el-descriptions-item>
      <el-descriptions-item label="原收款金额">¥{{ money(preview.original_amount) }}</el-descriptions-item>
      <el-descriptions-item label="已退金额">¥{{ money(preview.already_refunded) }}</el-descriptions-item>
      <el-descriptions-item label="本次最多可退">¥{{ money(preview.maximum_refund) }}</el-descriptions-item>
      <el-descriptions-item label="本次退款">¥{{ money(preview.refund_amount) }}</el-descriptions-item>
      <el-descriptions-item label="退款账户">{{ preview.account_name }}</el-descriptions-item>
    </el-descriptions>
    <el-alert v-if="preview" :title="preview.warning" type="info" :closable="false" class="preview-card" />
    <template #footer>
      <el-button @click="emit('update:modelValue', false)">取消</el-button>
      <el-button type="primary" :loading="saving" :disabled="!preview || !form.reason.trim() || !form.summary.trim()" @click="submit">确认登记退款</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { getCompanyAccountOptions, type CompanyAccount } from '@/api/companyAccounts'
import { previewAerialReceiptRefund, registerAerialReceiptRefund, type AerialSettlementReceiptMatch } from '@/api/aerial'
import { businessToday } from '@/utils/datetime'
import { getErrorMessage } from '@/utils/error'

const props = defineProps<{ modelValue: boolean; match: AerialSettlementReceiptMatch | null }>()
const emit = defineEmits<{ 'update:modelValue': [value: boolean]; completed: [] }>()
const accounts = ref<CompanyAccount[]>([])
const preview = ref<Awaited<ReturnType<typeof previewAerialReceiptRefund>> | null>(null)
const previewLoading = ref(false)
const saving = ref(false)
const requestId = ref('')
const form = ref({ account_id: '', entry_date: businessToday(), amount: '', reason: '', counterparty_name: '', summary: '高空作业收款退款' })
const activeAccounts = computed(() => accounts.value.filter(account => account.is_active))
const canPreview = computed(() => !!props.match && !!form.value.account_id && !!form.value.entry_date && Number(form.value.amount) > 0)

function money(value: number | string | null | undefined) { return Number(value || 0).toFixed(2) }
function markDirty() { preview.value = null; requestId.value = '' }

async function load() {
  preview.value = null
  requestId.value = ''
  form.value = { account_id: '', entry_date: businessToday(), amount: '', reason: '', counterparty_name: '', summary: '高空作业收款退款' }
  try {
    accounts.value = await getCompanyAccountOptions()
    form.value.account_id = accounts.value.find(account => account.is_active && account.is_default)?.id || accounts.value.find(account => account.is_active)?.id || ''
  } catch (error) { ElMessage.error(getErrorMessage(error, '加载退款账户失败')) }
}

async function loadPreview() {
  if (!props.match || !canPreview.value) return
  previewLoading.value = true
  try {
    preview.value = await previewAerialReceiptRefund(props.match.id, {
      account_id: form.value.account_id, entry_date: form.value.entry_date, amount: form.value.amount,
    })
  } catch (error) { ElMessage.error(getErrorMessage(error, '退款预览失败')) }
  finally { previewLoading.value = false }
}

async function submit() {
  if (!props.match || !preview.value) return
  saving.value = true
  try {
    requestId.value ||= crypto.randomUUID()
    await registerAerialReceiptRefund(props.match.id, {
      account_id: form.value.account_id, entry_date: form.value.entry_date, amount: form.value.amount,
      request_id: requestId.value, version: preview.value.version, reason: form.value.reason.trim(),
      counterparty_name: form.value.counterparty_name.trim() || undefined, summary: form.value.summary.trim(),
    })
    ElMessage.success('退款已登记，作业结算已更新')
    emit('update:modelValue', false)
    emit('completed')
  } catch (error) { ElMessage.error(getErrorMessage(error, '退款登记失败，请刷新后重新预览')) }
  finally { saving.value = false }
}

watch(() => [props.modelValue, props.match?.id], ([visible]) => { if (visible) void load() })
</script>

<style scoped>
.refund-form { margin-top:16px; }
.preview-card { margin-top:16px; }
</style>
