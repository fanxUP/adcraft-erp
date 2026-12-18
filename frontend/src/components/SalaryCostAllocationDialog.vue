<template>
  <el-dialog
    :model-value="modelValue"
    title="工资人工成本分摊"
    width="min(980px, 96vw)"
    top="4vh"
    :close-on-click-modal="false"
    @update:model-value="emit('update:modelValue', $event)"
    @closed="reset"
  >
    <div v-loading="loading">
      <el-alert
        title="分摊只生成工资成本归属，不改变工资金额或现金流水。按比例或工时分摊会在后端计算金额并处理分币尾差。"
        type="info"
        :closable="false"
        show-icon
        style="margin-bottom: 14px"
      />

      <el-descriptions v-if="preview" :column="3" border size="small" style="margin-bottom: 14px">
        <el-descriptions-item label="员工">{{ preview.employee_name }}</el-descriptions-item>
        <el-descriptions-item label="工资所属月">{{ preview.payroll_month }}</el-descriptions-item>
        <el-descriptions-item label="当前分摊版本">{{ preview.version || '未分摊' }}</el-descriptions-item>
      </el-descriptions>

      <el-table v-if="preview" :data="preview.components" size="small" border style="margin-bottom: 16px">
        <el-table-column prop="label" label="工资组件" min-width="135" />
        <el-table-column label="组件金额" width="120" align="right"><template #default="{ row }">¥{{ money(row.amount) }}</template></el-table-column>
        <el-table-column label="已分摊" width="120" align="right"><template #default="{ row }">¥{{ money(row.allocated_amount) }}</template></el-table-column>
        <el-table-column label="未分摊" width="120" align="right"><template #default="{ row }">¥{{ money(row.unallocated_amount) }}</template></el-table-column>
      </el-table>

      <el-form label-position="top" class="allocation-header-form">
        <el-form-item label="成本月" required>
          <el-date-picker v-model="costMonth" type="month" value-format="YYYY-MM" style="width: 100%" />
        </el-form-item>
        <el-form-item label="本次调整原因" required>
          <el-input v-model="reason" maxlength="500" placeholder="说明分摊依据或复核变化" />
        </el-form-item>
      </el-form>

      <div class="allocation-row-title">
        <strong>分摊明细</strong>
        <el-button size="small" plain @click="addRow">添加对象</el-button>
      </div>
      <div v-if="!drafts.length" class="allocation-empty">暂无分摊明细。保存空明细会清空当前有效分摊，历史版本仍会保留。</div>
      <el-table v-else :data="drafts" size="small" border>
        <el-table-column label="工资组件" min-width="135">
          <template #default="{ row }">
            <el-select v-model="row.component_key" style="width:100%">
              <el-option v-for="item in preview?.components || []" :key="item.key" :label="`${item.label} · ¥${money(item.amount)}`" :value="item.key" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column label="归属对象" min-width="250">
          <template #default="{ row }">
            <div class="target-fields">
              <el-select v-model="row.target_type" style="width:108px" @change="row.target_id = ''; row.department = ''">
                <el-option label="普通车辆" value="vehicle" />
                <el-option label="高空车" value="aerial" />
                <el-option label="部门" value="department" />
              </el-select>
              <el-select
                v-if="row.target_type !== 'department'"
                v-model="row.target_id"
                filterable
                remote
                reserve-keyword
                :remote-method="loadVehicleOptions"
                :loading="optionsLoading"
                placeholder="车牌或名称"
                style="flex:1;min-width:130px"
              >
                <el-option v-for="vehicle in filteredOptions(row.target_type)" :key="vehicle.id" :label="`${vehicle.plate} · ${vehicle.name}`" :value="vehicle.id" />
              </el-select>
              <el-input v-else v-model="row.department" maxlength="128" placeholder="输入部门名称" style="flex:1" />
            </div>
          </template>
        </el-table-column>
        <el-table-column label="方法" width="130">
          <template #default="{ row }">
            <el-select v-model="row.allocation_method" style="width:100%">
              <el-option label="按比例" value="percentage" />
              <el-option label="按工时" value="hours" />
              <el-option label="固定金额" value="fixed" />
              <el-option label="手工金额" value="manual" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column label="比例 / 工时" width="130" align="right">
          <template #default="{ row }">
            <el-input-number v-if="row.allocation_method === 'percentage'" v-model="row.weight" :min="0.0001" :max="100" :precision="4" :controls="false" style="width:100%" />
            <el-input-number v-else-if="row.allocation_method === 'hours'" v-model="row.weight" :min="0.0001" :precision="4" :controls="false" style="width:100%" />
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="金额" width="140" align="right">
          <template #default="{ row }">
            <el-input-number v-if="row.allocation_method === 'fixed' || row.allocation_method === 'manual'" v-model="row.amount" :min="0.01" :precision="2" :controls="false" style="width:100%" />
            <span v-else class="muted">保存后计算</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="70" align="center">
          <template #default="{ $index }"><el-button text type="danger" @click="drafts.splice($index, 1)">移除</el-button></template>
        </el-table-column>
      </el-table>
    </div>

    <template #footer>
      <el-button @click="emit('update:modelValue', false)">关闭</el-button>
      <el-button type="primary" :loading="saving" :disabled="loading || !preview || !reason.trim()" @click="save">保存新版本</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import {
  getSalaryAllocationPreview,
  getSalaryAllocationVehicleOptions,
  saveSalaryCostAllocations,
  type SalaryAllocationPreview,
  type SalaryAllocationVehicleOption,
  type SalaryCostAllocationInput,
} from '@/api/salaries'

