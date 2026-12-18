<template>
  <el-button text type="primary" size="small" @click="open">车辆任职</el-button>
  <el-dialog v-model="visible" append-to-body destroy-on-close width="min(860px, 96vw)" :title="label + ' · 车辆任职'">
    <el-form v-if="manage && field !== 'employee_id'" inline @submit.prevent>
      <el-form-item label="员工" style="width:235px"><VehicleEmployeeSelect v-model="employee" /></el-form-item>
      <el-form-item label="角色"><el-select v-model="role" style="width:110px">
        <el-option v-for="(name, key) in roles" :key="key" :value="key" :label="name" />
      </el-select></el-form-item>
      <el-form-item><el-checkbox v-model="primary">默认任职</el-checkbox></el-form-item>
      <el-form-item label="开始"><el-date-picker v-model="start" value-format="YYYY-MM-DD" /></el-form-item>
      <el-form-item label="结束"><el-date-picker v-model="end" placeholder="长期" value-format="YYYY-MM-DD" /></el-form-item>
      <el-form-item label="任职原因"><el-input v-model="reason" maxlength="128" /></el-form-item>
      <el-button type="primary" :disabled="!employee || !start || !reason.trim()" :loading="busy" @click="add">新增任职</el-button>
    </el-form>
    <el-table v-loading="busy" :data="rows" empty-text="暂无车辆任职记录">
      <el-table-column prop="name" label="员工" />
      <el-table-column label="车辆" min-width="140"><template #default="{ row }">{{ row.aerial_vehicle_id ? '作业车' : '普通车' }} · {{ row.plate_number }}</template></el-table-column>
      <el-table-column label="角色"><template #default="{ row }">{{ roles[row.role as keyof typeof roles] }}{{ row.is_default ? '（默认）' : '' }}</template></el-table-column>
      <el-table-column label="任职期间（含结束日）" min-width="195"><template #default="{ row }">{{ row.start_date }} 至 {{ row.end_date || '长期' }}</template></el-table-column>
      <el-table-column label="状态"><template #default="{ row }">{{ period(row, today()) }}</template></el-table-column>
      <el-table-column v-if="manage" label="操作"><template #default="{ row }"><el-button v-if="!row.cancelled && (!row.end_date || row.end_date >= today())" link @click="finish(row)">结束任职</el-button></template></el-table-column>
    </el-table>
  </el-dialog>
</template>
<script setup lang="ts">
import { newRequestId } from '@/utils/requestId'
import { ref } from 'vue'
import { ElMessageBox } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import VehicleEmployeeSelect from './VehicleEmployeeSelect.vue'
import { assignments, addAssignment, endAssignment, period, roles, type Assignment } from '@/api/vehiclePeople'
const props = defineProps<{ field: 'employee_id' | 'vehicle_id' | 'aerial_vehicle_id'; id: string; label: string }>()
const manage = useAuthStore().can('employee:manage')
const today = () => new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Shanghai' })
const visible = ref(false), busy = ref(false), employee = ref(''), primary = ref(false)
const start = ref(today()), end = ref(''), role = ref('driver')
const reason = ref('')
const requests = new Map<string, string>()
function withRequest(target: string, data: Record<string, unknown>) {
  const body = target + JSON.stringify(data)
  if (!requests.has(body)) requests.set(body, newRequestId())
  return { ...data, request_id: requests.get(body) }
}
const rows = ref<Assignment[]>([])
async function open() {
  visible.value = true
  rows.value = []
  busy.value = true
  try { rows.value = await assignments({ [props.field]: props.id }) }
  finally { busy.value = false }
}
async function add() {
  busy.value = true
  try {
    await addAssignment(withRequest('create', { reason: reason.value, [props.field]: props.id, employee_id: employee.value, role: role.value,
      start_date: start.value, end_date: end.value || null, is_default: primary.value }))
    reason.value = ''
    employee.value = ''
    await open()
  } finally { busy.value = false }
}
async function finish(row: Assignment) {
  const result = await ElMessageBox.prompt('请输入最后任职日（YYYY-MM-DD）', '结束任职', {
    inputValue: today(), inputPattern: /^\d{4}-\d{2}-\d{2}$/
  }).catch(() => null)
  if (result) {
    const why = await ElMessageBox.prompt('请填写结束原因', '结束任职', { inputPattern: /^.{1,128}$/ }).catch(() => null)
    if (!why) return
    await endAssignment(row.id, withRequest(row.id, { expected_version: row.version, end_date: result.value, reason: why.value }))
    await open()
  }
}
</script>
