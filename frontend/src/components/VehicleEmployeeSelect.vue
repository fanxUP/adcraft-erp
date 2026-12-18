<template>
  <el-select :disabled="!auth.can('employee:manage')" v-model="id"  remote filterable clearable :remote-method="search" :placeholder="auth.can('employee:manage') ? '按姓名或工号搜索' : '绑定员工需人事管理权限'" @visible-change="open => open && search('')" @change="choose">
    <el-option v-if="id && !items.some(i => i.id === id)" :value="id" :label="label || '已绑定员工'" />
    <el-option v-for="item in items" :key="item.id" :label="item.name + ' · ' + item.employee_no" :value="item.id" />
  </el-select>
</template>
<script setup lang="ts">
import { useAuthStore } from '@/stores/auth'
import { ref } from 'vue'
import { employeeOptions, type EmployeeOption } from '@/api/vehiclePeople'
defineProps<{ label?: string }>()
const auth = useAuthStore()
const id = defineModel<string>()
const emit = defineEmits<{ choose: [name: string] }>()
const items = ref<EmployeeOption[]>([])
let request = 0
async function search(keyword: string) {
  const n = ++request
  const result = await employeeOptions(keyword)
  if (n === request) items.value = result
}
function choose(value: string) {
  const item = items.value.find(i => i.id === value)
  if (item) emit('choose', item.name)
}
</script>
