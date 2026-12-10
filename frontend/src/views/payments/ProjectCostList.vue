<template>
  <div class="page">
    <div class="page-header">
      <h2>项目成本</h2>
    </div>

    <!-- Unified filter -->
    <el-card shadow="never" class="filter-card">
      <el-form inline>
        <el-form-item label="来源">
          <el-select v-model="filterType" clearable placeholder="全部" style="width: 120px" @change="handleSourceChange">
            <el-option label="全部" value="all" />
            <el-option label="订单" value="order" />
            <el-option label="历史报价" value="quote" />
          </el-select>
        </el-form-item>
        <el-form-item label="关键词">
          <el-input v-model="keyword" placeholder="编号/项目名称" clearable style="width: 220px" @keyup.enter="handleSearch" />
        </el-form-item>
        <el-form-item v-if="filterType !== 'quote'" label="状态">
          <el-select v-model="statusFilter" clearable placeholder="全部" style="width: 120px" @change="handleSearch">
            <el-option label="待确认" value="pending_confirm" />
            <el-option label="已确认" value="confirmed" />
            <el-option label="进行中" value="in_progress" />
            <el-option label="生产中" value="in_production" />
            <el-option label="安装中" value="in_installation" />
            <el-option label="已完成" value="completed" />
            <el-option label="已取消" value="cancelled" />
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-button @click="handleSearch" type="primary">搜索</el-button>
          <el-button @click="handleReset">重置</el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <el-alert
      v-if="listLoadError"
      type="error"
      :closable="false"
      style="margin-top: 16px"
      :title="listLoadError"
    >
      <template #default>
        <el-button size="small" type="primary" @click="fetchData">重试加载</el-button>
      </template>
    </el-alert>

    <el-alert
      v-if="costSummaryStatus === 'error'"
      type="error"
      :closable="false"
      style="margin-top: 16px"
      title="订单实际成本汇总加载失败，金额未计入本页合计。"
    >
      <template #default>
        <el-button size="small" type="primary" @click="fetchData">重试加载</el-button>
      </template>
    </el-alert>

    <!-- Unified table -->
    <el-table
      :data="combinedList"
      v-loading="loading"
      stripe
      style="margin-top: 16px"
      row-key="id"
      :show-summary="combinedList.length > 0"
      :summary-method="summaryMethod"
    >
      <el-table-column label="来源" width="100" fixed>
        <template #default="{ row }">
          <el-tag v-if="row._type === 'order'" type="primary" size="small">订单</el-tag>
          <el-tag v-else type="success" size="small">报价</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="编号" width="180">
        <template #default="{ row }">{{ row.doc_no }}</template>
      </el-table-column>
      <el-table-column prop="project_name" label="项目名称" min-width="200" show-overflow-tooltip />
      <el-table-column label="客户" min-width="160" show-overflow-tooltip>
        <template #default="{ row }">{{ row.customer_name || '-' }}</template>
      </el-table-column>
      <el-table-column label="部门/科室" min-width="140" show-overflow-tooltip>
        <template #default="{ row }">{{ row.department || '-' }}</template>
      </el-table-column>
      <el-table-column v-if="filterType !== 'quote'" label="状态" width="100">
        <template #default="{ row }">
          <StatusTag v-if="row._type === 'order'" :status="row.status_view || row.status" size="sm" />
          <span v-else>-</span>
        </template>
      </el-table-column>
      <el-table-column label="订单收入 / 报价金额" width="160" align="right">
        <template #default="{ row }">{{ row.total_amount == null ? '-' : `¥ ${row.total_amount.toFixed(2)}` }}</template>
      </el-table-column>
      <el-table-column label="成本（订单实际 / 报价预计）" width="200" align="right">
        <template #default="{ row }">
          <span v-if="row._type === 'order' && costSummaryStatus !== 'loaded'">
            {{ costSummaryStatus === 'error' ? '未加载' : '加载中…' }}
          </span>
          <span v-else :style="{ color: getRowProjectCost(row) > 0 ? 'var(--el-color-warning)' : '' }">
            ¥ {{ getRowProjectCost(row).toFixed(2) }}
          </span>
        </template>
      </el-table-column>
      <el-table-column label="创建时间" width="160">
        <template #default="{ row }">{{ formatDate(row.created_at) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="200" fixed="right">
        <template #default="{ row }">
          <el-button size="small" @click="$router.push(row._type === 'order' ? `/project-costs/${row.id}` : `/quote-costs/${row.id}`)">
            登记成本
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-pagination
      v-model:current-page="page"
      v-model:page-size="pageSize"
      :page-sizes="[10, 20, 50, 100]"
      :total="totalCount"
      layout="total, sizes, prev, pager, next"
      style="margin-top: 16px; justify-content: flex-end"
      @change="fetchData"
    />
  </div>
</template>

<script setup lang="ts">
import { formatDate } from '@/utils/datetime'
import { ref, computed, onActivated, onDeactivated, onMounted, onUnmounted } from 'vue'
import { getProjectCostDocuments, getProjectCostSummary } from '@/api/payments'
import type { ProjectCostDocumentResponse } from '@/types/api'
import { StatusTag } from '@/components/ui'
import { getProjectCostPageRowAmount, sumCurrentPageProjectCosts } from '@/utils/projectCostPageSummary'

