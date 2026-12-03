<template>
  <el-dialog
    :model-value="modelValue"
    :title="`${actionLabel}${stageLabel}任务`"
    width="min(760px, 94vw)"
    :close-on-click-modal="false"
    destroy-on-close
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div v-loading="previewLoading || submitting" class="bulk-dialog-content">
      <el-alert
        v-if="eligibleItemCount"
        :type="blockedItemCount ? 'warning' : 'info'"
        :closable="false"
        show-icon
      >
        <template #title>
          可操作 {{ eligibleItemCount }} 条，已勾选 {{ selectedEligibleItemCount }} 条
        </template>
        {{ `${eligibleItemCount - selectedEligibleItemCount} 条可操作明细未勾选，不会执行。` }}
        {{ blockedItemCount ? `${blockedItemCount} 条已完成、未关联或不满足操作条件的明细不可勾选。` : '仅处理下方勾选的明细。' }}
      </el-alert>
      <el-alert v-else type="error" :closable="false" show-icon>
        <template #title>当前没有可{{ actionLabel }}的明细</template>
        请查看下方原因并处理后重新选择。
      </el-alert>
      <el-alert v-if="selectedEligibleItemCount > 100" type="warning" :closable="false" show-icon>
        单次最多处理 100 条明细，请取消勾选部分明细后再继续。
      </el-alert>

      <div class="preview-groups" aria-label="批量操作预览">
        <section v-for="group in groups" :key="group.task_id" class="preview-group">
          <div class="preview-group-heading">
            <strong>{{ group.task_no }}</strong>
            <span v-if="group.project_name">{{ group.project_name }}</span>
            <div class="preview-counts">
              <el-tag v-if="group.eligible.length" type="success" size="small">可操作 {{ group.eligible.length }} / 已选 {{ selectedCountForGroup(group) }}</el-tag>
              <el-tag v-if="group.blocked.length" type="danger" size="small">受限 {{ group.blocked.length }}</el-tag>
            </div>
          </div>

          <div v-if="group.eligible.length" class="preview-item-list">
            <label v-for="item in group.eligible" :key="`ok-${item.order_item_id}`" class="preview-item is-eligible selectable">
              <input
                v-model="selectedEligibleKeys"
                type="checkbox"
                :value="selectionKey(group.task_id, item.order_item_id)"
                :disabled="previewLoading || submitting"
                :aria-label="`选择明细：${item.item_name}`"
              />
              <span class="preview-item-name">{{ item.item_name }}</span>
              <span class="preview-item-state">{{ item.current_status_label || '可操作' }} → {{ targetLabel }}</span>
            </label>
          </div>

          <div v-if="group.blocked.length" class="preview-item-list">
            <div v-for="item in group.blocked" :key="`blocked-${item.order_item_id}-${item.item_name}`" class="preview-item is-blocked">
              <span class="preview-item-name">{{ item.item_name }}</span>
              <span class="preview-item-state">{{ item.current_status_label || '未关联' }}</span>
              <span class="preview-item-reason">{{ item.reason || '当前不能操作' }}</span>
            </div>
          </div>
        </section>
      </div>

      <section v-if="action === 'complete' && selectedEligibleItemCount" class="completion-materials">
        <h3>完成资料</h3>
        <el-radio-group v-model="completionMode" :disabled="submitting" aria-label="完成资料处理方式">
          <el-radio label="upload">上传资料并归档</el-radio>
          <el-radio label="skip">填写原因并跳过资料</el-radio>
        </el-radio-group>

        <template v-if="completionMode === 'upload'">
          <p class="materials-hint">所选资料会复制并关联到每条已勾选的可完成明细。</p>
          <div class="file-picker-row">
            <el-button :disabled="submitting" @click="fileInput?.click()">选择完成资料</el-button>
            <span>{{ taskType === 'installation' ? '现场仅支持 JPG、PNG、WEBP、MP4、WEBM、MOV' : '支持图片、视频、PDF、Word、Excel、CAD 和压缩包' }}，每组最多 20 个文件</span>
          </div>
          <input
            ref="fileInput"
            class="file-input"
            type="file"
            multiple
            :accept="accept"
            :disabled="submitting"
            aria-label="选择批量完成资料"
            @change="handleInputChange"
          />
          <div v-if="selectedFiles.length" class="selected-files">
            <div v-for="file in selectedFiles" :key="fileKey(file)" class="selected-file">
              <span :title="file.name">{{ file.name }}</span>
              <small>{{ formatAttachmentSize(file.size) }}</small>
              <el-button text type="danger" size="small" :disabled="submitting" @click="removeFile(file)">删除</el-button>
            </div>
          </div>
          <div v-else class="empty-files">尚未选择资料</div>
          <el-alert
            v-if="selectedEligibleItemCount > maxUploadItems || replicatedBytes > maxStoredBytes"
            class="upload-limit-alert"
            type="warning"
            :closable="false"
            show-icon
          >
            <template #title>当前勾选明细超出共享资料限制</template>
            上传资料时最多处理 {{ maxUploadItems }} 条明细，复制后的资料总量不能超过 200MB。请缩小选择，或改为填写原因并跳过资料。
          </el-alert>
          <p v-else-if="selectedFiles.length" class="materials-hint">
            预计归档 {{ formatAttachmentSize(replicatedBytes) }}（{{ selectedFiles.length }} 个文件 × {{ selectedEligibleItemCount }} 条勾选明细）。
          </p>
        </template>

        <div v-else class="skip-reason-field">
          <label for="bulk-skip-reason">跳过资料原因 <span aria-hidden="true">*</span></label>
          <el-input
            id="bulk-skip-reason"
            v-model="skipReason"
            type="textarea"
            :rows="3"
            maxlength="300"
            show-word-limit
            :disabled="submitting"
            placeholder="填写本次批量完成跳过资料的原因"
          />
        </div>
      </section>
    </div>

    <template #footer>
      <el-button :disabled="submitting" @click="emit('update:modelValue', false)">取消</el-button>
      <el-button
        type="primary"
        :loading="submitting"
        :disabled="!canConfirm"
        @click="submit"
      >
        {{ confirmLabel }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import type { TaskBulkActionGroupPreview } from '@/api/tasks'
import type { TaskType } from '@/types/api'
import {
  INSTALLATION_MEDIA_ACCEPT,
  INSTALLATION_MEDIA_MAX_BATCH,
  TASK_ATTACHMENT_ACCEPT,
  TASK_ATTACHMENT_MAX_BATCH,
  formatAttachmentSize,
  validateInstallationMedia,
  validateTaskAttachment,
} from '@/utils/taskPhotoUpload'

const props = defineProps<{
  modelValue: boolean
  taskType: TaskType
  action: 'start' | 'complete'
  groups: TaskBulkActionGroupPreview[]
  previewLoading: boolean
  submitting: boolean
}>()

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  confirm: [
    files: File[],
    skipMaterials: boolean,
    reason: string,
    selectedItems: Array<{ task_id: string; order_item_id: string }>,
  ]
}>()

