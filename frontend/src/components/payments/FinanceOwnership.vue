<template>
  <section class="ownership">
    <template v-if="enabled || d.link.vehicle_id || d.pending">
      <el-form-item :label="category?.vehicle_required ? '车辆（新建必选，公共费用可待分配）' : '关联车辆'">
        <el-select
          v-model="d.link.vehicle_id"
          clearable
          filterable
          placeholder="搜索车牌、名称、型号"
          @change="selectVehicle"
        >
          <el-option
            v-if="d.link.vehicle_id && !available.some((v) => v.id === d.link.vehicle_id)"
            :value="d.link.vehicle_id"
            :label="(d.link.plate || '原车辆') + '（历史）'"
            disabled
          />
          <el-option-group
            v-for="kind in ['ordinary', 'aerial']"
            :key="kind"
            :label="kind === 'ordinary' ? '普通车辆' : '高空作业车'"
          >
            <el-option
              v-for="v in available.filter((v) => v.kind === kind)"
              :key="v.id"
              :value="v.id"
              :label="
                [v.plate, v.name, v.brand_model, statuses[v.status || ''] || v.status]
                  .filter(Boolean)
                  .join(' · ')
              "
            />
          </el-option-group>
        </el-select>
      </el-form-item>
      <el-form-item v-if="!d.link.vehicle_id" label="跨车公共费用"
        ><el-input v-model="d.pending" maxlength="255" placeholder="待分配理由（仅公共费用填写）"
      /></el-form-item>
      <template v-else>
        <el-form-item label="性质" required
          ><el-select v-model="d.link.nature"
            ><el-option v-for="n in natures" :key="n" :value="n" /></el-select
        ></el-form-item>
        <el-form-item label="所属月"
          ><el-date-picker v-model="d.link.month" type="month" value-format="YYYY-MM"
        /></el-form-item>
        <el-form-item v-if="d.link.nature === '工资' && !d.link.month" label="月份待核理由"
          ><el-input v-model="d.link.reason"
        /></el-form-item>
        <template v-if="category?.code === 'bank_ledger_06_vehicle_insurance' || d.link.nature === '保险'">
          <el-form-item label="险种"><el-input v-model="d.link.insurance" /></el-form-item>
          <el-form-item label="保单期间"
            ><el-date-picker
              v-model="d.link.policy_start"
              value-format="YYYY-MM-DD"
              placeholder="开始" /><el-date-picker
              v-model="d.link.policy_end"
              value-format="YYYY-MM-DD"
              placeholder="结束"
          /></el-form-item>
        </template>
        <el-form-item v-if="['退费', '退款', '赔款'].includes(d.link.nature)" label="原流水 ID（可选）"
          ><el-input v-model="d.link.refund_of"
        /></el-form-item>
      </template>
    </template>
    <div v-for="(p, i) in d.people" :key="i" class="person">
      <el-select v-model="p.role"
        ><el-option v-for="role in ['经办人', '收款人', '成本承担人']" :key="role" :value="role"
      /></el-select>
      <el-select
        v-model="p.person_id"
        filterable
        placeholder="选择人员"
        @change="(id) => (p.kind = persons.find((v) => v.id === id)?.kind || '')"
      >
        <el-option
          v-if="p.person_id && !persons.some((v) => v.id === p.person_id)"
          :value="p.person_id"
          :label="p.name + '（历史）'"
          disabled
        />
        <el-option
          v-for="v in persons"
          :key="v.id"
          :value="v.id"
          :label="v.name + (v.kind === 'employee' ? ' · 员工' : ' · 外聘')"
        />
      </el-select>
      <el-button text @click="d.people.splice(i, 1)">移除</el-button>
    </div>
    <el-button link type="primary" @click="d.people.push({ kind: '', person_id: '', role: '经办人' })"
      >＋ 关联人员</el-button
    >
  </section>
</template>
<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { directory, draft, type Draft, type Option } from '@/api/vehicleFinance'
import type { FinanceCategoryOption } from '@/api/financeCategories'
const props = defineProps<{ category?: FinanceCategoryOption }>()
const d = defineModel<Draft>({ required: true })
const vehicles = ref<Option[]>([]),
  persons = ref<Option[]>([])
const statuses: Record<string, string> = {
  available: '可用',
  maintenance: '维修中',
  assigned: '已分配',
  in_use: '使用中',
  rented: '出租中',
}
const enabled = computed(() => ['aerial', 'both'].includes(props.category?.vehicle_scope || ''))
const available = computed(() =>
  vehicles.value.filter(
    (v) => props.category?.vehicle_scope === 'both' || v.kind === props.category?.vehicle_scope,
  ),
)
const natures = computed(() =>
  props.category?.code === 'finance_category_005'
    ? ['工资']
    : [
        '加油',
        '维修',
        '保养',
        '轮胎',
        '配件',
        '退款',
        '服务收入',
        '工资',
        '提成',
        '报销',
        '外聘劳务',
        '过路',
        '保险',
        '赔款',
        '退费',
        '其他',
      ],
)
onMounted(async () => {
  ;[vehicles.value, persons.value] = await Promise.all([directory('vehicles'), directory('personnel')])
})
function selectVehicle(id: string) {
  if (!id) {
    d.value.link = draft().link
    return
  }
  d.value.link.vehicle_type = available.value.find((v) => v.id === id)?.kind || ''
  d.value.pending = ''
  if (props.category?.code === 'finance_category_005') d.value.link.nature = '工资'
}
watch(
  () => props.category?.id,
  (_, old) => {
    if (old && d.value.link.vehicle_id && props.category?.code === 'finance_category_005')
      d.value.link.nature = '工资'
    if (
      old &&
      ((!enabled.value && (d.value.link.vehicle_id || d.value.pending)) ||
        (props.category?.vehicle_scope === 'aerial' && d.value.link.vehicle_type === 'ordinary'))
    ) {
      d.value.link = draft().link
      d.value.pending = ''
      ElMessage.warning('分类已变更，已清空不兼容的车辆归属，请核对人员')
    }
  },
)
watch(
  () => d.value.link.nature,
  (n) => {
    if (!['赔款', '退款', '退费'].includes(n)) delete d.value.link.refund_of
    if (n !== '工资') delete d.value.link.reason
    if (n !== '保险' && props.category?.code !== 'bank_ledger_06_vehicle_insurance') {
      delete d.value.link.insurance
      delete d.value.link.policy_start
      delete d.value.link.policy_end
    }
  },
)
</script>
<style scoped>
.ownership {
  margin: 0 0 12px;
  padding: 12px;
  background: var(--el-fill-color-light);
  border-radius: 8px;
}
.person {
  display: grid;
  grid-template-columns: 120px 1fr auto;
  gap: 6px;
  margin-bottom: 8px;
}
</style>
