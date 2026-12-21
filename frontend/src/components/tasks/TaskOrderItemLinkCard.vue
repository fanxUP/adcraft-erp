<template>
  <el-card shadow="never" class="info-card task-processing-card">
    <template #header>
      <div class="card-header">
        <span>任务处理</span>
        <el-tag v-if="isHistoricalReadOnly" type="info" size="small">
          历史任务（状态只读）
        </el-tag>
        <el-tag v-else-if="linkedItemIds.length" type="success" size="small">
          已关联 {{ linkedItemIds.length }} 条明细
        </el-tag>
        <el-tag v-else type="warning" size="small">待关联明细</el-tag>
      </div>
    </template>

    <section class="task-section order-item-section" aria-labelledby="order-item-section-title">
      <div id="order-item-section-title" class="section-heading">
        <div class="section-heading-main">
          <span>订单明细</span>
          <span class="section-note">{{ canUseStatusBulkActions ? '支持逐条操作，也可勾选明细后批量开始或完成' : '点击每条明细的操作按钮，只改变当前明细' }}</span>
        </div>
        <div class="section-heading-actions">
          <el-button v-if="canViewOutsourceTask" text type="primary" size="small" @click="goToOutsourceList">外协任务管理</el-button>
          <el-button
            text
            size="small"
            :loading="loadingItems || loadingOutsource"
            :disabled="changing || outsourceSaving"
            @click="refreshAll"
          >
            刷新状态
          </el-button>
        </div>
      </div>

      <el-alert v-if="canViewOutsourceTask && outsourceError" type="error" :closable="false" show-icon class="outsource-alert">
        <template #title>外协分配加载失败，暂时不能发送外协</template>
        {{ outsourceError }}
        <el-button text type="primary" size="small" :loading="loadingOutsource" @click="loadOutsourceSummary">重试外协加载</el-button>
      </el-alert>
      <el-alert v-if="canViewOutsourceTask && outsourceSummary && outsourceSummary.order_level_task_count > 0" type="warning" :closable="false" show-icon class="outsource-alert">
        <template #title>本任务有 {{ outsourceSummary.order_level_task_count }} 条历史整单外协，未分摊到明细</template>
        <span v-if="canViewOutsourceCost">计划成本 {{ formatMoney(outsourceSummary.order_level_planned_amount) }}。</span>
        <el-button text type="primary" size="small" @click="openOutsourceRecords(null)">查看本任务外协记录</el-button>
      </el-alert>

      <div class="item-filter-toolbar">
        <el-input v-model="keyword" clearable placeholder="搜索项目、分项、工艺、规格或执行人" aria-label="搜索订单明细" class="item-search" />
        <el-select v-model="itemScope" aria-label="明细范围" class="item-filter-select">
          <el-option label="全部订单明细" value="all" />
          <el-option label="本任务明细" value="linked" />
        </el-select>
        <el-select v-model="itemFilter" aria-label="明细状态" class="item-filter-select">
          <el-option label="全部状态" value="all" />
          <el-option label="待处理" value="pending" />
          <el-option label="进行中" value="in_progress" />
          <el-option label="已完成" value="completed" />
          <el-option label="我的明细" value="mine" />
        </el-select>
      </div>
      <div v-if="canUseStatusBulkActions" class="item-bulk-status-toolbar" data-ai-target="task-item-bulk-status" aria-label="订单明细批量状态操作">
        <div class="item-bulk-status-toolbar-main">
          <strong>批量变更状态</strong>
          <span>仅处理勾选的本任务已关联、未完成明细；单次最多 100 条</span>
        </div>
        <div class="item-bulk-status-toolbar-actions">
          <span>{{ selectedStatusItemIds.length ? `已选 ${selectedStatusItemIds.length} 条` : '请勾选订单明细' }}</span>
          <el-button
            :loading="bulkPreviewAction === 'start'"
            :disabled="!selectedStatusItemIds.length || selectedStatusItemIds.length > 100 || taskBulkBusy || changing || reassigning || outsourceSaving || Boolean(actionLoadingId)"
            @click="prepareStatusBulkAction('start')"
          >
            批量开始
          </el-button>
          <el-button
            type="success"
            plain
            :loading="bulkPreviewAction === 'complete'"
            :disabled="!selectedStatusItemIds.length || selectedStatusItemIds.length > 100 || taskBulkBusy || changing || reassigning || outsourceSaving || Boolean(actionLoadingId)"
            @click="prepareStatusBulkAction('complete')"
          >
            批量完成
          </el-button>
        </div>
      </div>
      <div v-if="items.length" class="selection-context-note">
        <span>显示 {{ filteredItems.length }} / {{ items.length }} 条明细</span>
        <el-button v-if="keyword || itemFilter !== 'all' || itemScope !== 'all'" text size="small" @click="resetFilters">清除筛选</el-button>
      </div>

      <div v-if="canManageTaskItems && selectedItemIds.length" class="item-assignee-toolbar" data-ai-target="task-item-assignee">
        <div class="item-assignee-toolbar-main">
          <span class="item-assignee-toolbar-label">明细改派</span>
          <el-select
            v-model="assigneeTargetUserId"
            class="item-assignee-select"
            clearable
            filterable
            :loading="assigneeOptionsLoading"
            :disabled="changing || reassigning || outsourceSaving"
            placeholder="选择新的执行人"
          >
            <el-option
              v-for="option in assigneeOptions"
              :key="option.user_id"
              :label="`${option.name}（${option.employee_no}）`"
              :value="option.user_id"
            />
          </el-select>
          <span class="item-assignee-toolbar-note">只对勾选的已关联、未完成明细生效</span>
        </div>
        <div class="item-assignee-toolbar-actions">
          <el-button
            type="primary"
            plain
            :loading="reassigning"
            :disabled="changing || reassigning || outsourceSaving || !reassignableSelectedItemIds.length || !assigneeTargetUserId"
            @click="reassignSelectedItems(false)"
          >
            改派已选明细
          </el-button>
          <el-button
            :loading="reassigning"
            :disabled="changing || reassigning || outsourceSaving || !reassignableSelectedItemIds.length"
            @click="reassignSelectedItems(true)"
          >
            释放执行人
          </el-button>
        </div>
      </div>

      <div v-if="selectionEnabled && items.length" class="selection-context-note">
        <span>{{ selectionHint }}</span>
        <span v-if="selectedItemIds.length">已选 {{ selectedItemIds.length }} 条</span>
      </div>

      <div v-loading="loadingItems" class="link-panel">
        <div v-if="sections.length" class="item-sections">
          <section v-for="section in sections" :key="section.key" class="item-section" :aria-label="section.name">
              <div class="item-section-title">
                <strong>{{ section.name }}</strong>
                <span>共 {{ section.items.length }} 项 · 已完成 {{ section.completed }} 项</span>
              </div>
        <div
          class="item-table"
          :class="{
            'has-selection-column': selectionEnabled,
            'has-price-columns': amountColumnVisible,
            'has-outsource-column': canViewOutsourceTask,
          }"
          role="table"
          aria-label="订单明细逐条操作列表"
        >
          <div class="item-table-header" role="row">
            <span v-if="selectionEnabled" class="item-table-cell item-table-select" role="columnheader">
              选择
            </span>
            <span class="item-table-cell" role="columnheader">项目内容</span>
            <span class="item-table-cell" role="columnheader">规格</span>
            <span class="item-table-cell item-table-number" role="columnheader">数量</span>
            <span class="item-table-cell" role="columnheader">执行状态</span>
            <span class="item-table-cell" role="columnheader">执行人</span>
            <span class="item-table-cell" role="columnheader">本任务进度</span>
            <span v-if="canViewOutsourceTask" class="item-table-cell" role="columnheader">本任务外协分配</span>
            <span v-if="amountColumnVisible" class="item-table-cell item-table-number" role="columnheader">金额</span>
            <span class="item-table-cell item-table-actions-header" role="columnheader">操作</span>
          </div>

          <div
            v-for="item in section.items"
            :key="item.id"
            class="item-table-row"
            :class="{
              'is-selected': selectedItemIds.includes(item.id),
              'is-disabled': rowDisabled(item),
            }"
            role="row"
          >
            <span v-if="selectionEnabled" class="item-table-cell item-table-select" data-label="选择" role="cell">
              <input
                v-model="selectedItemIds"
                class="item-table-checkbox"
                type="checkbox"
                :value="item.id"
                :disabled="changing || reassigning || outsourceSaving || taskBulkBusy || !canSelect(item)"
                :aria-label="`选择订单明细 ${item.item_name}，${selectionHint}`"
                @click.stop
              />
            </span>
            <span class="item-table-cell item-table-name" data-label="项目内容" role="cell">
              <strong>{{ item.item_name }}</strong>
              <el-button v-if="canIssue && item.is_linked && item.can_select && item.stage === 'in_production'"
                size="small" plain type="primary" :disabled="changing || item.outsource_blocked || reviewRequired"
                @click.stop="issueItem = item">领料</el-button>
              <small class="item-table-product">{{ item.material_process || '—' }}</small>
            </span>
            <span class="item-table-cell item-table-spec" data-label="规格" role="cell">
              {{ itemSpec(item) || '—' }}
            </span>
            <span class="item-table-cell item-table-number" data-label="数量" role="cell">
              {{ item.quantity }}{{ item.unit ? ` ${item.unit}` : '' }}
              <small v-if="item.planned_quantity != null" style="display: block">本任务 {{ item.planned_quantity }} / 已完成 {{ item.completed_quantity ?? '待核实' }}</small>
            </span>
            <span class="item-table-cell item-table-state" data-label="执行状态" role="cell">
              <small>当前阶段</small>
              <StatusTag :status="item.stage_view || item.stage" :label="item.stage_label" size="sm" />
              <small>本任务状态</small>
              <StatusTag
                v-if="item.is_linked && (item.task_status_view || item.task_status_label)"
                :status="item.task_status_view || item.task_status"
                :label="item.task_status_label"
                size="sm"
              />
              <span v-else class="item-table-placeholder">{{ item.is_linked ? '—' : '未关联' }}</span>
            </span>
            <span class="item-table-cell item-table-assignee" data-label="执行人" role="cell">
              <span v-if="item.is_linked && item.assignee_name" class="item-assignee-name">
                {{ item.assignee_name }}
              </span>
              <span v-else-if="item.is_linked" class="item-assignee-placeholder">
                {{ itemAssigneeLabel(item) }}
              </span>
              <span v-else class="item-table-placeholder">—</span>
            </span>
            <div class="item-table-cell item-table-progress" data-label="本任务进度" role="cell">
              <ProgressBar v-if="item.is_linked && item.task_progress_pct != null"
                :percentage="item.task_progress_pct" :tone="item.task_status_view?.tone" size="sm"
                :aria-label="`${item.item_name}本任务进度`" />
              <span v-else class="item-table-placeholder">{{ item.is_linked ? '进度待核实' : '未关联' }}</span>
            </div>
            <span v-if="canViewOutsourceTask" class="item-table-cell item-table-outsourcing" data-label="本任务外协分配" role="cell">
              <span v-if="loadingOutsource" class="item-table-placeholder">加载中…</span>
              <span v-else-if="outsourceError" class="error-tip">外协加载失败</span>
              <template v-else-if="summaryFor(item)">
                <span>{{ summaryFor(item)!.status }} · {{ summaryFor(item)!.active_task_count }} 条</span>
                <small>已分配 {{ quantityText(summaryFor(item)!.allocated_quantity) }} {{ item.unit || '' }}</small>
                <small>剩余可分配 {{ quantityText(summaryFor(item)!.remaining_quantity) }} {{ item.unit || '' }}</small>
              </template>
              <span v-else class="item-table-placeholder">暂无分配信息</span>
              <small v-if="item.outsource_blocked" class="item-action-reason">同阶段有未完成外协，完成或退回前需处理</small>
            </span>
            <span v-if="amountColumnVisible" class="item-table-cell item-table-number item-table-amount" data-label="金额" role="cell">
              <template v-if="priceColumnsVisible">
                <small>销售单价 {{ formatMoney(item.unit_price) }}</small>
                <span>销售小计 {{ formatMoney(item.subtotal_amount) }}</span>
              </template>
              <small v-if="canViewOutsourceCost">外协计划 {{ !loadingOutsource && !outsourceError && summaryFor(item) ? formatMoney(summaryFor(item)!.planned_amount) : '—' }}</small>
            </span>
            <span class="item-table-cell item-table-actions" data-label="操作" role="cell">
              <el-button
                v-if="primaryAction(item)"
                :type="primaryAction(item)?.kind === 'primary' ? 'primary' : 'warning'"
                size="small"
                :plain="primaryAction(item)?.kind !== 'primary'"
                :loading="actionLoadingId === item.id"
                :disabled="changing || reassigning || outsourceSaving || actionLoadingId === item.id || !primaryAction(item)?.allowed"
                @click.stop="handleItemAction(item, primaryAction(item)!)"
              >
                {{ primaryAction(item)?.label }}
              </el-button>
              <el-button
                v-for="action in secondaryActions(item)"
                :key="`${item.id}-${action.key}-${action.to_status}`"
                text
                type="warning"
                size="small"
                :disabled="changing || reassigning || outsourceSaving || actionLoadingId === item.id || !action.allowed"
                @click.stop="handleItemAction(item, action)"
              >
                {{ action.label }}
              </el-button>
              <template v-if="canViewOutsourceTask">
                <el-button v-if="canCreateOutsourceTask" text type="danger" size="small"
                  :disabled="changing || reassigning || outsourceSaving || loadingOutsource || Boolean(outsourceError) || !summaryFor(item)?.can_send || !canViewOutsourceVendor"
                  :aria-label="`${summaryFor(item)?.active_task_count ? '追加' : '发送'}${item.item_name}外协`"
                  @click="openOutsourceSend(item)">
                  {{ summaryFor(item)?.active_task_count ? '追加外协' : '发送外协' }}
                </el-button>
                <el-button text type="primary" size="small" :aria-label="`查看${item.item_name}的外协`" @click="openOutsourceRecords(item)">查看外协</el-button>
                <small v-if="canCreateOutsourceTask && !canViewOutsourceVendor" class="item-action-reason">无供应商查看权限，暂不能发送</small>
                <small v-else-if="summaryFor(item)?.block_reason" class="item-action-reason">{{ summaryFor(item)!.block_reason }}</small>
              </template>
              <span v-if="disabledReason(item)" class="item-action-reason">
                {{ disabledReason(item) }}
              </span>
            </span>
          </div>
        </div>
          </section>
        </div>
        <el-empty v-if="items.length && !sections.length && !loadingItems" description="没有符合筛选条件的明细" :image-size="48" />

        <div v-if="loadError" class="link-tip error-tip">订单明细加载失败，请刷新后重试。</div>
        <div v-else-if="!loadingItems && !items.length" class="link-tip">
          当前订单没有可关联的有效明细。
        </div>

        <div v-if="canBackfillHistoricalItems" class="link-actions">
          <el-button
            type="primary"
            plain
            :loading="linking"
            :disabled="!selectedItemIds.length || !items.length || changing || outsourceSaving"
            @click="handleAddHistoricalItems"
          >
            {{ selectedItemIds.length ? `添加 ${selectedItemIds.length} 条到本任务` : '添加到本任务' }}
          </el-button>
          <span class="link-context-note">仅用于补录历史明细，不会改变任务状态。</span>
        </div>
      </div>
      <div v-if="canViewOutsourceCost && !loadingOutsource && !outsourceError && outsourceSummary" class="outsource-total-note">
        本任务明细外协计划成本 {{ formatMoney(outsourcePlannedAmount) }}，已确认成本 {{ formatMoney(outsourceRecognizedCost) }}；历史整单外协另计。
      </div>
    </section>
  </el-card>

  <TaskCompletionAttachmentDialog
    v-model="completionDialogVisible"
    :task-type="props.taskType"
    :item-label="completionItem ? itemLabel(completionItem) : ''"
    :loading="props.changing"
    @submit="handleCompletionSubmit"
  />
  <TaskBulkActionDialog
    v-if="bulkDialogVisible"
    v-model="bulkDialogVisible"
    :task-type="props.taskType"
    :action="bulkAction"
    :groups="bulkPreviewGroups"
    :preview-loading="bulkPreviewLoading"
    :submitting="bulkSubmitting"
    @confirm="confirmStatusBulkAction"
  />
  <TaskOutsourceDialogs v-if="canViewOutsourceTask"
    :key="`${taskType}:${taskId}:${orderId}`"
    :task-type="taskType" :task-id="taskId" :order-id="orderId" :project-name="projectName"
    :send-item="outsourceSendItem" :records-target="outsourceRecordsTarget"
    :busy="changing || reassigning || Boolean(actionLoadingId)" :refresh-key="refreshKey"
    @close-send="outsourceSendItem = null" @close-records="outsourceRecordsTarget = null"
    @saving="outsourceSaving = $event" @changed="handleOutsourceChanged"
  />
  <ProductionIssueDialog v-if="issueItem && canIssue" :key="taskId + issueItem.id"
    :task-id="taskId" :item-id="issueItem.id" :item-name="issueItem.item_name" @close="issueItem = null" />
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent, onBeforeUnmount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  getTaskAssigneeOptions,
  getTaskOrderItemOptions,
  linkHistoricalDesignTaskItems,
  linkHistoricalInstallationTaskItems,
  linkHistoricalProductionTaskItems,
  performTaskBulkAction,
  previewTaskBulkAction,
  reassignDesignTaskItems,
  reassignInstallationTaskItems,
  reassignProductionTaskItems,
} from '@/api/tasks'
import type { TaskAssigneeOption, TaskItemAction, TaskOrderItemOption, TaskType } from '@/types/api'
import type { TaskBulkActionGroupPreview, TaskBulkActionSelection } from '@/api/tasks'
import type { OutsourceOrderItemSummary, OutsourceOrderItemSummaryResponse } from '@/types/api'
import { getOutsourceOrderItemsSummary } from '@/api/outsource'
import { formatApiError } from '@/api/requestContract'
import { StatusTag } from '@/components/ui'
import ProgressBar from '@/components/ui/ProgressBar.vue'
import ProductionIssueDialog from './ProductionIssueDialog.vue'
import TaskCompletionAttachmentDialog from '@/components/tasks/TaskCompletionAttachmentDialog.vue'
import TaskOutsourceDialogs from '@/components/outsource/TaskOutsourceDialogs.vue'
import { useAuthStore } from '@/stores/auth'
import { getTaskItemActions, isTaskOrderItemSelectable } from '@/utils/taskItemActions'
import { formatMoney } from '@/utils/format'
import { buildTaskItemSections, filterTaskItems } from '@/utils/taskDetailPresentation'
import type { TaskItemFilter, TaskItemScope } from '@/utils/taskDetailPresentation'

