<template>
  <section v-loading="busy">
    <el-space>
      <el-button @click="load">刷新复核</el-button>
      <el-button v-if="data?.writable" type="primary" @click="open('发起')">发起复核</el-button>
      <span>仅显示我发起或经办的复核，办结不会改变订单状态。</span>
    </el-space>
    <el-alert v-if="data && focused && !rows.some(r => r.id === focused)" type="warning" title="该复核已转交或不在当前可见范围内" :closable="false" />
    <el-empty v-if="data && !data.rows.length" description="暂无相关复核" />
    <el-card v-for="row in rows" :key="row.id" shadow="never" style="margin-top:12px">
      <el-tag v-if="row.id === focused" size="small">当前事项</el-tag>
      <strong>{{ row.item_name }} · {{ row.status }} · {{ row.owner }}</strong>
      <small> #{{ row.id.slice(0,8) }}</small>
      <el-alert v-if="row.changed" title="订单或明细已有变化，请核对最新订单再处理" type="warning" :closable="false" />
      <p v-for="(h,i) in row.history" :key="i" style="overflow-wrap:anywhere">
        {{ h?.at ? new Date(h.at).toLocaleString() : '异常记录' }}　{{ h?.by }} {{ h?.action }} → {{ h?.owner }}　{{ h?.note }}
      </p>
      <el-button v-for="a in row.actions" :key="a" @click="open(a,row)">{{ a }}</el-button>
      <small v-if="!row.actions.length">当前只读</small>
    </el-card>
    <el-dialog v-model="visible" :title="action+'复核 '+(current ? '#'+current.id.slice(0,8) : '')" width="min(500px,94vw)" append-to-body>
      <el-form label-position="top">
        <el-form-item v-if="!current" label="复核范围">
          <el-select v-model="item">
            <el-option value="" label="整单" />
            <el-option v-for="(name,id) in data?.items" :key="id" :value="id" :label="name+' · '+String(id).slice(0,8)" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="assign" label="经办人">
          <el-select v-model="owner" filterable no-data-text="没有其他具备确认权限的经办人">
            <el-option v-for="(name,id) in data?.staff" :key="id" :value="id" :label="name+' · '+String(id).slice(0,8)" />
          </el-select>
        </el-form-item>
        <el-form-item label="说明">
          <el-input v-model="note" type="textarea" :rows="4" maxlength="800" show-word-limit @input="remember" />
          <el-button v-if="draft && !note" link type="primary" @click="note=draft">恢复说明草稿</el-button>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="visible=false">取消</el-button>
        <el-button type="primary" :loading="busy" :disabled="!note.trim() || (assign && !owner)" @click="submit">确定{{ action }}</el-button>
      </template>
    </el-dialog>
  </section>
</template>
<script setup lang="ts">
import { useRoute } from 'vue-router'
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { get, post } from '@/api'
import { useAuthStore } from '@/stores/auth'
import { newRequestId } from '@/utils/requestId'

type Review = {id:string; owner:string; status:string; item_name:string; changed:boolean; actions:string[];
  history:{at:string; by:string; action:string; owner:string; note:string}[]}
type Panel = {rows:Review[]; items:Record<string,string>; staff:Record<string,string>; snapshot:string; writable:boolean}
const props = defineProps<{orderId:string}>()
const auth = useAuthStore()
const route = useRoute()
const data = ref<Panel>()
const focused = computed(() => route.query.review_id)
const rows = computed(() => {
  const all = data.value?.rows || []
  return [...all.filter(r => r.id === focused.value), ...all.filter(r => r.id !== focused.value)]
})
const busy = ref(false)
const visible = ref(false)
const current = ref<Review>()
const action = ref('')
const item = ref('')
const owner = ref('')
const note = ref('')
const draft = ref('')
const assign = computed(() => ['发起','改派','重开'].includes(action.value))
const key = computed(() => ['review',auth.user?.id,props.orderId,data.value?.snapshot,
  current.value?.id || item.value,current.value?.history.length,action.value,owner.value].join(':'))
let requestId = ''
function restore() {
  note.value = draft.value = ''
  try { draft.value = sessionStorage.getItem(key.value)?.slice(0,800) || '' } catch { /* storage unavailable */ }
}
watch(key, restore, {flush:'sync'})
function remember(value:string) {
  try {
    if (value) sessionStorage.setItem(key.value,value)
    else sessionStorage.removeItem(key.value)
  } catch { /* allow submitting without storage */ }
}
async function load() {
  const id = props.orderId
  busy.value = true
  try {
    const panel = await get<Panel>('/order-reviews/'+id)
    if (id === props.orderId) data.value = panel
  } finally { if (id === props.orderId) busy.value = false }
}
watch(() => props.orderId, () => { visible.value=false; data.value=undefined; void load() }, {immediate:true})
function open(a:string,row?:Review) {
  current.value=row
  action.value=a
  requestId=row?.id || newRequestId()
  item.value=owner.value=''
  restore()
  visible.value=true
}
async function submit() {
  if (!data.value || busy.value) return
  busy.value=true
  const savedKey=key.value
  try {
    await post('/order-reviews/'+props.orderId+'/'+requestId,{
      action:action.value, note:note.value, owner:owner.value || null, item_id:item.value || null,
      revision:current.value?.history.length || 0, snapshot:data.value.snapshot,
    })
    try { sessionStorage.removeItem(savedKey) } catch { /* optional */ }
    visible.value=false
    ElMessage.success('复核已更新')
    await load()
  } finally { busy.value=false }
}
</script>
