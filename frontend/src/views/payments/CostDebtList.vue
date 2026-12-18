<template>
  <AppPage>
      <VehicleMatches />
    <template #header>
      <PageHeader
        title="应付账款"
        description="按未付余额查看费用、项目成本和外协待结算任务；实际付款流水可在银行台账查看。"
      >
        <template #meta>
          <div v-if="activeBook === 'standard'" class="summary-bar">
            <span class="text-warning">当前页待付款：{{ formatMoney(pendingTotal) }}</span>
          </div>
        </template>
        <template #actions>
          <el-button v-if="activeBook === 'standard' && authStore.can('expense:create')" @click="router.push({ path: '/expenses', query: { action: 'create', return_to: 'payables' } })">登记待付款费用</el-button>
        </template>
      </PageHeader>
    </template>

    <el-tabs v-if="canReadExternal" v-model="activeBook" aria-label="应付账款分类">
      <el-tab-pane label="费用与项目成本" name="standard" />
      <el-tab-pane label="外协待结算" name="external" />
    </el-tabs>

    <template v-if="activeBook === 'standard'" #toolbar>
      <PageToolbar aria-label="应付管理筛选">
        <el-form :model="filters" inline>
          <el-form-item label="关键词">
            <el-input
              v-model="filters.keyword"
              placeholder="编号/订单/项目/应付对象"
              clearable
              style="width: 230px"
              @keyup.enter="handleSearch"
            />
          </el-form-item>
          <el-form-item label="来源">
            <el-select v-model="filters.source_type" clearable placeholder="全部来源" style="width: 140px" @change="handleSearch">
              <el-option label="项目成本" value="project_cost" />
              <el-option label="支出" value="expense" />
            </el-select>
          </el-form-item>
          <el-form-item v-if="canUseSupplier" label="供应商">
            <el-select v-model="filters.supplier_id" clearable filterable placeholder="全部供应商" style="width: 180px" @change="handleSearch">
              <el-option v-for="supplier in suppliers" :key="supplier.id" :label="supplier.name" :value="supplier.id" />
            </el-select>
          </el-form-item>
          <el-form-item label="状态">
            <el-select v-model="filters.status" clearable placeholder="全部状态" style="width: 140px" @change="handleSearch">
              <el-option label="未结清" value="outstanding" />
              <el-option label="待付款" value="unpaid" />
              <el-option label="部分付款" value="partial" />
              <el-option label="已付款" value="paid" />
            </el-select>
          </el-form-item>
          <el-form-item>
            <el-button type="primary" @click="handleSearch">搜索</el-button>
            <el-button @click="handleReset">重置</el-button>
          </el-form-item>
        </el-form>
      </PageToolbar>
    </template>

    <DataTableShell v-if="activeBook === 'standard'" :state="tableState" aria-label="应付账款列表">
      <template #error><StatePanel state="error" action-label="重试" @action="fetchData" /></template>
      <el-table :data="list" stripe>
        <el-table-column label="来源" width="110">
          <template #default="{ row }">
            <el-tag size="small" :type="row.source_type === 'project_cost' ? 'primary' : 'info'">
              {{ row.source_label }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="source_no" label="来源编号" width="185" />
        <el-table-column prop="order_no" label="订单编号" width="180" show-overflow-tooltip />
        <el-table-column prop="project_name" label="项目名称" min-width="190" show-overflow-tooltip />
        <el-table-column prop="customer_name" label="客户" min-width="150" show-overflow-tooltip />
        <el-table-column label="供应商/应付对象" min-width="180" show-overflow-tooltip>
          <template #default="{ row }">{{ row.supplier_name || row.payee_name || '-' }}</template>
        </el-table-column>
        <el-table-column prop="category" label="支出类别" width="120" show-overflow-tooltip />
        <el-table-column label="支出总额" width="125" align="right">
          <template #default="{ row }">{{ formatMoney(row.source_total_amount) }}</template>
        </el-table-column>
        <el-table-column label="应付总额" width="125" align="right">
          <template #default="{ row }">{{ formatMoney(row.payable_total_amount) }}</template>
        </el-table-column>
        <el-table-column label="已付款" width="125" align="right">
          <template #default="{ row }">{{ formatMoney(row.paid_amount) }}</template>
        </el-table-column>
        <el-table-column label="待付款" width="125" align="right">
          <template #default="{ row }">
            <span :class="{ 'text-warning': row.remaining_amount > 0 }">{{ formatMoney(row.remaining_amount) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="105" align="center">
          <template #default="{ row }"><StatusTag :status="row.status_view || row.status" size="sm" /></template>
        </el-table-column>
        <el-table-column label="日期" width="120">
          <template #default="{ row }">{{ formatDate(row.source_date) || '-' }}</template>
        </el-table-column>
        <el-table-column label="操作" width="180" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="row.capabilities?.pay?.allowed ?? (row.remaining_amount > 0)"
              size="small"
              type="primary"
              @click="openPayment(row as PayableResponse)"
            >
              登记付款
            </el-button>
            <el-button size="small" text type="primary" @click="openHistory(row as PayableResponse)">付款流水</el-button>
          </template>
        </el-table-column>
      </el-table>
      <template #footer>
        <el-pagination
          v-model:current-page="page"
          v-model:page-size="pageSize"
          :page-sizes="[10, 20, 50, 100]"
          :total="total"
          layout="total, sizes, prev, pager, next"
          @change="fetchData"
        />
      </template>
    </DataTableShell>

    <section v-else aria-label="外协待结算任务">
      <el-alert title="外协任务在完成后形成待结算款；进行中的预付款任务也列在这里供核对。登记付款请进入外协付款。" type="info" :closable="false" show-icon />
      <p v-if="externalResult" class="external-summary">{{ externalResult.total }} 条任务，待结算 {{ formatMoney(externalResult.summary.remaining_amount || 0) }}</p>
      <DataTableShell :state="externalTableState" aria-label="外协待结算列表">
        <template #error><StatePanel state="error" action-label="重试" @action="fetchExternal" /></template>
        <el-table :data="externalResult?.items || []" row-key="row_key" stripe>
          <el-table-column prop="source_no" label="任务编号" min-width="175" />
          <el-table-column prop="project_name" label="项目" min-width="160" show-overflow-tooltip><template #default="{ row }">{{ row.project_name || '未关联项目' }}</template></el-table-column>
          <el-table-column prop="supplier_name" label="供应商" min-width="160" show-overflow-tooltip><template #default="{ row }">{{ row.supplier_name || '—' }}</template></el-table-column>
          <el-table-column label="任务金额" width="125" align="right"><template #default="{ row }">{{ formatMoney(row.amount) }}</template></el-table-column>
          <el-table-column label="累计已付" width="125" align="right"><template #default="{ row }">{{ formatMoney(row.paid_amount) }}</template></el-table-column>
          <el-table-column label="待结算" width="125" align="right"><template #default="{ row }">{{ formatMoney(row.remaining_amount) }}</template></el-table-column>
          <el-table-column label="操作" width="145" fixed="right"><template #default="{ row }"><el-button text type="primary" @click="openExternalTask(row)">查看外协任务</el-button></template></el-table-column>
        </el-table>
        <template #footer>
          <el-pagination v-model:current-page="externalPage" :page-size="20" :total="externalResult?.total || 0" layout="total, prev, pager, next" @current-change="fetchExternal" />
        </template>
      </DataTableShell>
    </section>

    <el-dialog v-model="showPayment" title="登记付款" width="500px" :close-on-click-modal="false">
      <el-form ref="paymentFormRef" :model="paymentForm" :rules="paymentRules" label-width="100px">
        <el-form-item label="应付来源">
          <div>{{ paymentTarget?.source_label }} · {{ paymentTarget?.source_no }}</div>
        </el-form-item>
        <el-form-item label="应付对象">
          <div>{{ paymentTarget?.payee_name || '-' }}</div>
        </el-form-item>
        <el-form-item label="待付款">
          <span class="text-warning">{{ formatMoney(paymentTarget?.remaining_amount || 0) }}</span>
        </el-form-item>
        <el-form-item label="本次付款" required>
          <el-input-number
            v-model="paymentForm.amount"
            :min="0.01"
            :max="paymentTarget?.remaining_amount || 0.01"
            :precision="2"
            :controls="false"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item label="付款账户" required>
          <PaymentAccountSelect v-model="paymentForm.payment_account_id" :active="showPayment" auto-default />
        </el-form-item>
        <el-form-item label="付款方式" required>
          <el-select v-model="paymentForm.payment_method" style="width: 100%">
            <el-option v-for="method in PAYMENT_METHODS" :key="method" :label="method" :value="method" />
          </el-select>
        </el-form-item>
        <el-form-item label="付款日期" prop="paid_at" required>
          <el-date-picker v-model="paymentForm.paid_at" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="paymentForm.remark" type="textarea" :rows="2" placeholder="付款备注…" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showPayment = false">取消</el-button>
        <el-button type="primary" :loading="savingPayment" @click="handlePayment">确认登记</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="showHistory" title="付款流水" width="720px">
      <div v-if="historyTarget" class="history-summary">
        <span>{{ historyTarget.source_label }} · {{ historyTarget.source_no }}</span>
        <span>应付 {{ formatMoney(historyTarget.payable_total_amount) }}</span>
        <span>已付 {{ formatMoney(historyTarget.paid_amount) }}</span>
        <span class="text-warning">待付 {{ formatMoney(historyTarget.remaining_amount) }}</span>
      </div>
      <el-empty v-if="!historyLoading && !historyRows.length" description="暂无付款流水" />
      <el-table v-else v-loading="historyLoading" :data="historyRows" stripe>
        <el-table-column prop="payment_no" label="付款编号" width="190" />
        <el-table-column label="金额" width="120" align="right">
          <template #default="{ row }">{{ formatMoney(row.amount) }}</template>
        </el-table-column>
        <el-table-column prop="payment_method" label="付款方式" width="120" />
        <el-table-column label="付款日期" width="120">
          <template #default="{ row }">{{ formatDate(row.paid_at) || '-' }}</template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <StatusTag :status="row.is_voided ? 'cancelled' : 'paid'" :label="row.is_voided ? '已撤销' : '有效'" size="sm" />
          </template>
        </el-table-column>
        <el-table-column label="操作" min-width="110">
          <template #default="{ row }">
            <el-button v-if="!row.is_voided" text type="danger" size="small" @click="handleVoid(row.id)">撤销</el-button>
            <span v-else class="muted">{{ row.void_reason || '已撤销' }}</span>
          </template>
        </el-table-column>
      </el-table>
    </el-dialog>
  </AppPage>
</template>

<script setup lang="ts">
import VehicleMatches from '@/components/payments/VehicleMatches.vue'
import { getErrorMessage } from '@/utils/error'
import PaymentAccountSelect from '@/components/payments/PaymentAccountSelect.vue'
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { FormInstance } from 'element-plus'
import { AppPage, DataTableShell, PageHeader, PageToolbar, StatePanel, StatusTag } from '@/components/ui'
import { createPayablePayment, getExpenditure, getPayable, getPayables, voidPayablePayment, type ExpenditureResult, type ExpenditureRow } from '@/api/payments'
import { getSuppliers } from '@/api/suppliers'
import { useAuthStore } from '@/stores/auth'
import type { PayablePaymentResponse, PayableResponse, SupplierResponse } from '@/types/api'
import { businessToday, formatDate } from '@/utils/datetime'
import { newRequestId } from '@/utils/requestId'
import { formatMoney } from '@/utils/format'

const PAYMENT_METHODS = ['现金支付', '微信支付', '转账支付', '对公支付', '其它支付']

const loading = ref(false)
const savingPayment = ref(false)
const historyLoading = ref(false)
const loadError = ref(false)
const list = ref<PayableResponse[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const showPayment = ref(false)
const showHistory = ref(false)
const paymentTarget = ref<PayableResponse | null>(null)
const historyTarget = ref<PayableResponse | null>(null)
const historyRows = ref<PayablePaymentResponse[]>([])
const authStore = useAuthStore()
const router = useRouter()
const canReadExternal = computed(() => authStore.canAll(['expense:read', 'outsource_center:read', 'outsource_task:read', 'outsource_payment:read', 'finance:view_cost']))
const activeBook = ref<'standard' | 'external'>('standard')
const externalPage = ref(1)
const externalResult = ref<ExpenditureResult | null>(null)
const externalLoading = ref(false)
const externalError = ref(false)
const externalTableState = computed<'loading' | 'empty' | 'error' | 'ready'>(() =>
  externalError.value ? 'error' : externalLoading.value ? 'loading' : externalResult.value?.items.length ? 'ready' : 'empty')
async function fetchExternal() {
  if (!canReadExternal.value) return
  externalLoading.value = true
  externalError.value = false
  try {
    externalResult.value = await getExpenditure('ledger', {
      page: externalPage.value, page_size: 20, source_type: 'outsource', outstanding_only: true,
    })
  } catch {
    externalError.value = true
  } finally {
    externalLoading.value = false
  }
}
function openExternalTask(row: ExpenditureRow) {
  void router.push({ path: '/outsource/tasks', query: row.document_id ? { order_id: row.document_id } : {} })
}
watch(activeBook, book => { if (book === 'external') void fetchExternal() })
const canUseSupplier = computed(() => authStore.can('supplier:read'))
const suppliers = ref<SupplierResponse[]>([])

const filters = reactive({
  keyword: '',
  source_type: undefined as string | undefined,
  supplier_id: undefined as string | undefined,
  status: 'outstanding' as string | undefined,
})

const paymentForm = reactive({
  request_id: newRequestId(),
  amount: 0,
  payment_account_id: '',
  payment_method: '转账支付',
  paid_at: businessToday(),
  remark: '',
})
const paymentFormRef = ref<FormInstance>()
const paymentRules = { paid_at: [{ required: true, message: '请选择付款日期', trigger: 'change' }] }

const pendingTotal = computed(() => list.value.reduce((sum, row) => sum + (row.remaining_amount || 0), 0))
const tableState = computed<'loading' | 'empty' | 'error' | 'ready'>(() => {
  if (loadError.value) return 'error'
  if (loading.value) return 'loading'
  return list.value.length ? 'ready' : 'empty'
})

async function fetchData() {
  loading.value = true
  loadError.value = false
  try {
    const data = await getPayables({
      page: page.value,
      page_size: pageSize.value,
      ...(filters.keyword ? { keyword: filters.keyword } : {}),
      ...(filters.source_type ? { source_type: filters.source_type } : {}),
      ...(filters.supplier_id ? { supplier_id: filters.supplier_id } : {}),
      ...(filters.status ? { status: filters.status } : {}),
    })
    list.value = data.items
    total.value = data.total
  } catch {
    loadError.value = true
  } finally {
    loading.value = false
  }
}

function handleSearch() {
  page.value = 1
  fetchData()
}

function handleReset() {
  filters.keyword = ''
  filters.source_type = undefined
  filters.supplier_id = undefined
  filters.status = 'outstanding'
  page.value = 1
  fetchData()
}

function openPayment(row: PayableResponse) {
  paymentTarget.value = row
  paymentForm.amount = row.remaining_amount
  paymentForm.payment_account_id = ''
  paymentForm.payment_method = '转账支付'
  paymentForm.request_id = newRequestId()
  paymentForm.paid_at = businessToday()
  paymentForm.remark = ''
  showPayment.value = true
}

async function handlePayment() {
  if (savingPayment.value) return
  if (!paymentTarget.value || paymentForm.amount <= 0) return
  if (!await paymentFormRef.value?.validate().catch(() => false)) return
  if (!paymentForm.payment_account_id) { ElMessage.warning('请选择付款账户'); return }
  savingPayment.value = true
  try {
    await createPayablePayment(paymentTarget.value.source_type, paymentTarget.value.source_id, {
      request_id: paymentForm.request_id,
      payment_account_id: paymentForm.payment_account_id,
      amount: paymentForm.amount,
      payment_method: paymentForm.payment_method,
      paid_at: paymentForm.paid_at,
      remark: paymentForm.remark || undefined,
    })
    ElMessage.success('付款已登记，应付余额已重新计算')
    showPayment.value = false
    await fetchData()
  } catch (error) {
    ElMessage.error(getErrorMessage(error, '登记付款失败'))
  } finally {
    savingPayment.value = false
  }
}

async function openHistory(row: PayableResponse) {
  historyTarget.value = row
  historyRows.value = []
  showHistory.value = true
  historyLoading.value = true
  try {
    const data = await getPayable(row.source_type, row.source_id)
    historyTarget.value = data
    historyRows.value = data.payments || []
  } catch {
    // API interceptor displays the error.
  } finally {
    historyLoading.value = false
  }
}

async function handleVoid(paymentId: string) {
  if (!historyTarget.value) return
  try {
    const result = await ElMessageBox.prompt('请输入撤销原因', '撤销付款流水', {
      confirmButtonText: '确认撤销',
      cancelButtonText: '取消',
      inputPlaceholder: '例如：付款金额录入错误',
      inputValidator: value => value?.trim() ? true : '撤销原因不能为空',
    })
    await voidPayablePayment(
      historyTarget.value.source_type,
      historyTarget.value.source_id,
      paymentId,
      { void_reason: result.value },
    )
    ElMessage.success('付款流水已撤销，应付余额已重新计算')
    await openHistory(historyTarget.value)
    await fetchData()
  } catch {
    // User cancellation and API errors are intentionally silent here.
  }
}

async function fetchSuppliers() {
  if (!canUseSupplier.value) return
  try {
    const data = await getSuppliers({ page: 1, page_size: 200, is_active: true })
    suppliers.value = data.items
  } catch {
    // Filtering by supplier is optional; the payable list remains available.
  }
}

onMounted(() => {
  void fetchData()
  void fetchSuppliers()
})
</script>

<style scoped>
.summary-bar { display: flex; align-items: center; gap: 8px; }
.text-warning { color: var(--el-color-warning); font-weight: 600; }
.history-summary { display: flex; gap: 24px; flex-wrap: wrap; margin-bottom: 16px; color: var(--ad-text-secondary); }
.external-summary { margin: 16px 0; font-weight: 600; }
.muted { color: var(--ad-text-secondary); font-size: 12px; }
</style>
