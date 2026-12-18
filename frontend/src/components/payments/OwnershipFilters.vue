<template>
  <div class="ownership-filters">
    <el-select v-model="f.vehicle_type" clearable placeholder="车辆类型" @change="f.vehicle_id = undefined"
      ><el-option label="普通车辆" value="ordinary" /><el-option label="高空作业车" value="aerial"
    /></el-select>
    <el-select v-model="f.vehicle_id" clearable filterable placeholder="车辆" @visible-change="load"
      ><el-option
        v-for="v in vehicles.filter((v) => !f.vehicle_type || f.vehicle_type === v.kind)"
        :key="v.id"
        :value="v.id"
        :label="v.plate + ' ' + v.name"
    /></el-select>
    <el-select v-model="f.person_id" clearable filterable placeholder="关联人员" @visible-change="load"
      ><el-option v-for="v in persons" :key="v.id" :value="v.id" :label="v.name"
    /></el-select>
    <el-select v-model="f.link_state" clearable placeholder="车辆关联状态"
      ><el-option label="已关联" value="linked" /><el-option label="未关联" value="unlinked" /><el-option
        label="待分配"
        value="pending"
    /></el-select>
    <el-date-picker v-model="f.ownership_month" type="month" value-format="YYYY-MM" placeholder="所属月" />
  </div>
</template>
<script setup lang="ts">
import { ref } from 'vue'
import { directory, type Filters, type Option } from '@/api/vehicleFinance'
const f = defineModel<Filters>({ required: true })
const vehicles = ref<Option[]>([]),
  persons = ref<Option[]>([])
async function load(open: boolean) {
  if (open && !vehicles.value.length)
    [vehicles.value, persons.value] = await Promise.all([directory('vehicles'), directory('personnel')])
}
</script>
<style scoped>
.ownership-filters {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  margin: 8px 0;
}
.ownership-filters > * {
  max-width: 180px;
  width: 160px;
}
</style>