const loading = ref(false)
const keyword = ref('')
const filterType = ref('order')
const statusFilter = ref('')
const page = ref(1)
const pageSize = ref(20)

type CombinedRow = ProjectCostDocumentResponse & { _type: 'order' | 'quote' }

const allRows = ref<CombinedRow[]>([])
const totalCount = ref(0)
const costSummaryStatus = ref<'loading' | 'loaded' | 'error'>('loaded')
const listLoadError = ref('')

const REFRESH_INTERVAL_MS = 15000
let refreshTimer: ReturnType<typeof setInterval> | null = null
let fetchRequestId = 0

// Cost summary map for orders
const costMap = ref<Record<string, number>>({})

const combinedList = computed(() => allRows.value)

const currentPageOrderCostTotal = computed(() =>
  sumCurrentPageProjectCosts(combinedList.value.filter(row => row._type === 'order'), costMap.value),
)
const currentPageQuoteCostEstimate = computed(() =>
  sumCurrentPageProjectCosts(combinedList.value.filter(row => row._type === 'quote'), costMap.value),
)

type SummaryColumn = { label?: string }

function summaryMethod({ columns }: { columns: SummaryColumn[] }) {
  return columns.map((column, index) => {
    if (index === 0) return `本页合计（${combinedList.value.length}条）`
    if (column.label === '成本（订单实际 / 报价预计）') {
      const actual = costSummaryStatus.value === 'loaded'
        ? `实际 ¥ ${currentPageOrderCostTotal.value.toFixed(2)}`
        : `实际成本${costSummaryStatus.value === 'error' ? '未加载' : '加载中'}`
      return `${actual} / 预计 ¥ ${currentPageQuoteCostEstimate.value.toFixed(2)}`
    }
    return ''
  })
}

function getRowProjectCost(row: CombinedRow) {
  return getProjectCostPageRowAmount(row, costMap.value)
}

async function fetchData() {
  const requestId = ++fetchRequestId
  loading.value = true
  listLoadError.value = ''
  costMap.value = {}
  costSummaryStatus.value = 'loading'
  try {
    const data = await getProjectCostDocuments({
      page: page.value,
      page_size: pageSize.value,
      source: filterType.value === 'order' || filterType.value === 'quote' ? filterType.value : 'all',
      keyword: keyword.value.trim() || undefined,
      status: filterType.value === 'quote' ? undefined : (statusFilter.value || undefined),
    })

    if (requestId !== fetchRequestId) return
    const documents: ProjectCostDocumentResponse[] = data.items
    allRows.value = documents.map(document => ({ ...document, _type: document.doc_type }))
    totalCount.value = data.total

    const orderIds = documents.filter(document => document.doc_type === 'order').map(order => order.id)
    if (orderIds.length > 0) {
      costSummaryStatus.value = 'loading'
      try {
        const summary = await getProjectCostSummary(orderIds)
        if (!summary.costs || typeof summary.costs !== 'object') {
          throw new Error('项目成本汇总响应无效')
        }
        if (requestId === fetchRequestId) {
          costMap.value = summary.costs
          costSummaryStatus.value = 'loaded'
        }
      } catch {
        if (requestId === fetchRequestId) {
          costMap.value = {}
          costSummaryStatus.value = 'error'
        }
      }
    } else {
      costSummaryStatus.value = 'loaded'
    }
  } catch {
    if (requestId === fetchRequestId) {
      listLoadError.value = '项目成本列表加载失败，请重试。'
      allRows.value = []
      totalCount.value = 0
      costMap.value = {}
      costSummaryStatus.value = 'loaded'
    }
  } finally {
    if (requestId === fetchRequestId) loading.value = false
  }
}

function handleSearch() {
  page.value = 1
  fetchData()
}

function handleSourceChange() {
  if (filterType.value === 'quote') statusFilter.value = ''
  handleSearch()
}

function handleReset() {
  keyword.value = ''
  filterType.value = 'order'
  statusFilter.value = ''
  page.value = 1
  fetchData()
}

function refreshIfVisible() {
  if (!document.hidden && !loading.value) void fetchData()
}

function handleVisibilityChange() {
  if (!document.hidden) void fetchData()
}

function startAutoRefresh() {
  if (refreshTimer) return
  refreshTimer = setInterval(refreshIfVisible, REFRESH_INTERVAL_MS)
  document.addEventListener('visibilitychange', handleVisibilityChange)
}

function stopAutoRefresh() {
  if (refreshTimer) {
    clearInterval(refreshTimer)
    refreshTimer = null
  }
  document.removeEventListener('visibilitychange', handleVisibilityChange)
}

onMounted(() => {
  void fetchData()
  startAutoRefresh()
})
onActivated(startAutoRefresh)
onDeactivated(stopAutoRefresh)
onUnmounted(stopAutoRefresh)
</script>

<style scoped>
.page { padding: 0; }
.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
.page-header h2 { margin: 0; color: var(--ad-text); }
.filter-card { background: var(--ad-card); border: 1px solid var(--ad-border); color: var(--ad-text); margin-bottom: 16px; }
</style>