const fileInput = ref<HTMLInputElement | null>(null)
const selectedFiles = ref<File[]>([])
const selectedEligibleKeys = ref<string[]>([])
const completionMode = ref<'upload' | 'skip'>('upload')
const skipReason = ref('')
const maxStoredBytes = 200 * 1024 * 1024

const stageLabel = computed(() => ({
  design: '设计',
  production: '制作',
  installation: '安装',
}[props.taskType]))
const actionLabel = computed(() => props.action === 'start' ? '开始' : '完成')
const targetLabel = computed(() => props.action === 'start'
  ? `${stageLabel.value}中`
  : `${stageLabel.value}完成`)
const eligibleItemCount = computed(() => props.groups.reduce((sum, group) => sum + group.eligible.length, 0))
const selectedEligibleItemCount = computed(() => {
  const selected = new Set(selectedEligibleKeys.value)
  return props.groups.reduce((sum, group) => sum + group.eligible.filter(
    item => selected.has(selectionKey(group.task_id, item.order_item_id)),
  ).length, 0)
})
const blockedItemCount = computed(() => props.groups.reduce((sum, group) => sum + group.blocked.length, 0))
const maxUploadItems = computed(() => props.taskType === 'installation'
  ? INSTALLATION_MEDIA_MAX_BATCH
  : TASK_ATTACHMENT_MAX_BATCH)
const replicatedBytes = computed(() => selectedFiles.value.reduce((sum, file) => sum + file.size, 0) * selectedEligibleItemCount.value)
const accept = computed(() => props.taskType === 'installation'
  ? INSTALLATION_MEDIA_ACCEPT
  : TASK_ATTACHMENT_ACCEPT)
const canConfirm = computed(() => {
  if (!selectedEligibleItemCount.value || props.previewLoading || props.submitting) return false
  if (selectedEligibleItemCount.value > 100) return false
  if (props.action === 'start') return true
  if (completionMode.value === 'skip') return Boolean(skipReason.value.trim())
  return selectedFiles.value.length > 0
    && selectedEligibleItemCount.value <= maxUploadItems.value
    && replicatedBytes.value <= maxStoredBytes
})
const confirmLabel = computed(() => props.action === 'start'
  ? `确认开始 ${selectedEligibleItemCount.value} 条明细`
  : completionMode.value === 'skip'
    ? `确认跳过资料并完成 ${selectedEligibleItemCount.value} 条`
    : `上传资料并完成 ${selectedEligibleItemCount.value} 条`)

watch(() => [props.modelValue, props.action] as const, ([visible]) => {
  if (visible) {
    selectedFiles.value = []
    selectedEligibleKeys.value = props.groups.flatMap(group => group.eligible.map(
      item => selectionKey(group.task_id, item.order_item_id),
    ))
    completionMode.value = 'upload'
    skipReason.value = ''
  }
}, { immediate: true })

