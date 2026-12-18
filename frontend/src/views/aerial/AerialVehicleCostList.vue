<template>
  <AppPage>
    <template #header><PageHeader title="车辆费用" description="记录高空车运行、维修和保险等费用，金额展示保持统一。">
      <template #actions>
      <VehicleMatches @changed="fetchData" /><el-button @click="handleCreate" type="primary">新增费用</el-button></template>
    </PageHeader></template>
    <PageToolbar aria-label="车辆费用筛选">
      <el-date-picker v-model="filters.dateRange" type="daterange" range-separator="至" start-placeholder="开始日期" end-placeholder="结束日期" value-format="YYYY-MM-DD" style="width: 260px" />
      <el-select v-model="filters.cost_type" placeholder="费用类型" clearable style="width: 120px">
        <el-option v-for="t in costTypes" :key="t.value" :label="t.label" :value="t.value" />
      </el-select>
      <el-button @click="fetchData" type="primary">搜索</el-button>
    </PageToolbar>
    <DataTableShell :state="tableState" aria-label="车辆费用列表">
      <el-table :data="list" stripe>
      <el-table-column prop="cost_date" label="日期" width="115" />
      <el-table-column prop="ledger_no" label="作业单" min-width="170">
        <template #default="{ row }">{{ row.ledger_no || (row.ledger_id ? row.ledger_id : '独立费用') }}</template>
      </el-table-column>
      <el-table-column prop="plate_number" label="车辆" min-width="120" show-overflow-tooltip />
      <el-table-column prop="summary" label="费用摘要" min-width="140" show-overflow-tooltip><template #default="{ row }">{{ row.summary || '—' }}</template></el-table-column>
      <el-table-column prop="amount" label="金额" width="130" align="right"><template #default="{ row }">{{ formatMoney(row.amount) }}</template></el-table-column>
      <el-table-column prop="cost_type" label="费用类型" width="105"><template #default="{ row }">{{ costTypeLabel(row.cost_type) }}</template></el-table-column>
      <el-table-column prop="allocation_type" label="分摊方式" width="105"><template #default="{ row }">{{ allocLabel(row.allocation_type) }}</template></el-table-column>
      <el-table-column prop="remark" label="备注" min-width="180" show-overflow-tooltip />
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
      <el-table-column label="操作" width="120">
        <template #default="{ row }">
          <el-button type="primary" link size="small" @click="handleEdit(row)">编辑</el-button>
          <el-button type="danger" link size="small" @click="handleDelete(row)">删除</el-button>
        </template>
      </el-table-column>
      </el-table>
      <template #error><StatePanel state="error" action-label="重新加载" @action="fetchData" /></template>
      <template #footer><el-pagination v-model:current-page="page" v-model:page-size="pageSize" :total="total" layout="total, prev, pager, next" @current-change="fetchData" /></template>
    </DataTableShell>

    <el-dialog v-model="dialogVisible" :title="editingId ? '编辑车辆费用' : '新增车辆费用'" width="600px" destroy-on-close :close-on-click-modal="false">
      <el-form :model="form" label-width="100px">
        <el-form-item label="高空车" required>
          <el-select v-model="form.aerial_vehicle_id" @change="form.ledger_id = ''; loadJobs()" style="width: 100%">
            <el-option v-for="v in vehicleOptions" :key="v.id" :label="`${v.vehicle_name} (${v.plate_number})`" :value="v.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="关联作业">
          <el-select v-model="form.ledger_id" filterable clearable placeholder="留空作为独立费用"
            :disabled="!form.aerial_vehicle_id" :loading="jobsLoading" @clear="form.ledger_id = ''">
            <el-option v-for="job in jobs" :key="job.id" :value="job.id"
              :label="[job.work_date, job.ledger_no, job.customer_name, job.work_location].filter(Boolean).join(' · ')" />
          </el-select>
        </el-form-item>
        <el-row :gutter="16">
          <el-col :span="12">
            <el-form-item label="费用日期" required><el-date-picker v-model="form.cost_date" type="date" value-format="YYYY-MM-DDTHH:mm:ss" style="width: 100%" /></el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="费用类型" required>
              <el-select v-model="form.cost_type" style="width: 100%"><el-option v-for="t in costTypes" :key="t.value" :label="t.label" :value="t.value" /></el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="16">
          <el-col :span="12"><el-form-item label="金额" required><el-input-number v-model="form.amount" :min="0.01" :precision="2" style="width: 100%" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item label="分摊方式"><el-select v-model="form.allocation_type" style="width: 100%"><el-option label="不分摊" value="none" /><el-option label="按趟" value="per_trip" /><el-option label="按日" value="daily" /><el-option label="按月" value="monthly" /><el-option label="按年" value="annual" /></el-select></el-form-item></el-col>
        </el-row>
        <el-form-item label="支付人">
          <el-select v-model="form.payer_id" clearable placeholder="选择人员" style="width: 100%">
            <el-option v-for="d in personnelOptions" :key="d.id" :label="d.name" :value="d.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="费用摘要"><el-input v-model="form.summary" placeholder="一句话描述用途，如：和田工地保险费" maxlength="200" /></el-form-item>
        <el-form-item label="备注"><el-input v-model="form.remark" /></el-form-item>
      </el-form>
      <template #footer><el-button @click="dialogVisible = false">取消</el-button><el-button @click="handleSave" :loading="saving" type="primary">保存</el-button></template>
    </el-dialog>
  </AppPage>
