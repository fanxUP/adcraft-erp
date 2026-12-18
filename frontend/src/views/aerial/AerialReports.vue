<template>
  <AppPage>
    <template #header><PageHeader title="高空车统计报表" description="按月查看出车、应收、报销、费用和人员汇总。" /></template>

    <el-tabs v-model="activeTab" @tab-change="handleTabChange">
      <!-- 月度统计 -->
      <el-tab-pane label="月度统计" name="monthly">
        <el-form :inline="true" style="margin-bottom: 16px">
          <el-form-item label="月份"><el-date-picker v-model="month" type="month" value-format="YYYY-MM" /></el-form-item>
          <el-button @click="loadMonthly" type="primary">查询</el-button>
        </el-form>
        <el-row :gutter="16" v-if="monthlyData">
          <el-col :span="6" v-for="card in monthlyCards" :key="card.label" style="margin-bottom: 12px">
            <el-card shadow="hover" body-style="padding: 16px">
              <div style="font-size: 13px; color: var(--ad-text-secondary)">{{ card.label }}</div>
              <div style="font-size: 22px; font-weight: 700; margin-top: 4px" :style="{ color: card.color || '#303133' }">{{ card.value }}</div>
            </el-card>
          </el-col>
        </el-row>
      </el-tab-pane>

      <!-- 待收款 -->
      <el-tab-pane label="待收款" name="receivables">
        <el-form inline @submit.prevent="searchReceivables">
          <el-form-item label="作业日期">
            <el-date-picker v-model="range" type="daterange" value-format="YYYY-MM-DD" />
          </el-form-item>
          <el-form-item label="客户"><el-input v-model="customer" clearable /></el-form-item>
          <el-button type="primary" native-type="submit">查询</el-button>
          <el-button @click="customer = ''; range = []; searchReceivables()">重置</el-button>
        </el-form>
        <el-table :data="receivables.items || []" stripe v-loading="loading">
          <el-table-column prop="work_date" label="日期" width="100" />
          <el-table-column prop="customer_name" label="客户" width="120" />
          <el-table-column prop="work_location" label="地点" width="140" />
          <el-table-column prop="final_amount" label="应收" width="90" align="right"><template #default="{ row }">{{ formatMoney(row.final_amount) }}</template></el-table-column>
          <el-table-column prop="received_amount" label="实收" width="90" align="right"><template #default="{ row }">{{ formatMoney(row.received_amount) }}</template></el-table-column>
          <el-table-column prop="unpaid_amount" label="未收" width="90" align="right"><template #default="{ row }"><span style="color: var(--el-color-danger)">{{ formatMoney(row.unpaid_amount) }}</span></template></el-table-column>
        </el-table>
        <div style="margin-top: 12px; font-weight: 600">筛选范围待收总额：{{ formatMoney(receivables.total_unpaid) }}</div>
        <el-pagination v-model:current-page="page" v-model:page-size="size" :total="receivables.total"
          :page-sizes="[20, 50, 100]" layout="total, sizes, prev, pager, next"
          @current-change="loadReceivables" @size-change="page = 1; loadReceivables()" />
      </el-tab-pane>

      <el-tab-pane v-if="auth.can('aerial:finance')" label="利润核查" name="check">
        <el-button :loading="checking" @click="checkProfits">预览全部作业差异</el-button>
        <p>只读核查，保留原始记录。明细不符时请先核对直接录入金额。</p>
        <template v-if="preview">
          <p>利润差异 {{ preview.items.length }} 条，预计利润差额 {{ formatMoney(preview.estimated_delta) }}。
            按公式计算，预计利润合计 {{ formatMoney(preview.estimated_after) }}，毛利合计 {{ formatMoney(preview.gross_after) }}。</p>
          <el-table :data="preview.items" max-height="420" empty-text="利润一致">
            <el-table-column prop="ledger_no" label="作业单" min-width="170" />
            <el-table-column prop="before.estimated_profit" label="原预计利润" />
            <el-table-column prop="after.estimated_profit" label="公式预计利润" />
            <el-table-column prop="before.gross_profit" label="原毛利" />
            <el-table-column prop="after.gross_profit" label="公式毛利" />
          </el-table>
          <p>明细待核对 {{ preview.conflicts.length }} 条</p>
          <el-table v-if="preview.conflicts.length" :data="preview.conflicts" max-height="320">
            <el-table-column prop="ledger_no" label="作业单" width="190" />
            <el-table-column label="金额差异">
              <template #default="{ row }">
                <div v-for="d in row.detail_differences" :key="d.field">
                  {{ d.label }}登记 {{ formatMoney(d.stored) }}，明细 {{ d.count }} 条合计 {{ formatMoney(d.detail) }}
                </div>
              </template>
            </el-table-column>
          </el-table>
          <p style="overflow-wrap:anywhere">公式 {{ preview.formula_version }} · 快照 SHA-256 {{ preview.snapshot_sha256 }}</p>
        </template>
      </el-tab-pane>

      <!-- 待报销 -->
      <el-tab-pane label="待报销" name="reimbursements">
        <h4>待报销垫付</h4>
        <el-table :data="reimbursements.pending_reimbursement || []" stripe v-loading="loading" size="small">
          <el-table-column prop="expense_date" label="日期" width="100" />
          <el-table-column prop="name" label="人员" width="80" />
          <el-table-column prop="expense_type" label="类型" width="80" />
          <el-table-column prop="amount" label="金额" width="80" align="right"><template #default="{ row }">{{ formatMoney(row.amount) }}</template></el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- 费用分类 -->
      <el-tab-pane label="费用分类" name="costs">
        <el-form :inline="true" style="margin-bottom: 16px">
          <el-form-item label="月份"><el-date-picker v-model="costMonth" type="month" value-format="YYYY-MM" clearable /></el-form-item>
          <el-button @click="loadCosts" type="primary">查询</el-button>
        </el-form>
        <el-table :data="costData" stripe v-loading="loading">
          <el-table-column prop="cost_type" label="费用类型" width="150"><template #default="{ row }">{{ costTypeLabel(row.cost_type) }}</template></el-table-column>
          <el-table-column prop="pending" label="待审核" width="120" align="right" />
          <el-table-column prop="independent" label="其中独立费用" width="140" align="right" />
          <el-table-column prop="total" label="已确认合计" width="120" align="right"><template #default="{ row }">{{ formatMoney(row.total) }}</template></el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- 人员汇总 -->
      <el-tab-pane label="人员汇总" name="personnel">
        <el-form :inline="true" style="margin-bottom: 16px">
          <el-form-item label="月份"><el-date-picker v-model="personnelMonth" type="month" value-format="YYYY-MM" /></el-form-item>
          <el-button @click="loadPersonnel" type="primary">查询</el-button>
        </el-form>
        <el-table :data="personnelData" stripe v-loading="loading">
          <el-table-column prop="name" label="人员" width="120" />
          <el-table-column prop="trip_count" label="出车趟数" width="90" />
          <el-table-column prop="receivable" label="应收" width="100" align="right"><template #default="{ row }">{{ formatMoney(row.receivable) }}</template></el-table-column>
          <el-table-column prop="received" label="实收" width="100" align="right"><template #default="{ row }">{{ formatMoney(row.received) }}</template></el-table-column>
          <el-table-column prop="wages" label="工资" width="100" align="right"><template #default="{ row }">{{ formatMoney(row.wages) }}</template></el-table-column>
        </el-table>
      </el-tab-pane>

      <el-tab-pane v-if="auth.can('finance:view_cost')" label="经营分析" name="performance">
        <FinancePerformancePanel object-type="aerial" />
      </el-tab-pane>
    </el-tabs>
  </AppPage>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { ElMessage } from 'element-plus'