const TaskBulkActionDialog = defineAsyncComponent(() => import('@/components/tasks/TaskBulkActionDialog.vue'))
const authStore = useAuthStore()
const router = useRouter()

const props = withDefaults(defineProps<{
  taskType: TaskType
  taskId: string
  orderId: string
  projectName?: string
  currentItemId?: string | null
  currentItemIds?: string[] | null
  reviewRequired?: boolean
  currentStatus: string
  workflow: Record<string, string[]>
  refreshKey?: string | number | null
  completionSuccessKey?: number
  changing: boolean
}>(), {
  currentItemId: null,
  currentItemIds: () => [],
  refreshKey: null,
  completionSuccessKey: 0,
  projectName: '',
})

const emit = defineEmits<{
  linked: []
  change: [status: string, orderItemIds: string[], reason?: string]
  rollback: [targetStage: 'design' | 'production', orderItemIds: string[], reason?: string]
  complete: [orderItemId: string, files: File[], skipped: boolean]
  statusBulkUpdated: []
  outsourceChanged: []
}>()

const items = ref<TaskOrderItemOption[]>([])
const issueItem = ref<TaskOrderItemOption | null>(null)
const canIssue = computed(() => props.taskType === 'production'
  && ['pending', 'in_progress', 'rework'].includes(props.currentStatus)
  && authStore.canAll(['production_task:read', 'production_task:change_status', 'inventory:read', 'inventory:stock_out']))
