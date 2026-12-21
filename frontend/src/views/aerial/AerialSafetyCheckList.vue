<template>
  <AppPage>
    <template #header><PageHeader title="安全检查" description="按作业台账查看出车前与收车后的安全检查记录。" /></template>

    <PageToolbar aria-label="安全检查筛选">
    <el-form :inline="true">
      <el-form-item label="台账">
        <el-select v-model="selectedLedgerId" filterable remote :remote-method="searchLedgers" placeholder="输入台账编号搜索" style="width: 260px" @change="loadChecks">
          <el-option v-for="l in ledgerOptions" :key="l.id" :label="`${l.ledger_no} - ${l.work_location}`" :value="l.id" />
        </el-select>
      </el-form-item>
      <el-button v-if="auth.can('aerial:create')" @click="openCheck" :disabled="!selectedLedgerId" type="danger">+ 新增检查</el-button>
    </el-form>
    </PageToolbar>

    <DataTableShell :state="tableState" aria-label="安全检查记录">
      <el-table :data="checks" stripe>
      <el-table-column prop="check_type" label="类型" width="100">
        <template #default="{ row }">{{ row.check_type === 'before_work' ? '出车前' : '收车后' }}</template>
      </el-table-column>
      <el-table-column prop="check_result" label="结果" width="80">
        <template #default="{ row }">
          <el-tag :type="row.check_result === 'passed' ? 'success' : 'danger'" size="small">{{ row.check_result === 'passed' ? '通过' : row.check_result === 'failed' ? '不通过' : '需注意' }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="车辆外观" width="80"><template #default="{ row }"><el-tag :type="row.vehicle_appearance_ok ? 'success' : 'danger'" size="small">{{ row.vehicle_appearance_ok ? '正常' : '异常' }}</el-tag></template></el-table-column>
      <el-table-column label="轮胎" width="70"><template #default="{ row }"><el-tag :type="row.tire_ok ? 'success' : 'danger'" size="small">{{ row.tire_ok ? '正常' : '异常' }}</el-tag></template></el-table-column>
      <el-table-column label="液压系统" width="80"><template #default="{ row }"><el-tag :type="row.hydraulic_system_ok ? 'success' : 'danger'" size="small">{{ row.hydraulic_system_ok ? '正常' : '异常' }}</el-tag></template></el-table-column>
      <el-table-column label="支腿" width="70"><template #default="{ row }"><el-tag :type="row.outriggers_ok ? 'success' : 'danger'" size="small">{{ row.outriggers_ok ? '正常' : '异常' }}</el-tag></template></el-table-column>
      <el-table-column label="作业平台" width="80"><template #default="{ row }"><el-tag :type="row.platform_ok ? 'success' : 'danger'" size="small">{{ row.platform_ok ? '正常' : '异常' }}</el-tag></template></el-table-column>
      <el-table-column label="安全带" width="70"><template #default="{ row }"><el-tag :type="row.safety_belt_ok ? 'success' : 'danger'" size="small">{{ row.safety_belt_ok ? '正常' : '异常' }}</el-tag></template></el-table-column>
      <el-table-column prop="issue_description" label="异常摘要" min-width="180" show-overflow-tooltip />
      <el-table-column prop="checked_at" label="检查时间" width="160" />
      </el-table>
      <template #error><StatePanel state="error" action-label="重新加载" @action="loadChecks" /></template>
    </DataTableShell>

    <el-dialog v-model="showAddDialog" title="新增安全检查" width="700px" destroy-on-close :close-on-click-modal="false">
      <el-form :model="checkForm" label-width="100px">
        <p>{{ current?.ledger_no }} · {{ current?.work_date }} · {{ current?.plate_number }} · {{ current?.name }}</p>
        <el-form-item label="检查类型" required>
          <el-radio-group v-model="checkForm.check_type">
            <el-radio value="before_work">出车前检查</el-radio>
            <el-radio value="after_work">收车后检查</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-divider content-position="left">检查项目</el-divider>
        <el-row :gutter="16">
          <el-col :span="8" v-for="item in checkItems" :key="item.key">
            <el-form-item :label="item.label">
              <el-radio-group v-model="answers[item.key]" size="small">
                <el-radio-button :value="true">正常</el-radio-button>
                <el-radio-button :value="false">异常</el-radio-button>
              </el-radio-group>
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="异常摘要"><el-input v-model="checkForm.issue_description" type="textarea" :rows="2" /></el-form-item>
      </el-form>
      <template #footer><el-button @click="showAddDialog = false">取消</el-button><el-button @click="handleSaveCheck" :loading="saving" type="primary">保存</el-button></template>
    </el-dialog>
  </AppPage>
</template>

<script setup lang="ts">
import { useAuthStore } from '@/stores/auth'
import { useRoute } from 'vue-router'
import { computed, ref, reactive, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import {
  getAerialSafetyChecks,
  createAerialSafetyCheck,
  getAerialLedgers, getAerialLedger,
  type AerialLedger,
  type AerialSafetyCheck,
} from '@/api/aerial'
import { getErrorMessage } from '@/utils/error'
import { AppPage, DataTableShell, PageHeader, PageToolbar, StatePanel } from '@/components/ui'

const loading = ref(false); const saving = ref(false); const showAddDialog = ref(false)
const selectedLedgerId = ref('')
const ledgerOptions = ref<AerialLedger[]>([])
const checks = ref<AerialSafetyCheck[]>([])
const loadError = ref('')
const tableState = computed(() => {
  if (loading.value) return 'loading'
  if (loadError.value) return 'error'
  if (!selectedLedgerId.value || !checks.value.length) return 'empty'
  return 'ready'
})

const checkItems = [
  { key: 'vehicle_appearance_ok', label: '车辆外观' }, { key: 'tire_ok', label: '轮胎' },
  { key: 'brake_ok', label: '刹车' }, { key: 'light_ok', label: '灯光' },
  { key: 'hydraulic_system_ok', label: '液压系统' }, { key: 'outriggers_ok', label: '支腿' },
  { key: 'platform_ok', label: '作业平台' }, { key: 'safety_belt_ok', label: '安全带' },
  { key: 'warning_equipment_ok', label: '警示设备' }, { key: 'extinguisher_ok', label: '灭火器' },
  { key: 'documents_ok', label: '证件有效' }, { key: 'weather_ok', label: '天气适宜' },
  { key: 'site_risk_ok', label: '现场安全' },
]

const route = useRoute()
const auth = useAuthStore()
const current = ref<AerialLedger>()
const answers = ref<Record<string, boolean>>({})
const checkForm = reactive({ check_type: 'before_work', issue_description: '' })

async function selectLedger(id: string) {
  const ledger = await getAerialLedger(id)
  if (selectedLedgerId.value !== id) return
  current.value = ledger
  ledgerOptions.value = [ledger]
  await loadChecks()
}

onMounted(async () => {
  if (typeof route.query.ledger !== 'string') return
  selectedLedgerId.value = route.query.ledger
  try { await selectLedger(selectedLedgerId.value) }
  catch (error) { ElMessage.error(getErrorMessage(error)) }
})

async function openCheck() {
  try {
    const id = selectedLedgerId.value
    await selectLedger(id)
    if (selectedLedgerId.value !== id || loadError.value) return
    answers.value = {}
    checkForm.check_type = checks.value.some(c => c.check_type === 'before_work' && c.check_result === 'passed') ? 'after_work' : 'before_work'
    checkForm.issue_description = ''
    showAddDialog.value = true
  } catch (error) { ElMessage.error(getErrorMessage(error)) }
}

async function searchLedgers(query: string) {
  if (!query) return
  try { const res = await getAerialLedgers({ keyword: query, page_size: 20 }); ledgerOptions.value = res.items || [] } catch {}
}

async function loadChecks() {
  if (!selectedLedgerId.value) return
  loading.value = true; loadError.value = ''
  try { checks.value = await getAerialSafetyChecks({ ledger_id: selectedLedgerId.value }) || [] }
  catch (error: unknown) { loadError.value = getErrorMessage(error); ElMessage.error(loadError.value) } finally { loading.value = false }
}

async function handleSaveCheck() {
  const ledger = current.value
  if (!ledger || saving.value) return
  if (checkItems.some(item => answers.value[item.key] === undefined)) return ElMessage.warning('请逐项完成检查')
  if (Object.values(answers.value).includes(false) && !checkForm.issue_description.trim()) return ElMessage.warning('请填写异常摘要')
  saving.value = true
  try {
    await createAerialSafetyCheck({ ...checkForm, ...answers.value, ledger_id: ledger.id,
      expected_assignment: [ledger.aerial_vehicle_id, ledger.personnel_id, ledger.work_date, ledger.plate_number ?? null] })
    ElMessage.success('检查记录已保存'); showAddDialog.value = false; loadChecks()
  } catch (error: unknown) { ElMessage.error(getErrorMessage(error)) } finally { saving.value = false }
}
</script>
