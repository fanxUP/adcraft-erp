<template>
  <el-dialog :model-value="modelValue" :title="mode === 'new' ? '登记收款并关联作业' : '关联已有银行收入'" width="min(96vw, 980px)" :close-on-click-modal="false" @update:model-value="emit('update:modelValue', $event)">
    <el-alert type="info" :closable="false" show-icon :title="preview?.warning || (mode === 'new' ? '本操作会在所选账户登记一笔收入，并在同一事务中关联所选高空作业。' : '只建立现有现金流水与高空作业结算的关联，不会再次登记现金收入。请核对银行流水和每条作业。')" />
    <el-radio-group v-if="allowRegisterNew && !fixedBankEntryId" v-model="mode" class="mode-switch" @change="onModeChange">
      <el-radio-button value="new">登记新收款</el-radio-button>
      <el-radio-button value="existing">关联已有收入</el-radio-button>
    </el-radio-group>
    <div v-if="mode === 'new'" class="new-receipt-form">
      <el-select v-model="newReceipt.account_id" placeholder="选择收款账户" style="min-width:240px" @change="markDirty">
        <el-option v-for="account in activeAccounts" :key="account.id" :value="account.id" :label="account.label || account.name" />
      </el-select>
      <el-date-picker v-model="newReceipt.entry_date" type="date" value-format="YYYY-MM-DD" placeholder="收款日期" @change="markDirty" />
      <el-input :model-value="totalAllocationAmount" readonly class="receipt-total"><template #prepend>收款金额</template><template #append>元</template></el-input>
      <el-input v-model="newReceipt.counterparty_name" maxlength="255" placeholder="对方户名（选填）" @input="markDirty" />
      <el-input v-model="newReceipt.summary" maxlength="500" placeholder="流水摘要" @input="markDirty" />
    </div>
    <div v-if="mode === 'existing'" class="source-row">
      <el-input v-model="keyword" placeholder="搜索对方户名、分类或摘要" clearable @keyup.enter="loadSources" />
      <el-button :loading="sourcesLoading" @click="loadSources">搜索流水</el-button>
      <el-select v-model="selectedBankEntryId" placeholder="选择已有收入流水" filterable style="min-width:420px;max-width:100%" :disabled="!!fixedBankEntryId" @change="markDirty">
        <el-option v-for="source in sources" :key="source.id" :value="source.id" :label="sourceLabel(source)">
          <div class="source-option">
            <strong>{{ source.entry_date }} · {{ source.counterparty_name || '对方户名未填' }} · ¥{{ money(source.available_amount) }} 可用</strong>
            <small>{{ source.account_name }} · {{ source.category || '无分类' }} · {{ source.summary || '无摘要' }}</small>
            <small v-if="source.order_id" class="warn">该流水已有订单关联，请确认本次作业没有重复计入订单收入。</small>
          </div>
        </el-option>
      </el-select>
    </div>

    <div class="allocation-heading">
      <strong>作业分配</strong>
      <span v-if="mode === 'existing' && selectedSource">可用 ¥{{ money(selectedSource.available_amount) }} · 已分配 ¥{{ totalAllocationAmount }} · 剩余 ¥{{ money(remainingCents / 100) }}</span>
      <el-button v-if="!fixedLedgerId && moreLedgers" size="small" :loading="sourceLoading" @click="nextPage">加载更多作业</el-button>
      <el-button v-if="!fixedLedgerId" size="small" :disabled="allocations.length >= 50" @click="addLine()">添加作业</el-button>
    </div>
    <el-alert v-if="allocationError" type="warning" :title="allocationError" :closable="false" />
    <el-table :data="allocations" row-key="key" border size="small">
      <el-table-column label="作业台账" min-width="280">
        <template #default="{ row }">
          <el-select v-model="row.ledger_id" filterable placeholder="选择未结清作业" style="width:100%" :disabled="!!fixedLedgerId" @change="onLedgerChange(row)">
            <el-option v-for="ledger in ledgers" :key="ledger.id" :value="ledger.id" :label="`${ledger.ledger_no} · ${ledger.customer_name || '未填客户'} · 欠 ¥${money(ledger.unpaid_amount)}`" />
          </el-select>
        </template>
      </el-table-column>
      <el-table-column v-if="mode === 'existing'" label="结算目标" min-width="260">
        <template #default="{ row }">
          <el-select v-model="row.settlement_id" clearable placeholder="新建结算（已有流水）" style="width:100%" @change="markDirty">
            <el-option v-for="settlement in settlementOptions[row.ledger_id] || []" :key="settlement.id" :value="settlement.id" :label="`已有 ¥${money(settlement.amount)} · ${settlement.payment_time?.slice(0,10) || '无日期'}`" />
          </el-select>
        </template>
      </el-table-column>
      <el-table-column label="分配金额" width="180" align="right">
        <template #default="{ row }"><el-input v-model="row.amount" inputmode="decimal" placeholder="0.00" @input="markDirty"><template #prefix>¥</template></el-input></template>
      </el-table-column>
      <el-table-column v-if="!fixedLedgerId" label="操作" width="70">
        <template #default="{ $index }"><el-button text type="danger" :disabled="allocations.length < 2" @click="allocations.splice($index, 1); markDirty()">移除</el-button></template>
      </el-table-column>
    </el-table>

    <el-form-item :label="mode === 'new' ? '登记说明' : '匹配依据'" class="reason-field">
      <el-input v-model="reason" maxlength="500" show-word-limit placeholder="例如：按到账凭证分配至对应高空车作业" @input="markDirty" />
    </el-form-item>
    <el-button type="primary" plain :loading="previewLoading" :disabled="!canPreview" @click="doPreview">预览金额影响</el-button>
    <el-descriptions v-if="preview" :column="3" border size="small" class="preview-card">
      <el-descriptions-item label="银行流水金额">¥{{ money(preview.bank_entry.amount) }}</el-descriptions-item>
      <el-descriptions-item label="本次匹配">¥{{ money(preview.total_requested) }}</el-descriptions-item>
      <el-descriptions-item label="匹配后可用余额">¥{{ money(preview.cash_remaining_after) }}</el-descriptions-item>
    </el-descriptions>
    <el-table v-if="preview" :data="preview.allocations" size="small" border class="preview-table">
      <el-table-column prop="ledger_no" label="作业台账" width="180" />
      <el-table-column label="方式" width="140"><template #default="{ row }">{{ row.mode === 'created_settlement' ? '由既有流水建结算' : '关联已有结算' }}</template></el-table-column>
      <el-table-column label="分配金额" width="130" align="right"><template #default="{ row }">¥{{ money(row.amount) }}</template></el-table-column>
      <el-table-column label="匹配后作业欠款" align="right"><template #default="{ row }">¥{{ money(row.remaining_after) }}</template></el-table-column>
    </el-table>
    <template #footer>
      <el-button @click="emit('update:modelValue', false)">关闭</el-button>
      <el-button type="primary" :loading="saving" :disabled="!preview || !reason.trim() || (mode === 'new' && !newReceipt.summary.trim())" @click="save">{{ mode === 'new' ? '确认登记并关联' : '确认关联' }}</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { getCompanyAccountOptions, type CompanyAccount } from '@/api/companyAccounts'