import {
  previewAerialProfits, type ProfitPreview,
  getAerialReportMonthly, getAerialReportReceivables, getAerialReportReimbursements,
  getAerialReportCosts, getAerialReportPersonnelSummary,
  type AerialQueryParams,
  type AerialCostReportItem,
  type AerialPersonnelSummaryItem,
  type AerialReceivablesReport,
  type AerialReimbursementsReport,
  type AerialSummary,
} from '@/api/aerial'
import { getErrorMessage } from '@/utils/error'
import FinancePerformancePanel from '@/components/finance/FinancePerformancePanel.vue'
import { AppPage, PageHeader } from '@/components/ui'
import { formatMoney } from '@/utils/format'

const loading = ref(false)
const activeTab = ref('monthly')
const month = ref(new Date().toISOString().slice(0, 7))
const costMonth = ref('')
const personnelMonth = ref(new Date().toISOString().slice(0, 7))

const monthlyData = ref<AerialSummary | null>(null)
const receivables = ref<AerialReceivablesReport>({ items: [], total: 0, total_unpaid: 0 })
const reimbursements = ref<AerialReimbursementsReport>({
  pending_reimbursement: [],
  pending_reimbursement_total: 0,
})
const costData = ref<AerialCostReportItem[]>([])
const personnelData = ref<AerialPersonnelSummaryItem[]>([])