</template>

<script setup lang="ts">
import VehicleMatches from '@/components/payments/VehicleMatches.vue'
import { computed, ref, reactive, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  getAerialLedgers, type AerialLedger,
  getAerialVehicleCosts,
  createAerialVehicleCost,
  updateAerialVehicleCost,
  deleteAerialVehicleCost,
  getAerialVehicles,
  getAerialPersonnel,
  type AerialPersonnel,
  type AerialQueryParams,
  type AerialVehicle,
  type AerialVehicleCost,
} from '@/api/aerial'
import { getErrorMessage } from '@/utils/error'
import { AppPage, DataTableShell, PageHeader, PageToolbar, StatePanel } from '@/components/ui'
import { formatMoney } from '@/utils/format'

const loading = ref(false); const saving = ref(false); const dialogVisible = ref(false); const editingId = ref('')
const list = ref<AerialVehicleCost[]>([]); const total = ref(0); const page = ref(1); const pageSize = ref(20)
const vehicleOptions = ref<AerialVehicle[]>([])
const personnelOptions = ref<AerialPersonnel[]>([])
const filters = reactive({ dateRange: [] as string[], cost_type: '' })
const form = reactive({ ledger_id: '', aerial_vehicle_id: '', cost_date: '', cost_type: '', amount: 0, allocation_type: 'none', payer_id: '', summary: '', remark: '' })
const loadError = ref('')
const tableState = computed(() => loading.value ? 'loading' : loadError.value ? 'error' : list.value.length ? 'ready' : 'empty')

const costTypes = [
  { value: 'fuel', label: '油费' }, { value: 'maintenance', label: '维修费' }, { value: 'insurance', label: '保险费' },
  { value: 'inspection', label: '年检费' }, { value: 'violation', label: '违章罚款' }, { value: 'tire', label: '轮胎' },
  { value: 'hydraulic_system', label: '液压系统' }, { value: 'boom_repair', label: '升降臂维修' },
  { value: 'platform_repair', label: '平台维修' }, { value: 'safety_equipment', label: '安全用品' },
  { value: 'tool_consumables', label: '工具耗材' }, { value: 'parking', label: '停车费' }, { value: 'toll', label: '过路费' },
  { value: 'loan', label: '贷款/月供' }, { value: 'depreciation', label: '折旧' }, { value: 'other', label: '其他' },
]