watch(() => props.taskId, () => { issueItem.value = null })
const selectedItemIds = ref<string[]>([])
const loadingItems = ref(false)
let itemsRequestVersion = 0
const linking = ref(false)
const loadError = ref(false)
const assigneeOptions = ref<TaskAssigneeOption[]>([])
const assigneeOptionsLoading = ref(false)
const assigneeTargetUserId = ref<string | null>(null)
const reassigning = ref(false)
const bulkDialogVisible = ref(false)
const bulkPreviewLoading = ref(false)
const bulkSubmitting = ref(false)
const bulkPreviewAction = ref<'start' | 'complete' | null>(null)
const bulkAction = ref<'start' | 'complete'>('start')
const bulkPreviewGroups = ref<TaskBulkActionGroupPreview[]>([])
const actionLoadingId = ref<string | null>(null)
const completionDialogVisible = ref(false)
const completionItem = ref<TaskOrderItemOption | null>(null)
const outsourceSummary = ref<OutsourceOrderItemSummaryResponse | null>(null)
const loadingOutsource = ref(false)
const outsourceError = ref('')
const outsourceSendItem = ref<OutsourceOrderItemSummary | null>(null)
const outsourceRecordsTarget = ref<{ id?: string; name: string; blocked: boolean } | null>(null)
const outsourceSaving = ref(false)
let outsourceRequestVersion = 0
const outsourceByItem = computed(() => new Map(outsourceSummary.value?.items.map(item => [item.id, item]) || []))
function sumOutsourceAmount(field: 'planned_amount' | 'recognized_cost') {
  if (!outsourceSummary.value) return undefined
  const amounts = outsourceSummary.value.items.map(item => item[field])
  if (amounts.some(amount => amount == null || !Number.isFinite(Number(amount)))) return undefined
  return amounts.reduce((total, amount) => total + Number(amount), 0)
}
const outsourcePlannedAmount = computed(() => sumOutsourceAmount('planned_amount'))
const outsourceRecognizedCost = computed(() => sumOutsourceAmount('recognized_cost'))

