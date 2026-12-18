<template>
  <el-button v-if="allowed" @click="open">车辆付款核对</el-button>
  <el-dialog
    v-model="visible"
    title="核对已付款项"
    width="min(1060px,96vw)"
    append-to-body
    destroy-on-close
  >
    <el-alert
      type="info"
      :closable="false"
      title="仅关联已登记的付款，不发起转账。待审核费用不可匹配。"
    />
    <el-tabs v-model="tab">
      <el-tab-pane label="业务费用" name="items">
        <el-select
          v-model="source"
          clearable
          filterable
          placeholder="选择已付款的费用或手工支出，按同车筛选"
          style="margin: 12px 0"
        >
          <el-option
            v-for="s in data.payments"
            :key="s.id"
            :value="s.id"
            :disabled="+s.left <= 0"
            :label="label(s)"
          />
        </el-select>
        <el-table
          :data="items"
          max-height="320"
          highlight-current-row
          @current-change="choose"
          empty-text="没有符合条件的业务费用"
        >
          <el-table-column label="日期" width="112"
            ><template #default="{ row }">{{ row.day?.slice(0, 10) }}</template></el-table-column
          >
          <el-table-column label="来源"
            ><template #default="{ row }"
              >{{ names[row.kind] }} · {{ row.id.slice(0, 8) }}</template
            ></el-table-column
          >
          <el-table-column prop="plate" label="车辆" />
          <el-table-column label="状态"
            ><template #default="{ row }">{{
              row.eligible
                ? +row.left === 0
                  ? '已匹配'
                  : +row.paid
                    ? '部分匹配'
                    : '可匹配'
                : states[row.state] || row.state
            }}</template></el-table-column
          >
          <el-table-column prop="amount" label="费用" />
          <el-table-column prop="paid" label="已匹配" />
          <el-table-column prop="left" label="剩余" />
        </el-table>
        <template v-if="target && selected && target.eligible && +target.left > 0">
          <p>
            当前选择 {{ names[target.kind] }} · {{ target.id.slice(0, 8) }}，付款可用
            {{ selected.left }} 元，业务未匹配 {{ target.left }} 元
          </p>
          <el-input v-model="amount" style="width: 160px" placeholder="匹配金额"
            ><template #append>元</template></el-input
          >
          <el-date-picker
            v-if="['aerial', 'certificate'].includes(target.kind)"
            v-model="range"
            type="daterange"
            value-format="YYYY-MM-DD"
            start-placeholder="可选保险受益期"
            end-placeholder="结束日期"
          />
          <el-button :loading="busy" @click="preview">预览匹配</el-button>
          <div v-if="result">
            <p>
              匹配后付款剩余 {{ result.source_remaining }} 元，业务剩余
              {{ result.target_remaining }} 元。已有相关匹配 {{ result.related.length }} 笔。
            </p>
            <el-alert
              v-if="result.similar.length"
              :closable="false"
              type="warning"
              :title="
                '发现同车同金额的其他归属，请核对是否重复：' +
                data.payments
                  .filter((p) => result?.similar.includes(p.id))
                  .map((p) => p.no)
                  .join('、')
              "
            />
            <p v-if="result.periods.length">{{ details(result.periods) }}</p>
            <el-input
              v-model="reason"
              maxlength="250"
              style="width: 60%"
              placeholder="核对凭证后填写匹配理由"
            />
            <el-button
              v-if="write && target.writable"
              type="primary"
              :disabled="!reason.trim()"
              :loading="busy"
              @click="save"
              >确认匹配</el-button
            >
          </div>
        </template>
      </el-tab-pane>
      <el-tab-pane label="有效匹配与分摊" name="journal">
        <el-table :data="data.journal" max-height="420">
          <el-table-column label="付款来源"
            ><template #default="{ row }">{{
              data.payments.find((s) => s.id === row.source)?.no
            }}</template></el-table-column
          >
          <el-table-column label="业务单"
            ><template #default="{ row }"
              >{{ names[row.kind] }} · {{ row.target.slice(0, 8) }}</template
            ></el-table-column
          >
          <el-table-column prop="amount" label="已匹配" />
          <el-table-column prop="reason" label="理由" />
          <el-table-column label="按月分摊" show-overflow-tooltip
            ><template #default="{ row }">{{
              details(row.periods) || '—'
            }}</template></el-table-column
          >
          <el-table-column v-if="write" label="操作"
            ><template #default="{ row }"
              ><el-button
                v-if="row.writable"
                link
                type="danger"
                :disabled="busy"
                @click="undo(row.id)"
                >撤销匹配</el-button
              ></template
            ></el-table-column
          >
        </el-table>
      </el-tab-pane>
    </el-tabs>
  </el-dialog>
