<template>
  <AppPage>
    <template #header><PageHeader title="人员工资" description="按月份查看人员工资核算、补贴扣款和发放状态。">
      <template #actions><el-button @click="handleExport" :disabled="!month">导出 Excel</el-button></template>
    </PageHeader></template>
    <PageToolbar aria-label="人员工资筛选">
      <el-date-picker v-model="month" type="month" value-format="YYYY-MM" placeholder="月份" style="width: 160px" />
      <el-select v-model="filters.personnel_id" placeholder="人员" clearable style="width: 120px">
        <el-option v-for="d in personnelOptions" :key="d.id" :label="d.name" :value="d.id" />
      </el-select>
      <el-select v-model="filters.payment_status" placeholder="支付状态" clearable style="width: 120px">
        <el-option label="待核算" value="pending" /><el-option label="已核算" value="calculated" />
        <el-option label="待发放" value="pending_payment" /><el-option label="已发放" value="paid" />
      </el-select>
      <el-button @click="fetchData" type="primary">搜索</el-button>
    </PageToolbar>
    <DataTableShell :state="tableState" aria-label="人员工资列表">
      <el-table :data="list" stripe>
      <el-table-column prop="wage_month" label="月份" width="100" />
      <el-table-column prop="name" label="人员" width="100" />
      <el-table-column prop="wage_type" label="工资类型" width="100">
        <template #default="{ row }">{{ wageTypeLabel(row.wage_type) }}</template>
      </el-table-column>
      <el-table-column label="人员关系" width="120">
        <template #default="{ row }">
          <el-tag :type="row.is_internal_personnel ? 'success' : 'info'" size="small">{{ row.is_internal_personnel ? '人事员工' : '外聘/独立' }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="base_wage" label="基础工资" width="120" align="right"><template #default="{ row }">{{ formatMoney(row.base_wage) }}</template></el-table-column>
      <el-table-column prop="trip_wage" label="趟次工资" width="120" align="right"><template #default="{ row }">{{ formatMoney(row.trip_wage) }}</template></el-table-column>
      <el-table-column prop="allowance_amount" label="补贴" width="100" align="right"><template #default="{ row }">{{ formatMoney(row.allowance_amount) }}</template></el-table-column>
      <el-table-column prop="deduction_amount" label="扣款" width="100" align="right"><template #default="{ row }">{{ formatMoney(row.deduction_amount) }}</template></el-table-column>
      <el-table-column prop="final_wage_amount" label="最终工资" width="120" align="right"><template #default="{ row }"><b>{{ formatMoney(row.final_wage_amount) }}</b></template></el-table-column>
      <el-table-column prop="payment_status" label="支付状态" width="100">
        <template #default="{ row }">
          <el-tag :type="row.payment_status === 'paid' ? 'success' : row.payment_status === 'pending_payment' ? 'warning' : 'info'" size="small">{{ payLabel(row.payment_status) }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="200" fixed="right">
        <template #default="{ row }">
          <el-button link type="success" size="small" @click="handlePay(row)" v-if="!row.is_internal_personnel && row.payment_status !== 'paid'">标记已发</el-button>
          <router-link v-if="row.is_internal_personnel && canReadSalary" to="/salaries">在人事工资表处理</router-link>
          <span v-else-if="row.is_internal_personnel">由人事工资表发放</span>
        </template>
      </el-table-column>
      </el-table>
      <template #error><StatePanel state="error" action-label="重新加载" @action="fetchData" /></template>
      <template #footer><el-pagination v-model:current-page="page" v-model:page-size="pageSize" :total="total" layout="total, prev, pager, next" @current-change="fetchData" /></template>
    </DataTableShell>
  </AppPage>
</template>

<script setup lang="ts">
import { computed, ref, reactive, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  getAerialPersonnelWages,
  payAerialPersonnelWage,
  getAerialPersonnel,
  exportAerialWages,
  type AerialPersonnel,
  type AerialPersonnelWage,
  type AerialQueryParams,
} from '@/api/aerial'
import { getErrorMessage } from '@/utils/error'
import { AppPage, DataTableShell, PageHeader, PageToolbar, StatePanel } from '@/components/ui'
import { formatMoney } from '@/utils/format'
import { useAuthStore } from '@/stores/auth'

const loading = ref(false)
const auth = useAuthStore()
const canReadSalary = computed(() => auth.can('salary:read'))
const list = ref<AerialPersonnelWage[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const month = ref('')
const personnelOptions = ref<AerialPersonnel[]>([])
const filters = reactive({ personnel_id: '', payment_status: '' })
const loadError = ref('')
const tableState = computed(() => loading.value ? 'loading' : loadError.value ? 'error' : list.value.length ? 'ready' : 'empty')

async function fetchData() {
  loading.value = true; loadError.value = ''
  try {
    const params: AerialQueryParams = { page: page.value, page_size: pageSize.value }
    if (month.value) params.wage_month = month.value
    if (filters.personnel_id) params.personnel_id = filters.personnel_id
    if (filters.payment_status) params.payment_status = filters.payment_status
    const res = await getAerialPersonnelWages(params)
    list.value = res.items || []; total.value = res.total || 0
  } catch (error: unknown) { loadError.value = getErrorMessage(error); ElMessage.error(loadError.value) } finally { loading.value = false }
}

async function handlePay(row: AerialPersonnelWage) {
  try {
    await ElMessageBox.confirm(`确定标记 ${row.name} 的工资 ¥${row.final_wage_amount} 已发放？`, '工资发放')
    await payAerialPersonnelWage(row.id)
    ElMessage.success('已标记发放'); fetchData()
  } catch {}
}

async function handleExport() {
  if (!month.value) return ElMessage.warning('请先选择月份')
  try {
    await exportAerialWages(month.value)
    ElMessage.success('导出成功')
  } catch (error: unknown) {
    ElMessage.error(getErrorMessage(error, '导出失败'))
  }
}

function wageTypeLabel(t: string) { return { daily: '日工资', trip: '按趟', hourly: '按小时', commission: '提成', base_plus_commission: '底薪+提成' }[t] || t }
function payLabel(s: string) { return { pending: '待核算', calculated: '已核算', pending_payment: '待发放', paid: '已发放' }[s] || s }

onMounted(async () => {
  fetchData()
  try { const d = await getAerialPersonnel({ page_size: 100 }); personnelOptions.value = d.items || [] } catch {}
})
</script>