interface AllocationDraft {
  component_key: string
  target_type: 'vehicle' | 'aerial' | 'department'
  target_id: string
  department: string
  allocation_method: 'percentage' | 'hours' | 'fixed' | 'manual'
  weight: number | undefined
  amount: number | undefined
}

const props = defineProps<{ modelValue: boolean; salaryId?: string | null }>()
const emit = defineEmits<{ 'update:modelValue': [value: boolean]; saved: [] }>()
const loading = ref(false)
const saving = ref(false)
const optionsLoading = ref(false)
const preview = ref<SalaryAllocationPreview | null>(null)
const vehicleOptions = ref<SalaryAllocationVehicleOption[]>([])
const drafts = ref<AllocationDraft[]>([])
const reason = ref('')
const costMonth = ref('')
const components = computed(() => preview.value?.components || [])

function money(value: number) {
  return Number(value || 0).toFixed(2)
}

function reset() {
  preview.value = null
  vehicleOptions.value = []
  drafts.value = []
  reason.value = ''
  costMonth.value = ''
}

function filteredOptions(kind: 'vehicle' | 'aerial') {
  return vehicleOptions.value.filter((vehicle) => vehicle.kind === kind)
}

async function loadVehicleOptions(keyword = '') {
  optionsLoading.value = true
  try {
    const options = await getSalaryAllocationVehicleOptions(keyword)
    vehicleOptions.value = options || []
  } finally {
    optionsLoading.value = false
  }
}

function fromSaved(item: SalaryAllocationPreview['allocations'][number]): AllocationDraft {
  return {
    component_key: item.component_key,
    target_type: item.target_type,
    target_id: item.vehicle_id || item.aerial_vehicle_id || '',
    department: item.department || '',
    allocation_method: item.allocation_method,
    weight: item.weight ?? undefined,
    amount: item.allocation_method === 'fixed' || item.allocation_method === 'manual' ? item.amount : undefined,
  }
}

async function load() {
  reset()
  if (!props.modelValue || !props.salaryId) return
  loading.value = true
  try {
    const [result] = await Promise.all([
      getSalaryAllocationPreview(props.salaryId),
      loadVehicleOptions(),
    ])
    preview.value = result
    costMonth.value = result.allocations[0]?.cost_month || result.payroll_month
    drafts.value = result.allocations.map(fromSaved)
    if (!drafts.value.length && result.components.length) {
      drafts.value = []
    }
  } finally {
    loading.value = false
  }
}

function addRow() {
  const key = components.value[0]?.key
  if (!key) {
    ElMessage.warning('当前工资快照没有可分摊的正数组件')
    return
  }
  drafts.value.push({
    component_key: key,
    target_type: 'vehicle',
    target_id: '',
    department: '',
    allocation_method: 'percentage',
    weight: 100,
    amount: undefined,
  })
}

async function save() {
  if (!props.salaryId || !preview.value) return
  const allocations: SalaryCostAllocationInput[] = drafts.value.map((row) => ({
    component_key: row.component_key,
    cost_month: costMonth.value,
    target_type: row.target_type,
    vehicle_id: row.target_type === 'vehicle' ? row.target_id : null,
    aerial_vehicle_id: row.target_type === 'aerial' ? row.target_id : null,
    department: row.target_type === 'department' ? row.department.trim() : null,
    allocation_method: row.allocation_method,
    weight: row.allocation_method === 'percentage' || row.allocation_method === 'hours' ? row.weight : undefined,
    amount: row.allocation_method === 'fixed' || row.allocation_method === 'manual' ? row.amount : undefined,
  }))
  saving.value = true
  try {
    preview.value = await saveSalaryCostAllocations(props.salaryId, { reason: reason.value.trim(), allocations })
    reason.value = ''
    drafts.value = preview.value.allocations.map(fromSaved)
    ElMessage.success(`分摊已保存为第 ${preview.value.version} 版`)
    emit('saved')
  } finally {
    saving.value = false
  }
}

watch(() => [props.modelValue, props.salaryId] as const, ([visible]) => {
  if (visible) void load()
  else reset()
}, { immediate: true })
</script>

<style scoped>
.allocation-header-form { display: grid; grid-template-columns: minmax(150px, 220px) minmax(260px, 1fr); gap: 0 14px; }
.allocation-row-title { display: flex; align-items: center; justify-content: space-between; margin: 10px 0; }
.allocation-empty { padding: 24px 12px; text-align: center; color: var(--el-text-color-secondary); border: 1px dashed var(--el-border-color); border-radius: 6px; }
.target-fields { display: flex; gap: 6px; }
.muted { color: var(--el-text-color-secondary); }
@media (max-width: 700px) { .allocation-header-form { grid-template-columns: 1fr; } }
</style>
