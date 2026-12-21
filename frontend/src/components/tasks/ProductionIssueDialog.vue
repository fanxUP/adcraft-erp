<template>
  <el-dialog :model-value="true" append-to-body width="min(680px, 94vw)" title="制作领料"
    :close-on-click-modal="false" :close-on-press-escape="!saving" :show-close="!saving" @close="emit('close')">
    <strong>{{ itemName }}</strong>
    <p>确认后立即扣减库存，流水自动关联当前订单。</p>
    <el-select v-model="selection" filterable remote clearable placeholder="按物料名称搜索，选择后加入清单"
      :remote-method="search" :loading="loading" :disabled="saving || lines.length >= 50" @change="add">
      <el-option v-for="row in options" :key="row.id" :value="row.id"
        :disabled="row.quantity <= 0 || lines.some(line => line.item.id === row.id)"
        :label="[row.material_name, row.spec, '库存 ' + row.quantity + (row.material_unit || '')].filter(Boolean).join(' · ')" />
    </el-select>
    <div v-for="(line, i) in lines" :key="line.item.id" class="material-line">
      <span>{{ line.item.material_name }} {{ line.item.spec }} · 可用 {{ line.item.quantity }}{{ line.item.material_unit }}</span>
      <el-input-number v-model="line.qty" :disabled="saving" :min="0.001" :max="line.item.quantity"
        :precision="3" size="small" :aria-label="line.item.material_name + '领用数量'" />
      <el-button text type="danger" :disabled="saving" @click="lines.splice(i, 1)">移除</el-button>
    </div>
    <el-input v-model="remark" maxlength="300" placeholder="领料说明（选填）" :disabled="saving" style="margin-top: 12px" />
    <template #footer>
      <el-button :disabled="saving" @click="emit('close')">取消</el-button>
      <el-button type="primary" :loading="saving" :disabled="!valid" @click="submit">确认出库（{{ lines.length }} 种）</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { getInventoryItems, issueProductionMaterials } from '@/api/inventory'
import type { InventoryItemResponse } from '@/types/api'
import { getErrorMessage } from '@/utils/error'
import { newRequestId } from '@/utils/requestId'

const props = defineProps<{ taskId: string; itemId: string; itemName: string }>()
const emit = defineEmits<{ close: [] }>()
const requestId = newRequestId()
const selection = ref('')
const remark = ref('')
const options = ref<InventoryItemResponse[]>([])
const lines = ref<Array<{ item: InventoryItemResponse; qty: number }>>([])
const loading = ref(false)
const saving = ref(false)
const valid = computed(() => lines.value.length > 0 && lines.value.every(l => l.qty > 0 && l.qty <= l.item.quantity))
let sequence = 0

async function search(keyword: string) {
  const seq = ++sequence
  loading.value = true
  try {
    const result = await getInventoryItems({ keyword: keyword.trim(), page_size: 50 })
    if (seq === sequence) options.value = result.items
  } catch {
    if (seq === sequence) {
      options.value = []
      ElMessage.error('库存读取失败，请重新搜索')
    }
  } finally {
    if (seq === sequence) loading.value = false
  }
}
onMounted(() => search(''))

function add(id: string) {
  const item = options.value.find(row => row.id === id)
  if (item && !lines.value.some(l => l.item.id === id)) {
    lines.value.push({ item, qty: Math.min(1, item.quantity) })
  }
  selection.value = ''
}

async function submit() {
  if (saving.value || !valid.value) return
  saving.value = true
  try {
    const result = await issueProductionMaterials(props.taskId, {
      request_id: requestId, order_item_id: props.itemId, remark: remark.value,
      materials: lines.value.map(line => ({ item_id: line.item.id, quantity: line.qty })),
    })
    ElMessage.success(result.count + ' 种物料已出库')
    emit('close')
  } catch (err) {
    ElMessage.error(getErrorMessage(err, '出库未确认，请核对库存流水'))
  } finally {
    saving.value = false
  }
}
</script>

<style scoped>
.material-line { display: flex; align-items: center; gap: 8px; margin-top: 12px; flex-wrap: wrap; }
.material-line span { flex: 1; min-width: 160px; }
</style>
