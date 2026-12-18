<template>
  <div class="activity-panel">
    <div class="filters" v-if="!compact">
      <div>
        <h3>人员业务活动与人工归属</h3>
        <p>作业金额仅作业务背景，不作为个人业绩；工时按同一业务日的重叠区间合并。</p>
      </div>
      <div class="filter-actions">
        <el-date-picker v-model="startDate" type="date" value-format="YYYY-MM-DD" placeholder="开始日期" />
        <el-date-picker v-model="endDate" type="date" value-format="YYYY-MM-DD" placeholder="结束日期" />
        <el-button type="primary" :loading="loading" @click="load">查询</el-button>
        <el-button :loading="exporting" @click="exportCsv">导出</el-button>
      </div>
    </div>
    <div v-else class="filter-actions compact-filters">
      <el-date-picker v-model="startDate" type="date" value-format="YYYY-MM-DD" placeholder="开始日期" />
      <el-date-picker v-model="endDate" type="date" value-format="YYYY-MM-DD" placeholder="结束日期" />
      <el-button type="primary" :loading="loading" @click="load">查询</el-button>
    </div>
    <el-alert v-if="compact" title="参与作业金额仅作背景，不代表个人业绩；重叠时段按并集统计。" type="info" :closable="false" show-icon style="margin: 8px 0" />
    <el-table :data="data?.items || []" stripe border v-loading="loading" row-key="employee_id">
      <el-table-column type="expand">
        <template #default="{ row }">
          <el-table :data="row.activity_details" size="small" stripe>
            <el-table-column prop="business_date" label="业务日" width="120" />
            <el-table-column label="来源" width="130"><template #default="{ row: fact }">{{ fact.source_type === 'aerial' ? '高空车作业' : '车辆出车' }}</template></el-table-column>
            <el-table-column label="时段" width="220"><template #default="{ row: fact }">{{ clock(fact.start_time) }} - {{ clock(fact.end_time) }}</template></el-table-column>
            <el-table-column prop="job_amount_reference" label="作业金额（参考）" width="170" align="right"><template #default="{ row: fact }">{{ money(fact.job_amount_reference) }}</template></el-table-column>
            <el-table-column prop="distance_km" label="里程(km)" width="120" align="right" />
            <el-table-column prop="source_id" label="依据编号" min-width="220" />
          </el-table>
        </template>
      </el-table-column>
      <el-table-column prop="employee_no" label="工号" width="130" />
      <el-table-column prop="employee_name" label="员工" width="140" />
      <el-table-column prop="activity_count" label="业务活动数" width="115" align="right" />
      <el-table-column prop="business_days" label="业务日" width="95" align="right" />
      <el-table-column prop="work_hours" label="去重工时" width="110" align="right" />
      <el-table-column prop="vehicle_distance_km" label="车辆里程(km)" width="130" align="right" />
      <el-table-column prop="aerial_job_amount_reference" label="参与作业金额（参考）" min-width="180" align="right"><template #default="{ row }">{{ money(row.aerial_job_amount_reference) }}</template></el-table-column>
      <el-table-column prop="allocated_labor_cost" label="已归属人工成本" min-width="150" align="right"><template #default="{ row }">{{ money(row.allocated_labor_cost) }}</template></el-table-column>
    </el-table>
    <el-empty v-if="!loading && !data?.items.length" description="该期间没有已关联的外勤活动" :image-size="64" />
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { apiClient } from '@/api'
import { getPersonnelActivity, type PersonnelActivityItem } from '@/api/financePerformance'
import { getErrorMessage } from '@/utils/error'
import { formatMoney } from '@/utils/format'

const props = withDefaults(defineProps<{ employeeId?: string; compact?: boolean }>(), { compact: false })
const currentMonth = new Date().toLocaleDateString('sv-SE').slice(0, 7)
const startDate = ref(`${currentMonth}-01`)
const endDate = ref(new Date().toLocaleDateString('sv-SE'))
const loading = ref(false)
const exporting = ref(false)
const data = ref<{ period: { start_date: string; end_date: string }; items: PersonnelActivityItem[] }>()

function money(value: string | number) { return formatMoney(Number(value || 0)) }
function clock(value?: string | null) { return value ? new Date(value).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' }) : '-' }

async function load() {
  if (!startDate.value || !endDate.value) return
  loading.value = true
  try {
    data.value = await getPersonnelActivity({
      start_date: startDate.value,
      end_date: endDate.value,
      employee_id: props.employeeId,
    })
  } catch (error: unknown) {
    ElMessage.error(getErrorMessage(error))
  } finally {
    loading.value = false
  }
}

async function exportCsv() {
  exporting.value = true
  try {
    const response = await apiClient.get('/finance/personnel-activity/export', {
      params: { start_date: startDate.value, end_date: endDate.value, employee_id: props.employeeId },
      responseType: 'blob',
    })
    const url = window.URL.createObjectURL(response.data as Blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `人员业务活动_${startDate.value}_${endDate.value}.csv`
    link.click()
    window.URL.revokeObjectURL(url)
  } catch (error: unknown) {
    ElMessage.error(getErrorMessage(error))
  } finally {
    exporting.value = false
  }
}

watch(() => props.employeeId, load)
onMounted(load)
</script>

<style scoped>
.activity-panel { width: 100%; }
.filters, .filter-actions { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.filters { margin-bottom: 12px; }
h3 { margin: 0 0 4px; font-size: 16px; }
p { margin: 0; color: var(--ad-text-secondary); font-size: 12px; }
.compact-filters { justify-content: flex-end; margin-bottom: 8px; }
</style>