function selectionKey(taskId: string, orderItemId: string) {
  return `${taskId}:${orderItemId}`
}

function selectedCountForGroup(group: TaskBulkActionGroupPreview) {
  const selected = new Set(selectedEligibleKeys.value)
  return group.eligible.filter(item => selected.has(selectionKey(group.task_id, item.order_item_id))).length
}

function fileKey(file: File) {
  return `${file.name}-${file.size}-${file.lastModified}`
}

function validateFile(file: File) {
  return props.taskType === 'installation'
    ? validateInstallationMedia(file)
    : validateTaskAttachment(file)
}

function addFiles(files: File[]) {
  const existing = new Set(selectedFiles.value.map(fileKey))
  const remaining = Math.max(0, maxUploadItems.value - selectedFiles.value.length)
  if (files.length > remaining) ElMessage.warning(`单次最多选择 ${maxUploadItems.value} 个文件，超出部分已忽略`)
  for (const file of files.slice(0, remaining)) {
    const error = validateFile(file)
    if (error) {
      ElMessage.error(`${file.name}：${error}`)
      continue
    }
    if (!existing.has(fileKey(file))) {
      selectedFiles.value.push(file)
      existing.add(fileKey(file))
    }
  }
}

function handleInputChange(event: Event) {
  const input = event.target as HTMLInputElement
  if (input.files?.length) addFiles(Array.from(input.files))
  input.value = ''
}

function removeFile(file: File) {
  selectedFiles.value = selectedFiles.value.filter(item => item !== file)
}

function submit() {
  if (!canConfirm.value) return
  const selectedItems = props.groups.flatMap(group => group.eligible
    .filter(item => selectedEligibleKeys.value.includes(selectionKey(group.task_id, item.order_item_id)))
    .map(item => ({ task_id: group.task_id, order_item_id: item.order_item_id })))
  if (props.action === 'start') {
    emit('confirm', [], false, '', selectedItems)
    return
  }
  if (completionMode.value === 'skip') {
    emit('confirm', [], true, skipReason.value.trim(), selectedItems)
    return
  }
  emit('confirm', [...selectedFiles.value], false, '', selectedItems)
}
</script>

<style scoped>
.bulk-dialog-content { min-height: 100px; }
.preview-groups {
  display: grid;
  gap: 10px;
  max-height: min(38vh, 360px);
  margin-top: 12px;
  overflow-y: auto;
  padding: 1px 4px 1px 1px;
}
.preview-group {
  border: 1px solid var(--ad-border, #dcdfe6);
  border-radius: 8px;
  padding: 10px 12px;
}
.preview-group-heading {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  color: var(--ad-text, #303133);
  font-size: 13px;
}
.preview-group-heading > span { color: var(--ad-text-secondary, #606266); }
.preview-counts { display: flex; gap: 6px; margin-left: auto; }
.preview-item-list { display: grid; gap: 5px; margin-top: 8px; }
.preview-item {
  display: grid;
  grid-template-columns: minmax(120px, 1fr) auto;
  gap: 3px 12px;
  font-size: 13px;
  line-height: 1.45;
}
.preview-item.selectable {
  grid-template-columns: 18px minmax(120px, 1fr) auto;
  align-items: center;
  cursor: pointer;
}
.preview-item.selectable input { margin: 0; accent-color: var(--el-color-primary); }
.preview-item-name { color: var(--ad-text, #303133); overflow-wrap: anywhere; }
.preview-item-state { color: var(--ad-text-secondary, #606266); }
.preview-item-reason { grid-column: 1 / -1; color: var(--el-color-danger); }
.completion-materials {
  display: grid;
  gap: 10px;
  margin-top: 18px;
  border-top: 1px solid var(--ad-border, #dcdfe6);
  padding-top: 14px;
}
.completion-materials h3 { margin: 0; color: var(--ad-text, #303133); font-size: 15px; }
.materials-hint, .file-picker-row span, .empty-files {
  margin: 0;
  color: var(--ad-text-secondary, #606266);
  font-size: 12px;
}
.file-picker-row { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.file-input { display: none; }
.selected-files { display: grid; gap: 4px; }
.selected-file {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 32px;
  border-bottom: 1px solid var(--ad-border, #dcdfe6);
  font-size: 13px;
}
.selected-file span { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.selected-file small { color: var(--ad-text-secondary, #606266); }
.upload-limit-alert { margin-top: 2px; }
.skip-reason-field { display: grid; gap: 6px; }
.skip-reason-field label { color: var(--ad-text, #303133); font-size: 13px; }
.skip-reason-field label span { color: var(--el-color-danger); }
@media (max-width: 640px) {
  .preview-item { grid-template-columns: 1fr; }
  .preview-item.selectable { grid-template-columns: 18px minmax(0, 1fr); }
  .preview-item.selectable .preview-item-state { grid-column: 2; }
  .preview-item-reason { grid-column: auto; }
}
</style>