import { newRequestId } from '@/utils/requestId'
import { businessToday } from '@/utils/datetime'
import {
  createAerialReceiptMatch, createNewAerialReceipt, getAerialLedger, getAerialLedgerSettlements, getAerialLedgers,
  getAerialReceiptSources, previewAerialReceiptMatch, previewNewAerialReceipt,
  type AerialLedger, type AerialReceiptMatchPreview, type AerialReceiptSource, type AerialSettlement,
} from '@/api/aerial'
import { getErrorMessage } from '@/utils/error'

const props = defineProps<{ modelValue: boolean; bankEntryId?: string | null; ledgerId?: string | null; allowRegisterNew?: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [value: boolean]; completed: [] }>()
const sources = ref<AerialReceiptSource[]>([])
const ledgers = ref<AerialLedger[]>([])
const settlementOptions = ref<Record<string, AerialSettlement[]>>({})
const allocations = ref<Array<{ key: number; ledger_id: string; settlement_id: string; amount: string }>>([])
const sourceLoading = ref(false)
const sourcesLoading = ref(false)
const previewLoading = ref(false)
const saving = ref(false)
const keyword = ref('')
const selectedBankEntryId = ref('')
const reason = ref('按银行收款凭证核销高空车作业')
const preview = ref<AerialReceiptMatchPreview | null>(null)
const mode = ref<'existing' | 'new'>('existing')
const accounts = ref<CompanyAccount[]>([])
const newReceipt = ref({ account_id: '', entry_date: businessToday(), counterparty_name: '', summary: '高空作业收款' })
let requestId = ''
let keySeq = 0
const fixedBankEntryId = computed(() => props.bankEntryId || '')
const fixedLedgerId = computed(() => props.ledgerId || '')
const activeAccounts = computed(() => accounts.value.filter(account => account.is_active))
const totalAllocationAmount = computed(() => allocations.value.reduce((sum, item) => sum + (Number(item.amount) || 0), 0).toFixed(2))
const moreLedgers = ref(false)
let page = 0
let generation = 0
const selectedSource = computed(() => sources.value.find(row => row.id === selectedBankEntryId.value))
const remainingCents = computed(() => Math.round(Number(selectedSource.value?.available_amount || 0)*100) - Math.round(Number(totalAllocationAmount.value)*100))
const allocationError = computed(() => {
  if (mode.value === 'existing' && selectedBankEntryId.value && !sourcesLoading.value) {
    if (!selectedSource.value) return '该流水已占用或没有可用余额，请核对收款记录'
    if (remainingCents.value < 0) return '超出可用余额 ¥'+ money(-remainingCents.value / 100)
  }
  const ids = allocations.value.map(row => row.ledger_id).filter(Boolean)
  if (ids.length !== new Set(ids).size) return '同一作业只能分配一次'
  if (allocations.value.some(row => row.amount && !/^\d+(\.\d{1,2})?$/.test(row.amount))) return '分配金额最多保留两位小数'
  return ''
})
const canPreview = computed(() => !allocationError.value && allocations.value.length > 0 && allocations.value.every(item => item.ledger_id && Number(item.amount) > 0) && (mode.value === 'existing' ? !!selectedBankEntryId.value : !!newReceipt.value.account_id && !!newReceipt.value.entry_date && Number(totalAllocationAmount.value) > 0))

