<template>
  <el-dialog
    :model-value="modelValue"
    title="认领已有工资付款"
    width="min(620px, 94vw)"
    :close-on-click-modal="false"
    @update:model-value="emit('update:modelValue', $event)"
    @closed="reset"
  >
    <el-alert
      title="认领只关联已有银行支出，不会新建现金流水。确认后，认领金额会抵减该工资剩余可付额。"
      type="info"
      :closable="false"
      show-icon
      style="margin-bottom: 16px"
    />

    <el-form label-position="top">
      <el-form-item v-if="!salaryId" label="工资单" required>
        <el-select v-model="selectedSalaryId" filterable style="width: 100%" placeholder="选择员工和所属月份" @change="onSalaryChange">
          <el-option
            v-for="item in salaryCandidates"
            :key="item.salary_id"
            :label="`${item.employee_name} · ${item.month} · 剩余 ¥${fmt(item.remaining_amount)}`"
            :value="item.salary_id"
          />
        </el-select>
      </el-form-item>

      <el-form-item v-if="!bankEntryId" label="已登记银行支出" required>
        <el-select v-model="selectedEntryId" filterable style="width: 100%" placeholder="选择收款方与金额匹配的手工流水" @change="onEntryChange">
          <el-option
            v-for="item in entryCandidates"
            :key="item.id"
            :label="`${item.entry_date} · ${item.counterparty_name || '未填写收款方'} · ¥${fmt(item.amount)}（可认领 ¥${fmt(item.available_amount)}）`"
            :value="item.id"
          />
        </el-select>
      </el-form-item>

      <el-descriptions v-if="selectedSalary && selectedEntry" :column="2" border size="small" style="margin-bottom: 16px">
        <el-descriptions-item label="员工">{{ selectedSalary.employee_name }}</el-descriptions-item>
        <el-descriptions-item label="工资所属月">{{ selectedSalary.month }}</el-descriptions-item>
        <el-descriptions-item label="银行流水日期">{{ selectedEntry.entry_date }}</el-descriptions-item>
        <el-descriptions-item label="流水金额">¥{{ fmt(selectedEntry.amount) }}</el-descriptions-item>
        <el-descriptions-item label="工资剩余">¥{{ fmt(salaryRemaining) }}</el-descriptions-item>
        <el-descriptions-item label="流水可认领">¥{{ fmt(selectedEntry.available_amount) }}</el-descriptions-item>
      </el-descriptions>

      <el-form-item v-if="selectedSalary && selectedEntry" label="本次认领金额" required>
        <el-input-number v-model="amount" :min="0.01" :max="maxAmount" :precision="2" :controls="false" style="width: 100%" @change="preview = null" />
      </el-form-item>
    </el-form>

    <el-alert v-if="preview" type="success" :closable="false" show-icon>
      <template #title>影响预览</template>
      <div>工资剩余：¥{{ fmt(preview.salary_available_before) }} → ¥{{ fmt(preview.salary_available_after) }}</div>
      <div>流水可认领：¥{{ fmt(preview.bank_entry_available_before) }} → ¥{{ fmt(preview.bank_entry_available_after) }}</div>
      <div>将新增现金流水：否</div>
    </el-alert>
    <el-empty v-if="loaded && !hasCandidates" description="没有收款方匹配且仍有余额的工资或银行支出" :image-size="72" />

    <template #footer>
      <el-button @click="emit('update:modelValue', false)">取消</el-button>
      <el-button v-if="!preview" type="primary" :loading="loading" :disabled="!(salaryId || selectedSalaryId) || !(bankEntryId || selectedEntryId) || amount <= 0" @click="runPreview">核对影响</el-button>
      <el-button v-else type="primary" :loading="saving" @click="submit">确认认领</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  createSalaryPaymentClaim,
  getSalaryClaimCandidatesForEntry,
  getSalaryClaimCandidatesForSalary,
  getSalaryPaymentHistory,
  previewSalaryPaymentClaim,
  type SalaryClaimCandidateEntry,
  type SalaryClaimCandidateRecord,
  type SalaryClaimPreview,
} from '@/api/salaries'

const props = defineProps<{
  modelValue: boolean
  salaryId?: string | null
  bankEntryId?: string | null
}>()
const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  completed: []
}>()

