<template>
  <div v-if="canOperate" class="bulk-toolbar" aria-label="任务批量操作">
    <span class="bulk-selection-count">
      {{ selectedTasks.length ? `已选 ${selectedTasks.length} 个任务 / ${selectedItemCount} 条明细` : '勾选任务后可批量操作' }}
    </span>
    <el-button :disabled="!selectedTasks.length || busy" :loading="previewAction === 'start'" @click="prepare('start')">
      批量开始
    </el-button>
    <el-button type="success" plain :disabled="!selectedTasks.length || busy" :loading="previewAction === 'complete'" @click="prepare('complete')">
      批量完成
    </el-button>
    <span class="bulk-toolbar-hint">先勾选任务，再在确认窗中勾选要处理的关联明细；仅处理未完成且可操作的明细，单次最多 100 条</span>
  </div>

  <TaskBulkActionDialog
    v-if="dialogVisible"
    v-model="dialogVisible"
    :task-type="taskType"
    :action="action"
    :groups="previewGroups"
    :preview-loading="previewLoading"
    :submitting="submitting"
    @confirm="confirmAction"
  />
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent, ref } from 'vue'
import { ElMessage } from 'element-plus'
import {
  performTaskBulkAction,
  previewTaskBulkAction,
  type TaskBulkActionGroupPreview,
  type TaskBulkActionSelection,
} from '@/api/tasks'
import type { TaskType } from '@/types/api'
import { formatApiError } from '@/api/requestContract'
import { useAuthStore } from '@/stores/auth'
import { useAiAssistantStore } from '@/stores/aiAssistantStore'

interface BulkTaskRow {
  id: string
  design_no?: string
  production_no?: string
  installation_no?: string
  order_item_id?: string | null
  order_item_ids?: string[]
  item_names?: string[]
  project_name?: string | null
}

const props = defineProps<{
  taskType: TaskType
  selectedTasks: BulkTaskRow[]
}>()

const emit = defineEmits<{ updated: [] }>()

const TaskBulkActionDialog = defineAsyncComponent(() => import('./TaskBulkActionDialog.vue'))
const authStore = useAuthStore()
const aiStore = useAiAssistantStore()
const canOperate = computed(() => authStore.hasPermission(`${props.taskType}_task:change_status`))
const selectedItemCount = computed(() => props.selectedTasks.reduce(
  (count, row) => count + linkedItemIds(row).length,
  0,
))
const previewLoading = ref(false)
const submitting = ref(false)
const previewAction = ref<'start' | 'complete' | null>(null)
const action = ref<'start' | 'complete'>('start')
const dialogVisible = ref(false)
const previewGroups = ref<TaskBulkActionGroupPreview[]>([])

function taskNumber(row: BulkTaskRow) {
  return row.design_no || row.production_no || row.installation_no || row.id
}

function linkedItemIds(row: BulkTaskRow) {
  const ids = row.order_item_ids?.length
    ? row.order_item_ids
    : row.order_item_id
      ? [row.order_item_id]
      : []
  return [...new Set(ids.filter(Boolean))]
}

function chunkPreviewEntries(entries: TaskBulkActionSelection['entries']) {
  const chunks: TaskBulkActionSelection['entries'][] = []
  let current: TaskBulkActionSelection['entries'] = []
  let currentItemCount = 0

  const flush = () => {
    if (current.length) chunks.push(current)
    current = []
    currentItemCount = 0
  }

  for (const entry of entries) {
    const itemIds = [...new Set(entry.order_item_ids)]
    for (let offset = 0; offset < itemIds.length;) {
      if (currentItemCount >= 100 || current.some(item => item.task_id === entry.task_id)) flush()
      const count = Math.min(100 - currentItemCount, itemIds.length - offset)
      const orderItemIds = itemIds.slice(offset, offset + count)
      current.push({ task_id: entry.task_id, order_item_ids: orderItemIds })
      currentItemCount += orderItemIds.length
      offset += orderItemIds.length
    }
  }
  flush()
  return chunks
}

