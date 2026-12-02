<template>
  <div class="page">
    <div class="page-header">
      <h2>设计任务</h2>
    </div>

    <div class="search-bar">
      <el-select v-model="filterStatus" placeholder="状态筛选" clearable style="width: 160px" @change="fetchData">
        <el-option label="待分配" value="pending" />
        <el-option label="设计中" value="designing" />
        <el-option label="已确认" value="confirmed" />
        <el-option label="已取消" value="cancelled" />
      </el-select>
      <el-select v-if="canViewOutsourceTask" v-model="filterOutsourced" placeholder="外协筛选" clearable style="width: 120px; margin-left: 8px" @change="fetchData">
        <el-option label="已外协" value="true" />
        <el-option label="未外协" value="false" />
      </el-select>
      <el-button style="margin-left: 12px" @click="fetchData" type="primary">搜索</el-button>
    </div>

    <TaskListBulkActions task-type="design" :selected-tasks="selectedTasks" @updated="fetchData" />

    <el-table ref="tableRef" :data="list" v-loading="loading" stripe style="margin-top: 16px" @selection-change="handleSelectionChange">
        <el-table-column v-if="canChangeStatus" type="selection" width="48" />
        <el-table-column label="创建时间" width="160">
          <template #default="{ row }">{{ formatDate(row.created_at) }}</template>
        </el-table-column>
        <el-table-column prop="customer_name" label="客户" min-width="160" />
        <el-table-column prop="department" label="部门/科室" width="120" />
        <el-table-column prop="project_name" label="项目名称" min-width="200" />
        <el-table-column v-if="authStore.hasPermission('order:view_price')" label="金额" width="120">
          <template #default="{ row }">{{ row.total_amount ? '¥' + row.total_amount.toFixed(2) : '-' }}</template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <StatusTag :status="row.status_view || row.status" size="sm" />
          </template>
        </el-table-column>
        <el-table-column label="进度" width="150">
          <template #default="{ row }">
            <ProgressBar :percentage="row.progress_pct" :tone="row.status_view?.tone" size="sm" aria-label="设计任务进度" />
          </template>
        </el-table-column>
        <el-table-column v-if="canViewOutsourceTask" label="外协" width="80">
          <template #default="{ row }">
            <el-tag v-if="row.is_outsourced" type="warning" size="small">已外协</el-tag>
            <span v-else>-</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="200">
          <template #default="{ row }">
            <el-button text type="primary" @click="$router.push('/design-tasks/' + row.id)">详情</el-button>
          </template>
        </el-table-column>
      </el-table>

    <el-pagination
      v-model:current-page="page"
      v-model:page-size="pageSize"
      :page-sizes="[10, 20, 50, 100]"
      :total="total"
      layout="total, sizes, prev, pager, next"
      style="margin-top: 16px; justify-content: flex-end"
      @change="fetchData"
    />

  </div>
</template>

<script setup lang="ts">
import { formatDate } from '@/utils/datetime'
import { computed, ref, onMounted } from 'vue'
import { getDesignTasks } from '@/api/tasks'
import { DesignTaskResponse } from '@/types/api'
import { ProgressBar, StatusTag } from '@/components/ui'
import TaskListBulkActions from '@/components/tasks/TaskListBulkActions.vue'
import { useAuthStore } from '@/stores/auth'

const authStore = useAuthStore()
const canViewOutsourceTask = computed(() => authStore.hasPermission('outsource_task:read'))
const canChangeStatus = computed(() => authStore.hasPermission('design_task:change_status'))

const loading = ref(false)
const list = ref<DesignTaskResponse[]>([])
const selectedTasks = ref<DesignTaskResponse[]>([])
const tableRef = ref()
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const filterStatus = ref('')
const filterOutsourced = ref('')

function handleSelectionChange(rows: DesignTaskResponse[]) {
  selectedTasks.value = rows
}

async function fetchData() {
  selectedTasks.value = []
  tableRef.value?.clearSelection()
  loading.value = true
  try {
    const data = await getDesignTasks({ page: page.value, page_size: pageSize.value, status: filterStatus.value || undefined, outsourced: canViewOutsourceTask.value && filterOutsourced.value !== '' ? filterOutsourced.value === 'true' : undefined })
    list.value = data.items
    total.value = data.total
  } finally { loading.value = false }
}

onMounted(() => { fetchData() })
</script>

<style scoped>
.page { padding: 0; }
.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
.page-header h2 { margin: 0; color: var(--ad-text); }
.search-bar { display: flex; align-items: center; }
</style>