const loading = ref(false)
const saving = ref(false)
const loaded = ref(false)
const entryCandidates = ref<SalaryClaimCandidateEntry[]>([])
const salaryCandidates = ref<SalaryClaimCandidateRecord[]>([])
const selectedSalaryId = ref('')
const selectedEntryId = ref('')
const salaryRemaining = ref(0)
const salaryTotal = ref(0)
const salaryEmployeeName = ref('')
const salaryMonth = ref('')
const requestId = ref('')
const selectedSalary = computed(() => {
  if (props.salaryId) {
    return { salary_id: props.salaryId, employee_id: '', employee_name: salaryEmployeeName.value, month: salaryMonth.value, remaining_amount: salaryRemaining.value, net_salary: salaryTotal.value, paid_amount: salaryTotal.value - salaryRemaining.value } as SalaryClaimCandidateRecord
  }
  return salaryCandidates.value.find((item) => item.salary_id === selectedSalaryId.value) || null
})
const selectedEntry = computed(() =>
  props.bankEntryId
    ? entryCandidates.value.find((item) => item.id === props.bankEntryId) || null
    : entryCandidates.value.find((item) => item.id === selectedEntryId.value) || null,
)
const maxAmount = computed(() => Math.min(
  props.salaryId ? salaryRemaining.value : selectedSalary.value?.remaining_amount || 0,
  selectedEntry.value?.available_amount || 0,
))
const amount = ref(0)
const preview = ref<SalaryClaimPreview | null>(null)
const hasCandidates = computed(() => props.salaryId ? entryCandidates.value.length > 0 : salaryCandidates.value.length > 0)

function fmt(value: number) {
  return Number(value || 0).toFixed(2)
}

function reset() {
  loading.value = false
  saving.value = false
  loaded.value = false
  entryCandidates.value = []
  salaryCandidates.value = []
  selectedSalaryId.value = ''
  selectedEntryId.value = ''
  salaryRemaining.value = 0
  salaryTotal.value = 0
  salaryEmployeeName.value = ''
  salaryMonth.value = ''
  requestId.value = ''
  amount.value = 0
  preview.value = null
}

function syncAmount() {
  preview.value = null
  if (selectedSalary.value && selectedEntry.value) amount.value = Number(maxAmount.value.toFixed(2))
}

async function loadCandidates() {
  reset()
  if (!props.modelValue) return
  loading.value = true
  try {
    if (props.salaryId) {
      const [entries, history] = await Promise.all([
        getSalaryClaimCandidatesForSalary(props.salaryId),
        getSalaryPaymentHistory(props.salaryId),
      ])
      entryCandidates.value = entries || []
      salaryRemaining.value = history.summary.remaining_amount
      salaryTotal.value = history.net_salary
      salaryEmployeeName.value = history.employee_name
      salaryMonth.value = history.month
      if (entryCandidates.value.length === 1) selectedEntryId.value = entryCandidates.value[0].id
      syncAmount()
    } else if (props.bankEntryId) {
      salaryCandidates.value = await getSalaryClaimCandidatesForEntry(props.bankEntryId) || []
      const candidate = salaryCandidates.value[0]
      if (candidate) {
        entryCandidates.value = [{
          id: props.bankEntryId,
          entry_date: candidate.entry_date,
          amount: candidate.entry_amount,
          available_amount: candidate.entry_available_amount,
          counterparty_name: candidate.counterparty_name,
          summary: candidate.entry_summary,
        }]
      }
      if (salaryCandidates.value.length === 1) selectedSalaryId.value = salaryCandidates.value[0].salary_id
      syncAmount()
    }
  } catch {
    entryCandidates.value = []
    salaryCandidates.value = []
  } finally {
    loading.value = false
    loaded.value = true
    requestId.value = crypto.randomUUID()
  }
}

function onSalaryChange() {
  preview.value = null
  syncAmount()
}

function onEntryChange() {
  preview.value = null
  syncAmount()
}

async function runPreview() {
  if (!selectedSalaryId.value && !props.salaryId) return
  if (!selectedEntryId.value && !props.bankEntryId) return
  loading.value = true
  try {
    const salaryId = props.salaryId || selectedSalaryId.value
    const bankId = props.bankEntryId || selectedEntryId.value
    preview.value = await previewSalaryPaymentClaim(salaryId, { bank_ledger_entry_id: bankId, amount: amount.value })
  } finally {
    loading.value = false
  }
}

async function submit() {
  if (!preview.value) return
  const confirmed = await ElMessageBox.confirm(
    `认领 ¥${fmt(preview.value.claim_amount)} 后工资剩余为 ¥${fmt(preview.value.salary_available_after)}。不会新增现金流水。`,
    '确认认领已有付款',
    { type: 'warning', confirmButtonText: '确认认领', cancelButtonText: '返回核对' },
  ).then(() => true).catch(() => false)
  if (!confirmed) return
  saving.value = true
  try {
    const salaryId = props.salaryId || selectedSalaryId.value
    await createSalaryPaymentClaim(salaryId, {
      bank_ledger_entry_id: props.bankEntryId || selectedEntryId.value,
      amount: preview.value.claim_amount,
      request_id: requestId.value,
    })
    ElMessage.success('已有银行支出已认领，未新增现金流水')
    emit('completed')
    emit('update:modelValue', false)
  } finally {
    saving.value = false
  }
}

watch(() => props.modelValue, (value) => {
  if (value) void loadCandidates()
  else reset()
})
</script>