function money(value: number | string | null | undefined) { return Number(value || 0).toFixed(2) }
function sourceLabel(source: AerialReceiptSource) {
  return `${source.entry_date} · ${source.counterparty_name || '对方户名未填'} · ${source.category || '无分类'} · 可用 ¥${money(source.available_amount)}`
}
function resetPreview() { preview.value = null }
let revision = 0
function markDirty() { revision++; resetPreview(); requestId = '' }
function onModeChange() {
  markDirty()
  selectedBankEntryId.value = ''
  if (mode.value === 'new' && !accounts.value.length) void loadAccounts()
  if (mode.value === 'existing' && !sources.value.length) void loadSources()
}
function addLine(ledgerId = '') { allocations.value.push({ key: ++keySeq, ledger_id: ledgerId, settlement_id: '', amount: '' }); markDirty() }

async function loadAccounts() {
  try {
    accounts.value = await getCompanyAccountOptions()
    if (!newReceipt.value.account_id || !accounts.value.some(account => account.id === newReceipt.value.account_id && account.is_active)) {
      newReceipt.value.account_id = accounts.value.find(account => account.is_active && account.is_default)?.id || accounts.value.find(account => account.is_active)?.id || ''
    }
  } catch (error) { ElMessage.error(getErrorMessage(error, '加载收款账户失败')) }
}

async function loadSources() {
  sourcesLoading.value = true
  try {
    sources.value = await getAerialReceiptSources({ keyword: keyword.value || undefined, entry_id: fixedBankEntryId.value || undefined, limit: 200 })
    if (fixedBankEntryId.value) selectedBankEntryId.value = fixedBankEntryId.value
  } catch (error) { ElMessage.error(getErrorMessage(error, '加载银行收入流水失败')) }
  finally { sourcesLoading.value = false }
}

async function nextPage() {
  const current = generation
  sourceLoading.value = true
  try {
    const result = await getAerialLedgers({ page: page+1, page_size: 100 })
    if (current !== generation) return
    page++
    moreLedgers.value = page*100 < result.total
    const known = new Set(ledgers.value.map(row => row.id))
    ledgers.value.push(...result.items.filter(row => !known.has(row.id) && row.unpaid_amount > 0 &&
      !['free','included_in_order'].includes(row.payment_status)))
  } catch (error) { ElMessage.error(getErrorMessage(error, '加载高空作业台账失败')) }
  finally { if (current === generation) sourceLoading.value = false }
}

async function loadLedgers() {
  sourceLoading.value = true
  try {
    if (fixedLedgerId.value) {
      const ledger = await getAerialLedger(fixedLedgerId.value)
      ledgers.value = [ledger]
      allocations.value = [{ key: ++keySeq, ledger_id: ledger.id, settlement_id: '', amount: String(ledger.unpaid_amount || '') }]
      await loadSettlements(ledger.id)
    } else {
      page = 0
      moreLedgers.value = true
      ledgers.value = []
      addLine()
      await nextPage()
    }
  } catch (error) { ElMessage.error(getErrorMessage(error, '加载高空作业台账失败')) }
  finally { sourceLoading.value = false }
}