const keyword = ref('')
const itemScope = ref<TaskItemScope>('all')
const itemFilter = ref<TaskItemFilter>('all')
const priceColumnsVisible = computed(() => canViewItemPrice.value)
const amountColumnVisible = computed(() => priceColumnsVisible.value || canViewOutsourceCost.value)
const filteredItems = computed(() => filterTaskItems(items.value, itemScope.value, itemFilter.value, keyword.value, authStore.user?.id))
const sections = computed(() => buildTaskItemSections(filteredItems.value))

function resetFilters() {
  keyword.value = ''
  itemScope.value = 'all'
  itemFilter.value = 'all'
}
watch([keyword, itemScope, itemFilter], () => {
  // Hidden selections must never be silently included in a later reassignment.
  const visibleIds = new Set(filteredItems.value.map(item => item.id))
  selectedItemIds.value = selectedItemIds.value.filter(id => visibleIds.has(id))
})

const terminalStatuses: Record<TaskType, string[]> = {
  design: ['confirmed', 'cancelled', 'rolled_back'],
  production: ['completed', 'cancelled', 'rolled_back'],
  installation: ['completed', 'cancelled', 'rolled_back'],
}
const historicalBackfillStatuses: Record<TaskType, string[]> = {
  design: ['confirmed', 'completed', 'rolled_back'],
  production: ['completed', 'rolled_back'],
  installation: ['completed', 'rolled_back'],
}

const canViewItemPrice = computed(() => authStore.hasPermission('order_item:view_price'))
const canViewOutsourceTask = computed(() => authStore.hasPermission('outsource_center:read') && authStore.hasPermission('outsource_task:read'))
const canCreateOutsourceTask = computed(() => canViewOutsourceTask.value && authStore.hasPermission('outsource_task:create'))
const canViewOutsourceVendor = computed(() => authStore.hasPermission('outsource_vendor:read'))
const canViewOutsourceCost = computed(() => canViewOutsourceTask.value && authStore.hasPermission('finance:view_cost'))
const canManageTaskItems = computed(() => authStore.hasPermission(`${props.taskType}_task:assign`))
const canChangeTaskStatus = computed(() => authStore.hasPermission(`${props.taskType}_task:change_status`))
const linkedItemIds = computed(() => {
  if (props.currentItemIds?.length) return props.currentItemIds
  return props.currentItemId ? [props.currentItemId] : []
})
const isHistoricalReadOnly = computed(() => {
  if (linkedItemIds.value.length) return false
  return terminalStatuses[props.taskType]?.includes(props.currentStatus) ?? false
})
const canBackfillHistoricalItems = computed(() => (
  isHistoricalReadOnly.value
  && historicalBackfillStatuses[props.taskType]?.includes(props.currentStatus)
  && authStore.hasPermission(`${props.taskType}_task:update`)
))
const canUseStatusBulkActions = computed(() => canChangeTaskStatus.value && !isHistoricalReadOnly.value)
const selectionEnabled = computed(() => canManageTaskItems.value || canBackfillHistoricalItems.value || canUseStatusBulkActions.value)
const taskBulkBusy = computed(() => bulkPreviewLoading.value || bulkSubmitting.value)
const selectedStatusItemIds = computed(() => items.value
  .filter(item => (
    selectedItemIds.value.includes(item.id)
    && item.is_linked
    && !['completed', 'confirmed', 'cancelled', 'rolled_back'].includes(item.task_status || '')
  ))
  .map(item => item.id))
