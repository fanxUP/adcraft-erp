<template>
  <div class="aerial-dashboard">
    <h2>高空作业车看板</h2>

    <p>毛利按实收扣除工资、登记垫付和直接车费计算，待收不含免费及订单内结算作业。</p>
    <el-row :gutter="16" style="margin-bottom: 20px">
      <el-col :xs="12" :sm="8" :md="6" v-for="card in overviewCards" :key="card.label" style="margin-bottom: 12px">
        <el-card shadow="hover" body-style="padding: 16px">
          <div style="font-size: 13px; color: var(--ad-text-secondary); margin-bottom: 8px">{{ card.label }}</div>
          <div style="font-size: 24px; font-weight: 700" :style="{ color: card.color || '#303133' }">
            {{ card.value }}
          </div>
        </el-card>
      </el-col>
    </el-row>

    <el-row :gutter="16">
      <!-- 今日出车台账 -->
      <el-col :span="16" style="margin-bottom: 20px">
        <el-card>
          <template #header><span style="font-weight: 600">今日出车台账</span></template>
          <el-table :data="todayLedgers" stripe size="small" v-loading="loading">
            <el-table-column prop="work_date" label="日期" width="100" />
            <el-table-column prop="ledger_no" label="台账编号" width="150" />
            <el-table-column prop="name" label="人员" width="80" />
            <el-table-column prop="customer_name" label="客户" width="120" />
            <el-table-column prop="work_location" label="作业地点" min-width="120" />
            <el-table-column prop="receivable_amount" label="应收" width="80" align="right">
              <template #default="{ row }">¥{{ row.receivable_amount }}</template>
            </el-table-column>
            <el-table-column prop="received_amount" label="实收" width="80" align="right">
              <template #default="{ row }">¥{{ row.received_amount }}</template>
            </el-table-column>
          </el-table>
          <el-empty v-if="!loading && todayLedgers.length === 0" description="今日暂无出车记录" />
        </el-card>
      </el-col>

      <!-- 提醒 -->
      <el-col :span="8" style="margin-bottom: 20px">
        <el-card>
          <template #header><span style="font-weight: 600">到期提醒</span></template>
          <div v-if="reminders.length === 0" style="color: var(--ad-text-secondary); text-align: center; padding: 20px">暂无提醒</div>
          <div v-for="r in reminders" :key="r.type + r.plate" style="padding: 8px 0; border-bottom: 1px solid #f0f0f0">
            <el-tag :type="r.urgent ? 'danger' : 'warning'" size="small" style="margin-right: 8px">
              {{ r.type === 'insurance' ? '保险' : r.type === 'inspection' ? '年检' : '保养' }}
            </el-tag>
            <span>{{ r.vehicle }} ({{ r.plate }})</span>
            <div style="font-size: 12px; color: var(--ad-text-secondary); margin-top: 4px">
              {{ r.expire_date || r.due_date }} · 剩余 {{ r.days_left }} 天
            </div>
          </div>
        </el-card>
      </el-col>
    </el-row>
    <FinancePerformancePanel v-if="auth.can('finance:view_cost')" object-type="aerial" compact />
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import FinancePerformancePanel from '@/components/finance/FinancePerformancePanel.vue'
import { useAuthStore } from '@/stores/auth'
import {
  getAerialDashboardOverview,
  getAerialDashboardToday,
  getAerialDashboardReminders,
  type AerialDashboardOverview,
  type AerialLedger,
  type AerialReminder,
} from '@/api/aerial'

const auth = useAuthStore()

const loading = ref(false)
const emptySummary = {
  trip_count: 0,
  receivable: 0,
  received: 0,
  unpaid: 0,
  wages: 0,
  reimbursements: 0,
  vehicle_costs: 0,
  gross_profit: 0,
}
const overview = ref<AerialDashboardOverview>({ today: emptySummary, monthly: emptySummary })
const todayLedgers = ref<AerialLedger[]>([])
const reminders = ref<AerialReminder[]>([])

const overviewCards = computed(() => {
  const t = overview.value.today || {}
  const m = overview.value.monthly || {}
  return [
    { label: '今日出车', value: t.trip_count || 0, color: 'var(--el-color-primary)' },
    { label: '今日应收', value: `¥${t.receivable || 0}`, color: 'var(--el-color-success)' },
    { label: '今日实收', value: `¥${t.received || 0}` },
    { label: '今日待收', value: `¥${t.unpaid || 0}`, color: t.unpaid > 0 ? 'var(--el-color-danger)' : 'var(--ad-text-secondary)' },
    { label: '今日工资', value: `¥${t.wages || 0}` },
    { label: '今日报销', value: `¥${t.reimbursements || 0}` },
    { label: '今日车辆费', value: `¥${t.vehicle_costs || 0}` },
    { label: '今日毛利', value: `¥${t.gross_profit || 0}`, color: (t.gross_profit || 0) >= 0 ? 'var(--el-color-success)' : 'var(--el-color-danger)' },
    { label: '本月应收', value: `¥${m.receivable || 0}`, color: 'var(--el-color-primary)' },
    { label: '本月实收', value: `¥${m.received || 0}` },
    { label: '本月待收', value: `¥${m.unpaid || 0}`, color: m.unpaid > 0 ? 'var(--el-color-danger)' : 'var(--ad-text-secondary)' },
    { label: '本月预计利润', value: `¥${m.estimated_profit || 0}`, color: 'var(--el-color-primary)' },
    { label: '本月毛利', value: `¥${m.gross_profit || 0}`, color: (m.gross_profit || 0) >= 0 ? 'var(--el-color-success)' : 'var(--el-color-danger)' },
  ]
})

async function loadData() {
  loading.value = true
  try {
    const [ov, today, rem] = await Promise.all([
      getAerialDashboardOverview(),
      getAerialDashboardToday(),
      getAerialDashboardReminders(),
    ])
    overview.value = ov || { today: emptySummary, monthly: emptySummary }
    todayLedgers.value = today || []
    reminders.value = rem || []
  } catch (e) {
    console.error(e)
  } finally {
    loading.value = false
  }
}

onMounted(loadData)
</script>

<style scoped>
.aerial-dashboard { padding: 0; }
</style>