async function fetchData() {
  loading.value = true; loadError.value = ''
  try {
    const params: AerialQueryParams = { page: page.value, page_size: pageSize.value }
    if (filters.dateRange?.length === 2) { params.date_from = filters.dateRange[0]; params.date_to = filters.dateRange[1] }
    if (filters.cost_type) params.cost_type = filters.cost_type
    const res = await getAerialVehicleCosts(params); list.value = res.items || []; total.value = res.total || 0
  } catch (error: unknown) { loadError.value = getErrorMessage(error); ElMessage.error(loadError.value) } finally { loading.value = false }
}

const jobs = ref<AerialLedger[]>([])
const jobsLoading = ref(false)
let jobsRequest = 0
async function loadJobs() {
  const id = ++jobsRequest
  const vehicle = form.aerial_vehicle_id
  jobs.value = []
  jobsLoading.value = true
  try {
    for (let page = 1; vehicle; page++) {
      const res = await getAerialLedgers({ aerial_vehicle_id: vehicle, page, page_size: 100 })
      if (id !== jobsRequest) return
      jobs.value.push(...res.items)
      if (!res.items.length || jobs.value.length >= res.total) break
    }
  } catch (error) { ElMessage.error(getErrorMessage(error)) }
  finally { if (id === jobsRequest) jobsLoading.value = false }
}

function handleCreate() {
  editingId.value = ''
  Object.assign(form, { ledger_id: '', aerial_vehicle_id: '', cost_date: '', cost_type: '', amount: 0, allocation_type: 'none', payer_id: '', summary: '', remark: '' })
  loadJobs()
  dialogVisible.value = true
}

function handleEdit(row: AerialVehicleCost) {
  editingId.value = row.id
  Object.assign(form, {
    ledger_id: row.ledger_id || '',
    aerial_vehicle_id: row.aerial_vehicle_id,
    cost_date: row.cost_date ? row.cost_date + 'T00:00:00' : '',
    cost_type: row.cost_type,
    amount: row.amount,
    allocation_type: row.allocation_type || 'none',
    payer_id: row.payer_id || '',
    summary: row.summary || '',
    remark: row.remark || '',
  })
  loadJobs()
  dialogVisible.value = true
}

async function handleDelete(row: AerialVehicleCost) {
  try { await ElMessageBox.confirm(`确认删除该笔费用（${costTypeLabel(row.cost_type)} ${formatMoney(row.amount)}）？`, '删除确认', { type: 'warning' }) } catch { return }
  try {
    await deleteAerialVehicleCost(row.id)
    ElMessage.success('已删除')
    fetchData()
  } catch (error: unknown) { ElMessage.error(getErrorMessage(error)) }
}

async function handleSave() {
  if (!form.aerial_vehicle_id) return ElMessage.warning('请选择高空车')
  if (!form.cost_date) return ElMessage.warning('请选择费用日期')
  if (!form.cost_type) return ElMessage.warning('请选择费用类型')
  if (form.amount <= 0) return ElMessage.warning('金额必须大于0')
  saving.value = true
  try {
    if (editingId.value) {
      await updateAerialVehicleCost(editingId.value, { ...form })
      ElMessage.success('已保存')
    } else {
      await createAerialVehicleCost(form)
      ElMessage.success('新增成功')
    }
    editingId.value = ''
    dialogVisible.value = false
    fetchData()
  } catch (error: unknown) { ElMessage.error(getErrorMessage(error)) } finally { saving.value = false }
}

function costTypeLabel(t: string) { return costTypes.find(c => c.value === t)?.label || t }
function allocLabel(t: string) { return { none: '不分摊', per_trip: '按趟', daily: '按日', monthly: '按月', annual: '按年' }[t] || t }

onMounted(async () => {
  fetchData()
  try { const v = await getAerialVehicles({ page_size: 100 }); vehicleOptions.value = v.items || [] } catch {}
  try { const d = await getAerialPersonnel({ page_size: 100 }); personnelOptions.value = d.items || [] } catch {}
})
import { post as reviewPost } from '@/api'
import { useAuthStore as auditStore } from '@/stores/auth'
const auditAuth = auditStore()
async function review(id: string, status: string) {
  await reviewPost('/finance/vehicle-links/aerial/' + id + '/review?status=' + status)
  await fetchData()
}
</script>