const selectionHint = computed(() => {
  if (canBackfillHistoricalItems.value) return '勾选用于补录历史明细关联，不会改变任务状态。'
  if (canUseStatusBulkActions.value && canManageTaskItems.value) return '勾选本任务已关联、未完成明细，可批量变更状态或改派执行人。'
  if (canUseStatusBulkActions.value) return '勾选本任务已关联、未完成明细，可批量开始或完成。'
  return '勾选仅用于批量改派；批量变更状态需要任务状态变更权限。'
})

function summaryFor(item: TaskOrderItemOption) {
  return outsourceByItem.value.get(item.id)
}
function quantityText(value: number) {
  return Number(value).toLocaleString('zh-CN', { maximumFractionDigits: 3 })
}
async function loadOutsourceSummary() {
  const version = ++outsourceRequestVersion
  outsourceSummary.value = null
  outsourceError.value = ''
  loadingOutsource.value = false
  if (!canViewOutsourceTask.value || !props.orderId) return
  loadingOutsource.value = true
  try {
    const data = await getOutsourceOrderItemsSummary(props.orderId, {
      task_type: props.taskType, source_task_type: props.taskType, source_task_id: props.taskId,
    })
    if (version === outsourceRequestVersion) outsourceSummary.value = data
  } catch (cause) {
    if (version === outsourceRequestVersion) outsourceError.value = formatApiError(cause, '请重试外协加载')
  } finally {
    if (version === outsourceRequestVersion) loadingOutsource.value = false
  }
}
async function refreshAll() {
  await Promise.allSettled([loadItems(), loadOutsourceSummary()])
}
function goToOutsourceList() {
  void router.push({ path: '/outsource/tasks', query: {
    order_id: props.orderId, task_type: props.taskType, source_task_type: props.taskType, source_task_id: props.taskId,
  } })
}
function openOutsourceSend(item: TaskOrderItemOption) {
  const summary = summaryFor(item)
  if (!canCreateOutsourceTask.value || !canViewOutsourceVendor.value || loadingOutsource.value || outsourceError.value
    || !summary?.can_send || props.changing || reassigning.value || outsourceSaving.value || actionLoadingId.value) return
  outsourceSendItem.value = summary
}
function openOutsourceRecords(item: TaskOrderItemOption | null) {
  outsourceRecordsTarget.value = { id: item?.id, name: item?.item_name || '本任务全部外协（含历史整单）', blocked: Boolean(item?.outsource_blocked) }
}
function handleOutsourceChanged() {
  // Refresh capabilities immediately, then ask the page to refresh its overview, attachments and activity.
  void refreshAll()
  emit('outsourceChanged')
}

function itemLabel(item: TaskOrderItemOption) {
  return item.material_process
    ? `${item.item_name} · ${item.material_process}`
    : item.item_name
}

function itemSpec(item: TaskOrderItemOption) {
  if (item.specification) return item.specification

  return [
    item.length != null ? `${item.length}${item.length_unit || ''}` : '',
    item.width != null ? `${item.width}${item.width_unit || ''}` : '',
    item.height != null ? `${item.height}${item.height_unit || ''}` : '',
  ].filter(Boolean).join(' × ')
}

function itemAssigneeLabel(item: TaskOrderItemOption) {
  if (item.assignee_name) return item.assignee_name
  if (item.assignee_state === 'historical_unknown') return '历史未记录'
  if (item.assignee_state === 'terminal') return '已完成（未记录）'
  if (item.assignee_state === 'rolled_back') return '已退回上一阶段'
  return '待领取'
}

function canSelect(item: TaskOrderItemOption) {
  if (!isTaskOrderItemSelectable(item)) return false
  if (canBackfillHistoricalItems.value) return true
  if (canUseStatusBulkActions.value) {
    return item.is_linked && !['completed', 'confirmed', 'cancelled', 'rolled_back'].includes(item.task_status || '')
  }
  return true
}

function itemActions(item: TaskOrderItemOption) {
  return getTaskItemActions(props.taskType, item, props.workflow)
}

function primaryAction(item: TaskOrderItemOption): TaskItemAction | undefined {
  const actions = itemActions(item)
  return actions.find(action => action.kind === 'primary') || actions[0]
}

function secondaryActions(item: TaskOrderItemOption) {
  const actions = itemActions(item)
  const primary = actions.find(action => action.kind === 'primary') || actions[0]
  return actions.filter(action => action !== primary)
}

function disabledReason(item: TaskOrderItemOption) {
  const actions = itemActions(item)
  const actionReason = actions.find(action => !action.allowed)?.disabled_reason
  if (actions.some(action => action.allowed)) return actionReason || ''
  return actionReason || item.capabilities?.select?.disabled_reason || item.disabled_reason || ''
}

function rowDisabled(item: TaskOrderItemOption) {
  return !canSelect(item) && !itemActions(item).some(action => action.allowed)
}

function currentItemStatusLabel(item: TaskOrderItemOption) {
  if (!item.is_linked) return '未关联'
  return item.task_status_label || item.task_status || '待分配'
}