const monthlyCards = computed(() => {
  const d = monthlyData.value
  return [
    { label: '出车天数', value: d?.work_days || 0, color: 'var(--el-color-primary)' },
    { label: '出车趟数', value: d?.trip_count || 0 },
    { label: '应收金额', value: formatMoney(d?.receivable) },
    { label: '实收金额', value: formatMoney(d?.received) },
    { label: '待收金额', value: formatMoney(d?.unpaid), color: (d?.unpaid || 0) > 0 ? 'var(--el-color-danger)' : 'var(--ad-text-secondary)' },
    { label: '人员工资', value: formatMoney(d?.wages) },
    { label: '报 销', value: formatMoney(d?.reimbursements) },
    { label: '车辆费用', value: formatMoney(d?.vehicle_costs) },
    { label: '毛利润', value: formatMoney(d?.gross_profit), color: (d?.gross_profit || 0) >= 0 ? 'var(--el-color-success)' : 'var(--el-color-danger)' },
    { label: '预计利润', value: formatMoney(d?.estimated_profit || 0) },
    { label: '平均趟收入', value: formatMoney(d?.avg_trip_revenue) },
    { label: '平均趟利润', value: formatMoney(d?.avg_trip_profit) },
  ]
})

async function loadMonthly() {
  if (!month.value) return
  loading.value = true
  try { monthlyData.value = await getAerialReportMonthly(month.value) }
  catch (error: unknown) { ElMessage.error(getErrorMessage(error)) } finally { loading.value = false }
}

const auth = useAuthStore()
const checking = ref(false)
const preview = ref<ProfitPreview>()
async function checkProfits() {
  checking.value = true
  preview.value = undefined
  try { preview.value = await previewAerialProfits() }
  catch (error) { ElMessage.error(getErrorMessage(error)) }
  finally { checking.value = false }
}

const page = ref(1)
const size = ref(20)
const range = ref<string[]>([])
const customer = ref('')
let applied: AerialQueryParams = {}
let requestId = 0
function searchReceivables() {
  page.value = 1
  applied = { date_from: range.value?.[0], date_to: range.value?.[1], customer_name: customer.value.trim() }
  loadReceivables()
}

async function loadReceivables() {
  const id = ++requestId
  loading.value = true
  try {
    const result = await getAerialReportReceivables({ ...applied, page: page.value, page_size: size.value })
    if (id === requestId) receivables.value = result
  } catch (error) {
    if (id === requestId) {
      receivables.value = { items: [], total: 0, total_unpaid: 0 }
      ElMessage.error(getErrorMessage(error))
    }
  } finally { if (id === requestId) loading.value = false }
}

async function loadReimbursements() {
  loading.value = true
  try { reimbursements.value = await getAerialReportReimbursements() }
  catch (error: unknown) { ElMessage.error(getErrorMessage(error)) } finally { loading.value = false }
}

async function loadCosts() {
  loading.value = true
  try { costData.value = await getAerialReportCosts(costMonth.value || undefined) || [] }
  catch (error: unknown) { ElMessage.error(getErrorMessage(error)) } finally { loading.value = false }
}

async function loadPersonnel() {
  if (!personnelMonth.value) return
  loading.value = true
  try { personnelData.value = await getAerialReportPersonnelSummary(personnelMonth.value) || [] }
  catch (error: unknown) { ElMessage.error(getErrorMessage(error)) } finally { loading.value = false }
}

function handleTabChange(tab: string) {
  if (tab === 'monthly') loadMonthly()
  else if (tab === 'receivables') loadReceivables()
  else if (tab === 'reimbursements') loadReimbursements()
  else if (tab === 'costs') loadCosts()
  else if (tab === 'personnel') loadPersonnel()
}

function costTypeLabel(t: string) {
  const m: Record<string, string> = { fuel: '油费', maintenance: '维修费', insurance: '保险费', inspection: '年检费', violation: '违章罚款', tire: '轮胎', hydraulic_system: '液压系统', boom_repair: '升降臂维修', platform_repair: '平台维修', safety_equipment: '安全用品', tool_consumables: '工具耗材', parking: '停车费', toll: '过路费', loan: '贷款/月供', depreciation: '折旧', other: '其他' }
  return m[t] || t
}

onMounted(loadMonthly)
</script>
