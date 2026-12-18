<template>
  <el-card shadow="never" class="evidence-card">
    <template #header>
      <div class="evidence-header">
        <div>
          <strong>车辆 / 高空车外勤依据</strong>
          <div class="hint">业务记录只作为考勤依据候选；人工确认后记为一个出勤日，不自动计算加班或提成。</div>
        </div>
        <div class="filters">
          <el-date-picker v-model="range" type="daterange" value-format="YYYY-MM-DD" range-separator="至" start-placeholder="开始日期" end-placeholder="结束日期" unlink-panels />
          <el-select v-model="status" style="width:126px" @change="load">
            <el-option label="待审核" value="pending" />
            <el-option label="已确认" value="confirmed" />
            <el-option label="已拒绝" value="rejected" />
            <el-option label="全部状态" value="" />
          </el-select>
          <el-button type="primary" :loading="loading" @click="load">刷新</el-button>
        </div>
      </div>
    </template>

    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon />
    <el-table v-loading="loading" :data="rows" row-key="id" size="small" stripe>
      <el-table-column prop="business_date" label="业务日期" width="112" />
      <el-table-column label="员工" min-width="120">
        <template #default="{ row }">{{ row.employee_name }}<el-tag size="small" effect="plain" class="role-tag">{{ roleLabel(row.role) }}</el-tag></template>
      </el-table-column>
      <el-table-column label="来源 / 车辆" min-width="210">
        <template #default="{ row }"><div>{{ row.source_label }}</div><small class="hint">{{ row.vehicle_label }}</small></template>
      </el-table-column>
      <el-table-column label="业务时段" width="152">
        <template #default="{ row }">{{ timeLabel(row.start_time) }} – {{ timeLabel(row.end_time) }}</template>
      </el-table-column>
      <el-table-column label="冲突" min-width="230">
        <template #default="{ row }">
          <el-tag v-if="row.conflicts.length === 0" type="success" size="small">未发现</el-tag>
          <el-tooltip v-else :content="row.conflicts.join('；')" placement="top">
            <el-tag type="warning" size="small">{{ row.conflicts.length }} 项需核对</el-tag>
          </el-tooltip>
        </template>
      </el-table-column>
      <el-table-column label="审核结果" width="108">
        <template #default="{ row }"><el-tag :type="statusType(row.status)" size="small">{{ statusLabel(row.status) }}</el-tag></template>
      </el-table-column>
      <el-table-column label="审核说明" min-width="150" show-overflow-tooltip>
        <template #default="{ row }">{{ row.decision_reason || '—' }}</template>
      </el-table-column>
      <el-table-column v-if="canManage" label="操作" width="155" fixed="right">
        <template #default="{ row }">
          <template v-if="row.status === 'pending'">
            <el-button text type="success" :disabled="hasApprovedLeave(row)" @click="decide(row, 'confirm')">确认出勤</el-button>
            <el-button text type="danger" @click="decide(row, 'reject')">拒绝</el-button>
          </template>
          <span v-else class="hint">不可直接改写</span>
        </template>
      </el-table-column>
      <template #empty><el-empty description="此条件下没有业务依据" :image-size="64" /></template>
    </el-table>
  </el-card>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import {
  confirmAttendanceBusinessSource, getAttendanceBusinessSources, rejectAttendanceBusinessSource,
  type AttendanceBusinessSourceItem,
} from '@/api/attendance'

const auth = useAuthStore()
const canManage = computed(() => auth.can('attendance:manage'))
const rows = ref<AttendanceBusinessSourceItem[]>([])
const loading = ref(false)
const error = ref('')
const status = ref('pending')
const range = ref<string[] | null>(null)

const roleLabels: Record<string, string> = { operator: '操作员', driver: '司机', assistant: '辅助', technician: '技术员' }
const roleLabel = (role: string) => roleLabels[role] || role
const statusLabel = (value: string) => ({ pending: '待审核', confirmed: '已确认', rejected: '已拒绝' }[value] || value)
const statusType = (value: string) => value === 'confirmed' ? 'success' : value === 'rejected' ? 'info' : 'warning'
const timeLabel = (value?: string | null) => value ? value.slice(11, 16) : '—'
const hasApprovedLeave = (row: AttendanceBusinessSourceItem) => row.leave_conflicts.some(item => item.status === 'approved')

async function load() {
  loading.value = true
  error.value = ''
  try {
    rows.value = await getAttendanceBusinessSources({
      date_from: range.value?.[0], date_to: range.value?.[1], status: status.value,
    })
  } catch (e) {
    error.value = e instanceof Error ? e.message : '读取外勤依据失败'
  } finally {
    loading.value = false
  }
}

async function decide(row: AttendanceBusinessSourceItem, action: 'confirm' | 'reject') {
  if (action === 'confirm' && hasApprovedLeave(row)) {
    ElMessage.warning('该日有已批准的请假记录，不能确认外勤出勤')
    return
  }
  const prompt = action === 'confirm'
    ? '请核对人员、业务日期及冲突。确认只记录出勤，不计算加班或提成；存在待审批请假或其他考勤时须说明复核依据。'
    : '请填写拒绝原因；拒绝记录保留审计，不会生成考勤。'
  try {
    const { value } = await ElMessageBox.prompt(prompt, action === 'confirm' ? '确认外勤出勤依据' : '拒绝外勤出勤依据', {
      inputType: 'textarea', inputValue: '', inputPlaceholder: '填写复核说明',
      inputValidator: action === 'reject' ? value => Boolean(value?.trim()) || '请填写拒绝原因' : undefined,
      confirmButtonText: action === 'confirm' ? '确认出勤' : '确认拒绝',
      cancelButtonText: '返回',
    })
    if (action === 'confirm') await confirmAttendanceBusinessSource(row.source_type, row.source_id, value)
    else await rejectAttendanceBusinessSource(row.source_type, row.source_id, value)
    ElMessage.success(action === 'confirm' ? '已生成出勤记录' : '已拒绝该依据')
    await load()
  } catch (e) {
    if (e !== 'cancel' && e !== 'close') ElMessage.error(e instanceof Error ? e.message : '审核未完成')
  }
}

onMounted(load)
</script>

<style scoped>
.evidence-card { margin-bottom: 16px; }
.evidence-header { display:flex; justify-content:space-between; gap:16px; align-items:center; flex-wrap:wrap; }
.filters { display:flex; gap:8px; align-items:center; flex-wrap:wrap; }
.hint { color:var(--el-text-color-secondary); font-size:12px; }
.role-tag { margin-left:6px; }
</style>