</template>
<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { get, post } from '@/api'
import { newRequestId } from '@/utils/requestId'
import { useAuthStore } from '@/stores/auth'
type Payment = {
  id: string
  vehicle: string
  day?: string
  plate: string
  nature: string
  no: string
  paid: string
  left: string
}
type Item = {
  id: string
  kind: string
  vehicle: string
  eligible: boolean
  writable: boolean
  left: string
  paid: string
}
type Period = { month: string; amount: string }
type Result = {
  version: string
  related: string[]
  similar: string[]
  periods: Period[]
  source_remaining: string
  target_remaining: string
}
type Board = {
  payments: Payment[]
  items: Item[]
  journal: {
    id: string
    source: string
    target: string
    kind: string
    amount: string
    reason: string
    periods: Period[]
    writable: boolean
  }[]
}
const emit = defineEmits<{ changed: [] }>()
const auth = useAuthStore()
const allowed = computed(
  () =>
    auth.canAll([
      'resource_center:read',
      'company_account:read',
      'company_account:ledger_read',
      'expense:read',
    ]) &&
    (auth.can('vehicle:read') || auth.can('aerial:read')),
)
const write = computed(() => auth.canAll(['company_account:ledger_create', 'expense:update']))
const path = '/finance/vehicle-links'
const names: Record<string, string> = {
  aerial: '作业车费用',
  advance: '人员垫付',
  fuel: '加油',
  maintenance: '维修',
  certificate: '证照',
  incident: '事故',
}
const states: Record<string, string> = {
  pending: '待审核',
  pending_review: '待审核',
  rejected: '已拒绝',
  cancelled: '已取消',
}
const data = ref<Board>({ payments: [], items: [], journal: [] })
const visible = ref(false),
  busy = ref(false),
  tab = ref('items'),
  source = ref(''),
  target = ref<Item>(),
  amount = ref(''),
  range = ref<string[]>(),
  result = ref<Result>(),
  reason = ref('')
const selected = computed(() => data.value.payments.find((s) => s.id === source.value))
const items = computed(() =>
  data.value.items.filter((t) => !selected.value || selected.value.vehicle === t.vehicle),
)
const label = (s: Payment) =>
  [s.day?.slice(0, 10), s.plate, s.nature, '已付 ' + s.paid, '可用 ' + s.left, s.no].join(' · ')
const details = (ps: Period[]) =>
  ps.map((p) => p.month.slice(0, 7) + ' ' + p.amount + ' 元').join('，')
async function open() {
  data.value = await get<Board>(path)
  source.value = ''
  choose()
  visible.value = true
}
function choose(t?: Item) {
  target.value = t
  range.value = []
  amount.value = t && selected.value ? Math.min(+t.left, +selected.value.left).toFixed(2) : ''
  reason.value = ''
}
watch(source, () => choose())
const body = computed(() => ({
  allocation_id: source.value,
  target_id: target.value?.id,
  kind: target.value?.kind,
  amount: amount.value,
  start: range.value?.[0],
  end: range.value?.[1],
}))
watch(
  body,
  () => {
    result.value = undefined
  },
  { flush: 'sync' },
)
let requestId = ''
async function preview() {
  const payload = body.value
  busy.value = true
  result.value = undefined
  try {
    const response = await post<Result>(path + '/preview', payload)
    if (payload === body.value) {
      result.value = response
      requestId = newRequestId()
    }
  } finally {
    busy.value = false
  }
}
async function save() {
  if (!result.value || busy.value) return
  busy.value = true
  try {
    await post(path, {
      ...body.value,
      version: result.value.version,
      reason: reason.value,
      request_id: requestId,
    })
    emit('changed')
    ElMessage.success('已匹配，未产生新付款')
    await open()
  } finally {
    busy.value = false
  }
}
async function undo(id: string) {
  const answer = await ElMessageBox.prompt('付款流水保持不变。请填写原因', '撤销匹配', {
    inputPattern: /\S/,
  }).catch(() => null)
  if (!answer) return
  busy.value = true
  try {
    await post(path + '/' + id + '/void', {
      version: 1,
      reason: answer.value,
      request_id: newRequestId(),
    })
    emit('changed')
    await open()
  } finally {
    busy.value = false
  }
}
</script>
