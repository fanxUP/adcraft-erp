<template>
  <el-button @click="open">历史关联预览</el-button>
  <el-dialog v-model="visible" append-to-body title="历史关联预览" width="min(1080px,96vw)">
    <p>仅按分类和当前有效车辆列出候选。唯一候选仍需核对原始凭证，预览不写入台账。</p>
    <el-radio-group v-model="state"
      ><el-radio-button
        v-for="s in ['全部', '待关联', '候选冲突', '部分匹配', '已完成']"
        :key="s"
        :value="s"
        >{{ s }}</el-radio-button
      ></el-radio-group
    >
    <el-button @click="exportRows">导出预览（{{ shown.length }}）</el-button>
    <el-table v-loading="loading" :data="shown" max-height="55vh">
      <el-table-column prop="entry_date" label="日期" width="120" />
      <el-table-column prop="id" label="流水 ID" show-overflow-tooltip />
      <el-table-column prop="category" label="原分类" />
      <el-table-column prop="name" label="当前分类" />
      <el-table-column label="收支金额"
        ><template #default="{ row }"
          >{{ row.direction === 'income' ? '收入' : '支出' }} {{ row.amount }}</template
        ></el-table-column
      >
      <el-table-column label="可选车牌"
        ><template #default="{ row }">{{ plates(row) }}</template></el-table-column
      >
      <el-table-column prop="state" label="状态" />
    </el-table>
  </el-dialog>
</template>
<script setup lang="ts">
import { computed, ref } from 'vue'
import { get } from '@/api'
import { download } from '@/api/vehicleFinance'
interface Item {
  id: string
  account_id: string
  entry_date: string
  category: string
  name: string
  amount: number
  direction: string
  state: string
  options: { plate_number: string }[]
}
const rows = ref<Item[]>([]),
  state = ref('全部'),
  visible = ref(false),
  loading = ref(false)
const shown = computed(() => rows.value.filter((r) => state.value === '全部' || r.state === state.value))
const plates = (r: Item) => r.options.map((v) => v.plate_number).join(' / ')
async function open() {
  visible.value = true
  loading.value = true
  rows.value = []
  try {
    rows.value = await get<Item[]>('/finance/reconciliation/candidates')
  } finally {
    loading.value = false
  }
}
function exportRows() {
  download('车辆历史关联预览', [
    ['流水ID', '账户ID', '日期', '分类', '方向', '金额', '候选', '状态'],
    ...shown.value.map((r) => [
      r.id,
      r.account_id,
      r.entry_date,
      r.name,
      r.direction,
      r.amount,
      plates(r),
      r.state,
    ]),
  ])
}
</script>