async function prepare(nextAction: 'start' | 'complete') {
  if (!canOperate.value || !props.selectedTasks.length || busy.value) return
  action.value = nextAction
  previewAction.value = nextAction
  previewLoading.value = true
  try {
    const entries = props.selectedTasks
      .map(row => ({ task_id: row.id, order_item_ids: linkedItemIds(row) }))
      .filter(entry => entry.order_item_ids.length)

    const localBlockedGroups: TaskBulkActionGroupPreview[] = props.selectedTasks
      .filter(row => !linkedItemIds(row).length)
      .map(row => ({
        task_id: row.id,
        task_no: taskNumber(row),
        project_name: row.project_name || '',
        eligible: [],
        blocked: [{
          order_item_id: '',
          item_name: row.item_names?.join('、') || row.project_name || '无关联订单明细',
          reason: '任务没有关联的有效订单明细',
        }],
      }))

    if (!entries.length) {
      previewGroups.value = localBlockedGroups
      dialogVisible.value = true
      return
    }

    const groupedPreviews = new Map<string, TaskBulkActionGroupPreview>()
    for (const chunk of chunkPreviewEntries(entries)) {
      const result = await previewTaskBulkAction({
        task_type: props.taskType,
        action: nextAction,
        entries: chunk,
      })
      for (const group of result.groups) {
        const existing = groupedPreviews.get(group.task_id)
        if (existing) {
          existing.eligible.push(...group.eligible)
          existing.blocked.push(...group.blocked)
        } else {
          groupedPreviews.set(group.task_id, {
            ...group,
            eligible: [...group.eligible],
            blocked: [...group.blocked],
          })
        }
      }
    }
    previewGroups.value = [...groupedPreviews.values(), ...localBlockedGroups]
    dialogVisible.value = true
  } catch (cause) {
    ElMessage.error(formatApiError(cause, '批量预览失败，请刷新任务列表后重试'))
  } finally {
    previewLoading.value = false
    previewAction.value = null
  }
}

const busy = computed(() => previewLoading.value || submitting.value)

async function confirmAction(
  files: File[],
  skipMaterials: boolean,
  reason: string,
  selectedItems: Array<{ task_id: string; order_item_id: string }>,
) {
  const selectedByTask = new Map<string, Set<string>>()
  for (const item of selectedItems) {
    const selectedIds = selectedByTask.get(item.task_id) ?? new Set<string>()
    selectedIds.add(item.order_item_id)
    selectedByTask.set(item.task_id, selectedIds)
  }

  const entries = previewGroups.value
    .map(group => ({
      task_id: group.task_id,
      order_item_ids: group.eligible
        .map(item => item.order_item_id)
        .filter(itemId => selectedByTask.get(group.task_id)?.has(itemId)),
    }))
    .filter(group => group.order_item_ids.length)
  const eligibleCount = entries.reduce((count, entry) => count + entry.order_item_ids.length, 0)
  if (!eligibleCount) return
  if (eligibleCount > 100) {
    ElMessage.warning('单次最多处理 100 条订单明细，请减少勾选后重试')
    return
  }

  const selection: TaskBulkActionSelection = {
    task_type: props.taskType,
    action: action.value,
    entries,
  }
  submitting.value = true
  try {
    const result = await performTaskBulkAction(selection, files, skipMaterials, reason)
    const blockedCount = previewGroups.value.reduce((count, group) => count + group.blocked.length, 0)
    const previewEligibleCount = previewGroups.value.reduce((count, group) => count + group.eligible.length, 0)
    const unselectedCount = previewEligibleCount - eligibleCount
    if (blockedCount || unselectedCount) {
      const unchanged = [
        unselectedCount ? `${unselectedCount} 条未勾选明细未变更` : '',
        blockedCount ? `${blockedCount} 条已完成或受限明细未处理` : '',
      ].filter(Boolean).join('；')
      ElMessage.success(`已${action.value === 'start' ? '开始' : '完成'} ${result.affected_item_count} 条勾选明细；${unchanged}`)
    } else {
      ElMessage.success(`已${action.value === 'start' ? '开始' : '完成'} ${result.affected_item_count} 条勾选明细`)
    }
    dialogVisible.value = false
    emit('updated')
    void aiStore.notifyBusinessMutation().catch(() => undefined)
  } catch (cause) {
    ElMessage.error(formatApiError(cause, '批量操作未完成，任务状态可能已变化；列表将刷新，请重新选择'))
    dialogVisible.value = false
    emit('updated')
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.bulk-toolbar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  min-height: 40px;
  margin-top: 12px;
}
.bulk-selection-count {
  color: var(--ad-text-secondary);
  font-size: 13px;
  margin-right: 4px;
}
.bulk-toolbar-hint {
  color: var(--ad-text-secondary);
  font-size: 12px;
  margin-left: 4px;
}
</style>