async function handleItemAction(item: TaskOrderItemOption, action: TaskItemAction) {
  if (!action.allowed) {
    ElMessage.info(action.disabled_reason || '当前账号不能操作该明细')
    return
  }
  if (actionLoadingId.value || props.changing || reassigning.value || outsourceSaving.value) return
  if (action.to_status === 'confirmed' || action.to_status === 'completed') {
    completionItem.value = item
    completionDialogVisible.value = true
    actionLoadingId.value = item.id
    return
  }

  let reason = ''
  if (action.to_status === 'cancelled') {
    ElMessage.info('设计、制作、安装明细不能取消，请使用退回上一阶段操作')
    return
  }
  try {
    if (action.operation === 'rollback') {
      const targetLabel = action.target_stage === 'design' ? '设计' : '制作'
      const actionTitle = action.label || `退回${targetLabel}`
      const result = await ElMessageBox.prompt(
        `确认将“${itemLabel(item)}”${actionTitle}吗？本次只影响这条订单明细，其他明细不受影响。可填写原因（可选）`,
        actionTitle,
        {
          confirmButtonText: '确认退回',
          cancelButtonText: '返回',
          inputPlaceholder: '例如：尺寸需要重新确认',
        },
      )
      reason = result.value?.trim() || ''
    } else {
      await ElMessageBox.confirm(
        `确认将“${itemLabel(item)}”从“${currentItemStatusLabel(item)}”变更为“${action.label}”吗？`,
        '变更明细状态',
        {
          confirmButtonText: '确认操作',
          cancelButtonText: '取消',
          type: action.kind === 'primary' ? 'warning' : 'info',
        },
      )
    }
  } catch {
    return
  }

  actionLoadingId.value = item.id
  if (action.operation === 'rollback') {
    const targetStage = action.target_stage
    if (targetStage !== 'design' && targetStage !== 'production') {
      actionLoadingId.value = null
      ElMessage.error('回退目标阶段无效，请刷新页面后重试')
      return
    }
    emit('rollback', targetStage, [item.id], reason)
    return
  }
  emit('change', action.to_status, [item.id], reason)
}

function handleCompletionSubmit(files: File[], skipped: boolean) {
  if (!completionItem.value) return
  emit('complete', completionItem.value.id, files, skipped)
}

async function loadItems() {
  const version = ++itemsRequestVersion
  if (!props.orderId) {
    selectedItemIds.value = []
    return
  }
  selectedItemIds.value = []
  loadingItems.value = true
  loadError.value = false
  try {
    const data = await getTaskOrderItemOptions(props.taskType, props.taskId)
    if (version !== itemsRequestVersion) return
    items.value = data
  } catch {
    if (version === itemsRequestVersion) { items.value = []; loadError.value = true }
  } finally {
    if (version === itemsRequestVersion) loadingItems.value = false
  }
}

async function loadAssigneeOptions() {
  assigneeOptionsLoading.value = true
  try {
    assigneeOptions.value = await getTaskAssigneeOptions(props.taskType)
  } catch {
    assigneeOptions.value = []
  } finally {
    assigneeOptionsLoading.value = false
  }
}

async function linkHistoricalTaskItems(itemIds: string[]) {
  const payload = { order_item_ids: itemIds }
  if (props.taskType === 'design') return linkHistoricalDesignTaskItems(props.taskId, payload)
  if (props.taskType === 'production') return linkHistoricalProductionTaskItems(props.taskId, payload)
  return linkHistoricalInstallationTaskItems(props.taskId, payload)
}

