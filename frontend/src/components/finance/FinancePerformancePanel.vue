<template>
  <section class="performance-panel">
    <el-card v-if="compact" shadow="never">
      <template #header><strong>本月车辆经营概览</strong></template>
      <div class="metric-grid compact-grid">
        <div class="metric"><span>业务收入</span><b>{{ money(totals.revenue) }}</b></div>
        <div class="metric"><span>确认成本</span><b>{{ money(totals.cost) }}</b></div>
        <div v-if="objectType !== 'vehicle'" class="metric"><span>暂估经营利润</span><b>{{ money(totals.profit) }}</b></div>
        <div class="metric"><span>待收</span><b>{{ money(totals.receivable) }}</b></div>
      </div>
      <div class="compact-footer">{{ data?.period.start_date }} 至 {{ data?.period.end_date }} · 待审核成本 {{ money(totals.pending) }}，未计入利润</div>
    </el-card>
    <el-card v-else shadow="never">
      <template #header>
        <div class="panel-header">
          <div>
            <strong>车辆经营分析</strong>
            <span class="period-label">{{ data?.period.start_date || startDate }} 至 {{ data?.period.end_date || endDate }}</span>
          </div>
          <div class="panel-actions">
            <el-date-picker v-model="startDate" type="date" value-format="YYYY-MM-DD" placeholder="开始日期" />
            <el-date-picker v-model="endDate" type="date" value-format="YYYY-MM-DD" placeholder="结束日期" />
            <el-button type="primary" :loading="loading" @click="load">查询</el-button>
            <el-button :loading="exporting" @click="exportCsv">导出</el-button>
          </div>
        </div>
      </template>

      <el-alert
        v-if="objectType === 'vehicle'"
        title="普通车辆只统计已归属成本和现金流；没有可确认的业务收入时不推算收入或利润。"
        type="info" :closable="false" show-icon style="margin-bottom: 12px"
      />
      <el-alert
        title="利润按已确认成本暂估，未扣除待审核成本、未归属费用及尚未分摊的人工成本。人员参与作业金额仅作业务背景，不作为个人业绩。"
        type="warning" :closable="false" show-icon style="margin-bottom: 12px"
      />
      <el-alert
        v-if="data?.unallocated && (data.unallocated.bank_entries.count || data.unallocated.expenses.count)"
        :title="`车辆归属待核：手工台账 ${data.unallocated.bank_entries.count} 条 / ${money(data.unallocated.bank_entries.amount)}；支出单 ${data.unallocated.expenses.count} 条 / ${money(data.unallocated.expenses.amount)}。两类来源金额分列，不能直接相加。`"
        type="warning" :closable="false" show-icon style="margin-bottom: 12px"
      />

      <div class="metric-grid">
        <div class="metric"><span>业务收入</span><b>{{ money(totals.revenue) }}</b></div>
        <div class="metric"><span>已确认成本</span><b>{{ money(totals.cost) }}</b></div>
        <div v-if="objectType !== 'vehicle'" class="metric"><span>暂估经营利润</span><b>{{ money(totals.profit) }}</b></div>
        <div class="metric"><span>待收</span><b>{{ money(totals.receivable) }}</b></div>
        <div class="metric"><span>现金净流入</span><b>{{ money(totals.cash) }}</b></div>
        <div class="metric"><span>待审核成本</span><b>{{ money(totals.pending) }}</b></div>
      </div>

      <el-table :data="data?.items || []" stripe border v-loading="loading" @row-click="openDetails">
        <el-table-column label="车辆" min-width="190">
          <template #default="{ row }">
            <div>{{ row.plate_number }} · {{ row.vehicle_name }}</div>
            <el-tag size="small" :type="row.vehicle_type === 'aerial' ? 'warning' : 'info'">
              {{ row.vehicle_type === 'aerial' ? '高空作业车' : '普通车辆' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="出车 / 作业次数" min-width="130" align="right">
          <template #default="{ row }">{{ row.vehicle_type === 'aerial' ? row.job_count : row.dispatch_count }}</template>
        </el-table-column>
        <el-table-column label="业务收入" min-width="110" align="right"><template #default="{ row }">{{ money(row.business_revenue) }}</template></el-table-column>
        <el-table-column label="实收 / 待收" min-width="140" align="right">
          <template #default="{ row }">{{ money(row.received_amount) }} / {{ money(row.receivable_amount) }}</template>
        </el-table-column>
        <el-table-column label="直接成本" min-width="110" align="right"><template #default="{ row }">{{ money(row.direct_cost) }}</template></el-table-column>
        <el-table-column label="独立费用" min-width="110" align="right"><template #default="{ row }">{{ money(row.independent_cost) }}</template></el-table-column>
        <el-table-column label="人工归属" min-width="110" align="right"><template #default="{ row }">{{ money(row.labor_cost) }}</template></el-table-column>
        <el-table-column label="确认成本" min-width="110" align="right"><template #default="{ row }">{{ money(row.confirmed_cost) }}</template></el-table-column>
        <el-table-column label="暂估经营利润" min-width="110" align="right"><template #default="{ row }"><b>{{ row.operating_profit === null ? '—' : money(row.operating_profit) }}</b></template></el-table-column>
        <el-table-column label="现金净流入" min-width="120" align="right"><template #default="{ row }">{{ money(row.cash_net) }}</template></el-table-column>
        <el-table-column label="待审核" min-width="100" align="right"><template #default="{ row }">{{ money(row.pending_cost) }}</template></el-table-column>
        <el-table-column label="明细" fixed="right" width="80"><template #default="{ row }"><el-button link type="primary" @click.stop="openDetails(row)">下钻</el-button></template></el-table-column>
      </el-table>
      <el-empty v-if="!loading && !data?.items.length" description="该期间没有已归属的车辆数据" :image-size="72" />
    </el-card>

    <el-dialog v-if="!compact" v-model="detailVisible" :title="detailTitle" width="min(1000px, 96vw)">
      <template v-if="detail">
        <el-descriptions :column="3" border size="small" style="margin-bottom: 14px">
          <el-descriptions-item label="业务收入">{{ money(detail.summary.business_revenue) }}</el-descriptions-item>
          <el-descriptions-item label="确认成本">{{ money(detail.summary.confirmed_cost) }}</el-descriptions-item>
          <el-descriptions-item label="暂估经营利润">{{ money(detail.summary.operating_profit) }}</el-descriptions-item>
          <el-descriptions-item label="实收">{{ money(detail.summary.received_amount) }}</el-descriptions-item>
          <el-descriptions-item label="待收">{{ money(detail.summary.receivable_amount) }}</el-descriptions-item>
          <el-descriptions-item label="现金净流入">{{ money(detail.summary.cash_net) }}</el-descriptions-item>
        </el-descriptions>
        <el-table :data="detail.details" stripe max-height="55vh">
          <el-table-column prop="business_date" label="日期 / 成本月" width="150" />
          <el-table-column prop="category" label="项目" width="140" />
          <el-table-column prop="description" label="来源说明" min-width="180" />
          <el-table-column prop="amount" label="金额" width="120" align="right"><template #default="{ row }">{{ money(row.amount) }}</template></el-table-column>
          <el-table-column prop="received_amount" label="实收" width="110" align="right"><template #default="{ row }">{{ row.received_amount ? money(row.received_amount) : '-' }}</template></el-table-column>
          <el-table-column prop="receivable_amount" label="待收" width="110" align="right"><template #default="{ row }">{{ row.receivable_amount ? money(row.receivable_amount) : '-' }}</template></el-table-column>
          <el-table-column prop="status" label="状态" width="115" />
        </el-table>
      </template>
      <el-empty v-else description="正在读取明细" />
    </el-dialog>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import {
  downloadFinanceVehiclePerformance,
  getFinanceVehiclePerformance,
  getFinanceVehiclePerformanceDetails,
  type FinancePerformanceDetailsResponse,
  type FinancePerformanceItem,
  type FinancePerformanceObjectType,
  type FinancePerformanceResponse,
} from '@/api/financePerformance'
import { getErrorMessage } from '@/utils/error'
import { formatMoney } from '@/utils/format'

const props = withDefaults(defineProps<{ objectType?: FinancePerformanceObjectType; compact?: boolean }>(), { objectType: 'all', compact: false })
const currentMonth = new Date().toLocaleDateString('sv-SE').slice(0, 7)
const startDate = ref(`${currentMonth}-01`)
const endDate = ref(new Date().toLocaleDateString('sv-SE'))
const loading = ref(false)
const exporting = ref(false)
const data = ref<FinancePerformanceResponse>()
const detail = ref<FinancePerformanceDetailsResponse>()
const detailVisible = ref(false)
const detailTitle = ref('车辆经营明细')

const totals = computed(() => (data.value?.items || []).reduce((acc, row) => {
  acc.revenue += Number(row.business_revenue || 0)
  acc.cost += Number(row.confirmed_cost || 0)
  acc.profit += Number(row.operating_profit || 0)
  acc.receivable += Number(row.receivable_amount || 0)
  acc.cash += Number(row.cash_net || 0)
  acc.pending += Number(row.pending_cost || 0)
  return acc
}, { revenue: 0, cost: 0, profit: 0, receivable: 0, cash: 0, pending: 0 }))

function money(value: string | number | null | undefined) {
  if (value == null) return '—'
  return formatMoney(Number(value || 0))
}

async function load() {
  if (!startDate.value || !endDate.value) return
  loading.value = true
  try {
    data.value = await getFinanceVehiclePerformance({
      start_date: startDate.value,
      end_date: endDate.value,
      object_type: props.objectType,
    })
  } catch (error: unknown) {
    ElMessage.error(getErrorMessage(error))
  } finally {
    loading.value = false
  }
}

async function openDetails(row: FinancePerformanceItem) {
  detailVisible.value = true
  detail.value = undefined
  detailTitle.value = `${row.plate_number} · ${row.vehicle_name} · 经营明细`
  try {
    detail.value = await getFinanceVehiclePerformanceDetails({
      object_type: row.vehicle_type,
      object_id: row.object_id,
      start_date: startDate.value,
      end_date: endDate.value,
    })
  } catch (error: unknown) {
    detailVisible.value = false
    ElMessage.error(getErrorMessage(error))
  }
}

async function exportCsv() {
  exporting.value = true
  try {
    const response = await downloadFinanceVehiclePerformance({
      start_date: startDate.value,
      end_date: endDate.value,
      object_type: props.objectType,
    })
    const url = window.URL.createObjectURL(response.data as Blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `车辆经营分析_${startDate.value}_${endDate.value}.csv`
    link.click()
    window.URL.revokeObjectURL(url)
  } catch (error: unknown) {
    ElMessage.error(getErrorMessage(error))
  } finally {
    exporting.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.performance-panel { margin-top: 16px; }
.panel-header, .panel-actions { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.panel-actions { justify-content: flex-end; }
.period-label { margin-left: 10px; color: var(--ad-text-secondary); font-size: 12px; font-weight: 400; }
.metric-grid { display: grid; grid-template-columns: repeat(6, minmax(120px, 1fr)); gap: 10px; margin-bottom: 14px; }
.metric { padding: 12px; border: 1px solid var(--el-border-color-light); border-radius: 6px; display: flex; flex-direction: column; gap: 6px; }
.metric span { color: var(--ad-text-secondary); font-size: 12px; }
.metric b { font-size: 18px; }
.compact-grid { margin-bottom: 0; }
.compact-footer { margin-top: 10px; color: var(--ad-text-secondary); font-size: 12px; }
@media (max-width: 900px) { .metric-grid { grid-template-columns: repeat(2, minmax(120px, 1fr)); } }
</style>
