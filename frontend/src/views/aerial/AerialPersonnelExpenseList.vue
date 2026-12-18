<template>
  <AppPage>
      <VehicleMatches @changed="fetchData" />
    <template #header><PageHeader title="人员垫付 / 报销" description="统一查看高空作业人员费用垫付与报销状态。" /></template>
    <PageToolbar aria-label="人员垫付筛选">
      <el-date-picker v-model="filters.dateRange" type="daterange" range-separator="至" start-placeholder="开始日期" end-placeholder="结束日期" value-format="YYYY-MM-DD" style="width: 260px" />
      <el-select v-model="filters.personnel_id" placeholder="人员" clearable style="width: 120px">
        <el-option v-for="d in personnelOptions" :key="d.id" :label="d.name" :value="d.id" />
      </el-select>
      <el-select v-model="filters.reimbursement_status" placeholder="报销状态" clearable style="width: 120px">
        <el-option label="未报销" value="unpaid" /><el-option label="待报销" value="pending_reimbursement" /><el-option label="已报销" value="reimbursed" />
      </el-select>
      <el-button @click="fetchData" type="primary">搜索</el-button>
      <el-button @click="resetFilters">重置</el-button>
    </PageToolbar>

    <DataTableShell :state="tableState" aria-label="人员垫付列表">
      <el-table :data="list" stripe>
      <el-table-column prop="ledger_no" label="作业单" min-width="170" />
      <el-table-column prop="plate_number" label="车辆" width="120" />
      <el-table-column prop="expense_date" label="日期" width="120" />
      <el-table-column prop="name" label="人员" width="100" />
      <el-table-column prop="expense_type" label="费用类型" width="100">
        <template #default="{ row }">{{ expenseTypeLabel(row.expense_type) }}</template>
      </el-table-column>
      <el-table-column prop="amount" label="金额" width="120" align="right">
        <template #default="{ row }">{{ formatMoney(row.amount) }}</template>
      </el-table-column>
      <el-table-column prop="description" label="摘要" min-width="180" show-overflow-tooltip />
      <el-table-column prop="reimbursement_status" label="报销状态" width="100">
        <template #default="{ row }">
          <el-tag :type="row.reimbursement_status === 'reimbursed' ? 'success' : row.reimbursement_status === 'pending_reimbursement' ? 'warning' : 'info'" size="small">
            {{ reimbLabel(row.reimbursement_status) }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="matched_amount" label="已匹配" width="100" />
          <el-table-column prop="matchable_balance" label="可匹配" width="100" />
          <el-table-column label="审核" width="170">
        <template #default="{ row }">
          <span v-if="row.review_status !== 'pending'">{{ row.review_status === 'approved' ? '已通过' : '已拒绝' }}</span>
          <template v-else-if="auditAuth.can('aerial:finance')">
            <el-button link type="primary" @click="review(row.id, 'approved')">审核通过</el-button>
            <el-button link type="danger" @click="review(row.id, 'rejected')">拒绝</el-button>
          </template>
          <span v-else>待审核</span>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="130" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" @click="handleReimburse(row)" v-if="row.review_status === 'approved' && row.reimbursement_status === 'pending_reimbursement'">标记已报销</el-button>
        </template>
      </el-table-column>
      </el-table>
      <template #error><StatePanel state="error" action-label="重新加载" @action="fetchData" /></template>
      <template #footer><el-pagination v-model:current-page="page" v-model:page-size="pageSize" :total="total" :page-sizes="[20, 50]" layout="total, sizes, prev, pager, next" @current-change="fetchData" @size-change="fetchData" /></template>
    </DataTableShell>
  </AppPage>
</template>

<script setup lang="ts">
import VehicleMatches from '@/components/payments/VehicleMatches.vue'
import { computed, ref, reactive, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  getAerialPersonnelExpenses,
  reimburseAerialPersonnelExpense,
  getAerialPersonnel,
  type AerialPersonnel,
  type AerialPersonnelExpense,
  type AerialQueryParams,
} from '@/api/aerial'
import { getErrorMessage } from '@/utils/error'
import { AppPage, DataTableShell, PageHeader, PageToolbar, StatePanel } from '@/components/ui'
import { formatMoney } from '@/utils/format'

const loading = ref(false)
const list = ref<AerialPersonnelExpense[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const personnelOptions = ref<AerialPersonnel[]>([])
const filters = reactive({ dateRange: [] as string[], personnel_id: '', reimbursement_status: '' })
const loadError = ref('')
const tableState = computed(() => loading.value ? 'loading' : loadError.value ? 'error' : list.value.length ? 'ready' : 'empty')

async function fetchData() {
  loading.value = true; loadError.value = ''
  try {
    const params: AerialQueryParams = { page: page.value, page_size: pageSize.value }
    if (filters.dateRange?.length === 2) { params.date_from = filters.dateRange[0]; params.date_to = filters.dateRange[1] }
    if (filters.personnel_id) params.personnel_id = filters.personnel_id
    if (filters.reimbursement_status) params.reimbursement_status = filters.reimbursement_status
    const res = await getAerialPersonnelExpenses(params)
    list.value = res.items || []; total.value = res.total || 0
  } catch (error: unknown) { loadError.value = getErrorMessage(error); ElMessage.error(loadError.value) } finally { loading.value = false }
}

function resetFilters() {
  filters.dateRange = []; filters.personnel_id = ''; filters.reimbursement_status = ''
  page.value = 1; fetchData()
}

async function handleReimburse(row: AerialPersonnelExpense) {
  try {
    await ElMessageBox.confirm('确定标记此垫付已报销？', '报销确认')
    await reimburseAerialPersonnelExpense(row.id)
    ElMessage.success('已标记报销'); fetchData()
  } catch {}
}

function expenseTypeLabel(t: string) {
  const m: Record<string, string> = { fuel: '油费', toll: '过路费', parking: '停车费', meal: '餐费', temporary_repair: '临时维修', material: '材料', other: '其他' }
  return m[t] || t
}
function reimbLabel(s: string) { return { unpaid: '未报销', pending_reimbursement: '待报销', reimbursed: '已报销' }[s] || s }

onMounted(async () => {
  fetchData()
  try { const d = await getAerialPersonnel({ page_size: 100 }); personnelOptions.value = d.items || [] } catch {}
})
import { post as reviewPost } from '@/api'
import { useAuthStore as auditStore } from '@/stores/auth'
const auditAuth = auditStore()
async function review(id: string, status: string) {
  await reviewPost('/finance/vehicle-links/advance/' + id + '/review?status=' + status)
  await fetchData()
}
</script>