async function handleAddHistoricalItems() {
  const selected = items.value.filter(item => selectedItemIds.value.includes(item.id))
  if (!selected.length) return
  const selectedLabel = selected.map(itemLabel).join('、')

  try {
    await ElMessageBox.confirm(
      `确认将以下 ${selected.length} 条明细添加到本历史任务：${selectedLabel}？添加后会纳入这些明细的进度统计，但不会改变任务状态。`,
      '补录任务明细',
      { confirmButtonText: '添加到本任务', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    return
  }

  linking.value = true
  try {
    await linkHistoricalTaskItems(selected.map(item => item.id))
    ElMessage.success(`已添加 ${selected.length} 条明细到本任务`)
    emit('linked')
  } catch {
    // API error message is handled by the shared request interceptor.
  } finally {
    linking.value = false
  }
}

async function prepareStatusBulkAction(action: 'start' | 'complete') {
  if (!canUseStatusBulkActions.value || !selectedStatusItemIds.value.length || taskBulkBusy.value) return
  if (selectedStatusItemIds.value.length > 100) {
    ElMessage.warning('单次最多处理 100 条订单明细，请减少勾选后重试')
    return
  }
  if (props.changing || reassigning.value || outsourceSaving.value || actionLoadingId.value) return

  bulkAction.value = action
  bulkPreviewAction.value = action
  bulkPreviewLoading.value = true
  try {
    const selection: TaskBulkActionSelection = {
      task_type: props.taskType,
      action,
      entries: [{ task_id: props.taskId, order_item_ids: [...selectedStatusItemIds.value] }],
    }
    const preview = await previewTaskBulkAction(selection)
    bulkPreviewGroups.value = preview.groups
    bulkDialogVisible.value = true
  } catch (cause) {
    ElMessage.error(formatApiError(cause, '批量预览失败，请刷新任务明细后重试'))
  } finally {
    bulkPreviewLoading.value = false
    bulkPreviewAction.value = null
  }
}

async function confirmStatusBulkAction(
  files: File[],
  skipMaterials: boolean,
  reason: string,
  selectedItems: Array<{ task_id: string; order_item_id: string }>,
) {
  const taskId = props.taskId
  const eligibleIds = new Set(bulkPreviewGroups.value.flatMap(group => group.eligible.map(item => item.order_item_id)))
  const orderItemIds = [...new Set(selectedItems
    .filter(item => item.task_id === taskId && eligibleIds.has(item.order_item_id))
    .map(item => item.order_item_id))]
  if (!orderItemIds.length) return
  if (orderItemIds.length > 100) {
    ElMessage.warning('单次最多处理 100 条订单明细，请减少勾选后重试')
    return
  }

  const selection: TaskBulkActionSelection = {
    task_type: props.taskType,
    action: bulkAction.value,
    entries: [{ task_id: taskId, order_item_ids: orderItemIds }],
  }
  bulkSubmitting.value = true
  try {
    const result = await performTaskBulkAction(selection, files, skipMaterials, reason)
    const blockedCount = bulkPreviewGroups.value.reduce((count, group) => count + group.blocked.length, 0)
    const previewEligibleCount = bulkPreviewGroups.value.reduce((count, group) => count + group.eligible.length, 0)
    const unselectedCount = previewEligibleCount - orderItemIds.length
    const unchanged = [
      unselectedCount ? `${unselectedCount} 条未勾选可操作明细未变更` : '',
      blockedCount ? `${blockedCount} 条已完成或受限明细未处理` : '',
    ].filter(Boolean).join('；')
    ElMessage.success(`已${bulkAction.value === 'start' ? '开始' : '完成'} ${result.affected_item_count} 条勾选明细${unchanged ? `；${unchanged}` : ''}`)
    bulkDialogVisible.value = false
    selectedItemIds.value = []
    emit('statusBulkUpdated')
    void import('@/stores/aiAssistantStore')
      .then(({ useAiAssistantStore }) => useAiAssistantStore().notifyBusinessMutation())
      .catch(() => undefined)
  } catch (cause) {
    ElMessage.error(formatApiError(cause, '批量操作未完成，状态可能已变化；明细将刷新，请重新选择'))
    bulkDialogVisible.value = false
    selectedItemIds.value = []
    emit('statusBulkUpdated')
  } finally {
    bulkSubmitting.value = false
  }
}

const reassignableSelectedItemIds = computed(() => items.value
  .filter(item => (
    selectedItemIds.value.includes(item.id)
    && item.is_linked
    && item.assignee_state !== 'terminal'
  ))
  .map(item => item.id))

async function reassignSelectedItems(release: boolean) {
  const selected = selectedItemIds.value
  const reassignable = reassignableSelectedItemIds.value
  if (!selected.length) {
    ElMessage.warning('请先勾选要改派的已关联订单明细')
    return
  }
  if (selected.length !== reassignable.length) {
    ElMessage.warning('明细改派只能选择当前任务中已关联且未完成的明细')
    return
  }
  if (!release && !assigneeTargetUserId.value) {
    ElMessage.warning('请先选择新的执行人')
    return
  }

  const targetName = release
    ? '待领取'
    : assigneeOptions.value.find(option => option.user_id === assigneeTargetUserId.value)?.name || '所选员工'
  try {
    await ElMessageBox.confirm(
      `确认将 ${reassignable.length} 条明细的执行人改为“${targetName}”吗？`,
      '明细执行人改派',
      { confirmButtonText: '确认改派', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    return
  }

  reassigning.value = true
  try {
    const payload = {
      order_item_ids: reassignable,
      assignee_user_id: release ? null : assigneeTargetUserId.value,
    }
    if (props.taskType === 'design') {
      await reassignDesignTaskItems(props.taskId, payload)
    } else if (props.taskType === 'production') {
      await reassignProductionTaskItems(props.taskId, payload)
    } else {
      await reassignInstallationTaskItems(props.taskId, payload)
    }
    ElMessage.success(release ? '已释放明细执行人' : '已完成明细改派')
    assigneeTargetUserId.value = null
    await loadItems()
    emit('linked')
  } catch {
    // API error message is handled by the shared request interceptor.
  } finally {
    reassigning.value = false
  }
}

watch(
  [() => props.orderId, () => props.taskId, () => props.taskType],
  () => {
    items.value = []
    completionDialogVisible.value = false
    completionItem.value = null
    actionLoadingId.value = null
    outsourceSendItem.value = null
    outsourceRecordsTarget.value = null
    outsourceSaving.value = false
    void refreshAll()
  }, { immediate: true },
)
watch(() => props.refreshKey, () => void refreshAll())
watch(canViewOutsourceTask, () => {
  outsourceSendItem.value = null
  outsourceRecordsTarget.value = null
  void loadOutsourceSummary()
})
watch(() => props.changing, value => {
  if (!value) {
    actionLoadingId.value = null
  }
})
watch(() => props.completionSuccessKey, () => {
  completionDialogVisible.value = false
})
watch(completionDialogVisible, value => {
  if (!value) {
    completionItem.value = null
    actionLoadingId.value = null
  }
})
watch(() => selectedItemIds.value.length > 0, selected => {
  if (selected && canManageTaskItems.value) void loadAssigneeOptions()
})
onBeforeUnmount(() => { itemsRequestVersion++; outsourceRequestVersion++ })
</script>

<style scoped>
.task-processing-card { container-type: inline-size; }
.task-processing-card { margin-top: 16px; }
.task-section { min-width: 0; }
.section-heading { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 12px; color: var(--ad-text); font-size: 15px; font-weight: 600; }
.section-heading-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.outsource-alert { margin-bottom: 12px; }
.outsource-total-note { margin-top: 10px; color: var(--ad-text-secondary); font-size: 12px; line-height: 1.6; }
.section-heading-main { display: flex; align-items: center; gap: 10px; }
.section-note { color: var(--ad-text-secondary); font-size: 12px; font-weight: 400; }
.item-bulk-status-toolbar, .item-assignee-toolbar { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px 16px; margin-bottom: 10px; padding: 10px 12px; border: 1px solid var(--el-color-primary-light-7); border-radius: 6px; background: var(--el-color-primary-light-9); }
.item-bulk-status-toolbar-main, .item-bulk-status-toolbar-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.item-bulk-status-toolbar-main strong { color: var(--ad-text); font-size: 13px; }
.item-bulk-status-toolbar-main span, .item-bulk-status-toolbar-actions > span { color: var(--ad-text-secondary); font-size: 12px; }
.item-assignee-toolbar-main, .item-assignee-toolbar-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.item-assignee-toolbar-label { color: var(--ad-text); font-size: 13px; font-weight: 600; }
.item-assignee-select { width: 220px; }
.item-assignee-toolbar-note, .selection-context-note { color: var(--ad-text-secondary); font-size: 12px; }
.selection-context-note { display: flex; justify-content: space-between; gap: 12px; margin: 0 0 8px; padding: 0 4px; }
.link-panel { margin-top: 10px; container-type: inline-size; container-name: task-items; }
.item-table { --selection-column: ; --outsource-column: ; --amount-column: ; --item-table-columns: var(--selection-column) minmax(130px, 1.5fr) minmax(74px, .8fr) minmax(84px, .8fr) minmax(92px, .9fr) minmax(72px, .75fr) minmax(110px, 1fr) var(--outsource-column) var(--amount-column) minmax(180px, 1.5fr); border: 1px solid var(--el-border-color); border-radius: 6px; }
.item-table.has-selection-column { --selection-column: 36px; }
.item-table.has-outsource-column { --outsource-column: minmax(144px, 1.2fr); }
.item-table.has-price-columns { --amount-column: minmax(160px, 1.3fr); }
.item-table-header, .item-table-row { display: grid; grid-template-columns: var(--item-table-columns); align-items: stretch; }
.item-table-header { padding: 10px 12px; border-bottom: 1px solid var(--el-border-color); background: var(--el-fill-color-lighter); color: var(--ad-text-secondary); font-size: 12px; font-weight: 600; }
.item-table-row { min-width: 0; padding: 12px; border-bottom: 1px solid var(--el-border-color-lighter); transition: background-color .15s ease; }
.item-table-row:last-child { border-bottom: 0; }
.item-table-row:hover { background: var(--el-fill-color-light); }
.item-table-row.is-disabled { background: var(--el-fill-color-lighter); }
.item-table-row.is-selected { background: var(--el-color-primary-light-9); }
.item-table-cell { display: flex; min-width: 0; align-items: center; padding: 0 6px; color: var(--ad-text); line-height: 1.5; overflow-wrap: anywhere; }
.item-table-row > .item-table-cell { align-items: center; }
.item-table-header .item-table-cell { color: var(--ad-text-secondary); }
.item-table-select { justify-content: center; padding-right: 2px; padding-left: 2px; }
.item-table-checkbox { width: 20px; height: 20px; margin: 0; accent-color: var(--el-color-primary); }
.item-table-name, .item-table-product, .item-table-spec { white-space: normal; word-break: break-word; }
.item-table-name, .item-table-state, .item-table-number { flex-direction: column; justify-content: center; gap: 4px; }
.item-table-name strong { font-weight: 600; }
.item-table-cell small { color: var(--ad-text-secondary); font-size: 12px; font-weight: 400; }
.item-table-row > .item-table-amount { align-items: flex-end; }
.item-table-cell .item-action-reason { color: var(--el-color-warning-dark-2); }
.item-table-number { justify-content: center; text-align: right; font-variant-numeric: tabular-nums; white-space: normal; }
.item-assignee-name { color: var(--ad-text); font-weight: 600; overflow-wrap: anywhere; }
.item-table-outsourcing { flex-direction: column; align-items: flex-start; justify-content: center; gap: 4px; }
.item-assignee-placeholder, .item-table-placeholder { color: var(--ad-text-secondary); }
.item-table-actions-header { justify-content: flex-start; }
.item-table-actions { flex-wrap: wrap; gap: 4px; }
.item-action-reason { flex-basis: 100%; color: var(--el-color-warning-dark-2); font-size: 12px; line-height: 1.5; }
.link-actions { display: flex; align-items: center; justify-content: flex-end; flex-wrap: wrap; gap: 12px; margin-top: 12px; }
.link-context-note, .link-tip { color: var(--ad-text-secondary); font-size: 12px; }
.link-tip { margin-top: 10px; }
.error-tip { color: var(--el-color-danger); }
.item-filter-toolbar { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }
.item-search { width: 300px; max-width: 100%; }
.item-filter-select { width: 150px; }
.item-section { margin-bottom: 16px; }
.item-section-title { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 14px; padding: 10px 12px; margin-bottom: 10px; background: var(--ad-bg-secondary); border: 1px solid var(--ad-border); border-radius: 6px; text-align: left; }
.item-section-title span { color: var(--ad-text-secondary); font-size: 12px; }
.item-table-progress :deep(.ui-progress-bar) { width: 100%; min-width: 0; }

@container task-items (max-width: 1160px) {
  .item-table-header { display: none; }
  .item-table, .item-table.has-selection-column, .item-table.has-price-columns, .item-table.has-selection-column.has-price-columns, .item-table.has-outsource-column:not(.has-price-columns), .item-table.has-selection-column.has-outsource-column:not(.has-price-columns), .item-table.has-price-columns.has-outsource-column, .item-table.has-selection-column.has-price-columns.has-outsource-column { --item-table-columns: repeat(2, minmax(0, 1fr)); }
  .item-table-row { grid-template-columns: var(--item-table-columns); padding: 10px; }
  .item-table-row .item-table-cell:not(.item-table-actions):not(.item-table-select):not(.item-action-reason) { flex-direction: column; align-items: flex-start; gap: 2px; padding: 5px 6px; }
  .item-table-row .item-table-cell:not(.item-table-actions):not(.item-table-select):not(.item-action-reason)::before { content: attr(data-label); color: var(--ad-text-secondary); font-size: 11px; line-height: 1.4; }
  .item-table-row .item-table-select { grid-column: 1; align-self: flex-start; min-height: 28px; }
  .item-table-row .item-table-actions { grid-column: 1 / -1; justify-content: flex-end; padding-top: 10px; }
  .item-table-row .item-table-number { justify-content: flex-start; text-align: left; }
  .item-table-row .item-action-reason { grid-column: 1 / -1; padding: 6px; }
}
@container (max-width: 640px) {
  .section-heading { align-items: flex-start; flex-direction: column; gap: 4px; }
  .section-heading-main { align-items: flex-start; flex-direction: column; gap: 4px; }
  .item-assignee-toolbar, .selection-context-note { align-items: flex-start; flex-direction: column; }
  .item-assignee-select, .item-assignee-toolbar-actions, .item-assignee-toolbar-actions .el-button { width: 100%; }
  .link-actions, .link-actions .el-button { width: 100%; }
  .item-table, .item-table.has-selection-column, .item-table.has-price-columns, .item-table.has-selection-column.has-price-columns, .item-table.has-outsource-column:not(.has-price-columns), .item-table.has-selection-column.has-outsource-column:not(.has-price-columns), .item-table.has-price-columns.has-outsource-column, .item-table.has-selection-column.has-price-columns.has-outsource-column { --item-table-columns: minmax(0, 1fr); }
  .item-table-row .item-table-select, .item-table-row .item-table-actions { grid-column: 1; grid-row: auto; justify-content: flex-start; }
}
</style>