async function loadSettlements(ledgerId: string) {
  try { settlementOptions.value[ledgerId] = (await getAerialLedgerSettlements(ledgerId)).filter(row => !row.is_voided) }
  catch { settlementOptions.value[ledgerId] = [] }
}

async function onLedgerChange(row: { ledger_id: string; settlement_id: string; amount: string }) {
  row.settlement_id = ''
  const ledger = ledgers.value.find(item => item.id === row.ledger_id)
  row.amount = String(ledger?.unpaid_amount || '')
  if (row.ledger_id && !settlementOptions.value[row.ledger_id]) await loadSettlements(row.ledger_id)
  markDirty()
}

async function load() {
  generation++
  sources.value = []
  markDirty()
  reason.value = '按银行收款凭证核销高空车作业'
  mode.value = props.allowRegisterNew && !fixedBankEntryId.value ? 'new' : 'existing'
  requestId = ''
  newReceipt.value = { account_id: '', entry_date: businessToday(), counterparty_name: '', summary: '高空作业收款' }
  selectedBankEntryId.value = fixedBankEntryId.value
  allocations.value = []
  await Promise.all([mode.value === 'existing' ? loadSources() : loadAccounts(), loadLedgers()])
}

async function doPreview() {
  if (!canPreview.value) return ElMessage.warning(mode.value === 'new' ? '请选择收款账户、作业，并填写有效分配金额' : '请选择银行流水和作业，并填写分配金额')
  const version = revision
  previewLoading.value = true
  try {
    const payload = allocations.value.map(item => ({ ledger_id: item.ledger_id, amount: item.amount }))
    const result = mode.value === 'new'
      ? await previewNewAerialReceipt({ account_id: newReceipt.value.account_id, entry_date: newReceipt.value.entry_date, amount: totalAllocationAmount.value, allocations: payload })
      : await previewAerialReceiptMatch({ bank_entry_id: selectedBankEntryId.value, allocations: allocations.value.map(item => ({ ledger_id: item.ledger_id, amount: item.amount, settlement_id: item.settlement_id || undefined })) })
    if (version === revision) preview.value = result
  } catch (error) { ElMessage.error(getErrorMessage(error, '预览失败')) }
  finally { previewLoading.value = false }
}

async function save() {
  if (!preview.value || !canPreview.value || saving.value) return
  saving.value = true
  try {
    requestId ||= newRequestId()
    if (mode.value === 'new') {
      await createNewAerialReceipt({
        account_id: newReceipt.value.account_id, entry_date: newReceipt.value.entry_date,
        amount: totalAllocationAmount.value,
        allocations: allocations.value.map(item => ({ ledger_id: item.ledger_id, amount: item.amount })),
        request_id: requestId, version: preview.value.version, reason: reason.value.trim(),
        counterparty_name: newReceipt.value.counterparty_name.trim() || undefined, summary: newReceipt.value.summary.trim(),
      })
      ElMessage.success('收款已登记并关联到高空作业')
    } else {
      await createAerialReceiptMatch({
        bank_entry_id: selectedBankEntryId.value,
        allocations: allocations.value.map(item => ({ ledger_id: item.ledger_id, amount: item.amount, settlement_id: item.settlement_id || undefined })),
        request_id: requestId, version: preview.value.version, reason: reason.value.trim(),
      })
      ElMessage.success('已关联现有银行收入，未新增现金流水')
    }
    emit('update:modelValue', false)
    emit('completed')
  } catch (error) { ElMessage.error(getErrorMessage(error, '关联失败，请刷新后重新预览')) }
  finally { saving.value = false }
}

watch(() => [props.modelValue, props.bankEntryId, props.ledgerId], ([visible]) => { if (visible) void load() })
</script>

<style scoped>
.source-row { display:flex; gap:8px; align-items:center; margin:16px 0; flex-wrap:wrap; }
.mode-switch { margin:16px 0 4px; }
.new-receipt-form { display:flex; gap:8px; align-items:center; margin:16px 0; flex-wrap:wrap; }
.new-receipt-form > * { flex:1 1 190px; }
.new-receipt-form .receipt-total { flex-basis:240px; }
.source-row :deep(.el-input) { max-width:280px; }
.source-option { display:flex; flex-direction:column; line-height:1.5; padding:4px 0; }
.source-option small { color:var(--el-text-color-secondary); }
.source-option .warn { color:var(--el-color-warning); }
.allocation-heading { display:flex; justify-content:space-between; align-items:center; margin:18px 0 8px; }
.reason-field { margin:14px 0 8px; }
.preview-card,.preview-table { margin-top:14px; }
</style>
