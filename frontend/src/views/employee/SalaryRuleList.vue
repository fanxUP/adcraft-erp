<template>
  <AppPage flush>
    <template #header><PageHeader title="工资标准" description="维护员工工资标准、社保金额和生效日期。">
      <template #actions><div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
        <el-select v-model="fEmp" placeholder="全部员工" clearable filterable style="width:200px">
          <el-option v-for="e in employees" :key="e.id" :label="e.name+' ('+e.employee_no+')'" :value="e.id" />
        </el-select>
        <el-select v-model="fDept" placeholder="部门筛选" clearable style="width:130px">
          <el-option v-for="d in DEPTS" :key="d.value" :label="d.label" :value="d.value" />
        </el-select>
        <el-button @click="fetchData" type="primary">刷新</el-button>
        <el-button v-if="auth.can('salary:calculate')" @click="openBatchEdit">批量设置</el-button>
      </div></template>
    </PageHeader></template>
    <HrSectionNav group="salary" />

    <el-card shadow="never" style="margin-bottom:16px">
      <template #header>
        <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap">
          <div><strong>外勤补贴、提成与出车规则草案</strong><div style="font-size:12px;color:var(--ad-text-secondary);margin-top:4px">规则须由另一名薪资授权人复核；本阶段只保存规则草案，审核通过仍保持停用，不参与工资自动计算。</div></div>
          <el-button v-if="auth.can('salary:calculate')" type="primary" @click="openOperationRule()">新增规则草案</el-button>
        </div>
      </template>
      <el-table :data="operationRules" stripe size="small" v-loading="operationLoading">
        <el-table-column label="规则类型" width="140"><template #default="{ row }">{{ operationTypeLabel(row.rule_type) }}</template></el-table-column>
        <el-table-column prop="name" label="名称" min-width="150" />
        <el-table-column label="方式" width="115"><template #default="{ row }">{{ operationMethodLabel(row.calculation_method, row.amount, row.rate) }}</template></el-table-column>
        <el-table-column prop="effective_from" label="生效日" width="110" />
        <el-table-column label="复核状态" width="120"><template #default="{ row }"><el-tag :type="operationStatusType(row.review_status)" size="small">{{ operationStatusLabel(row.review_status) }}</el-tag></template></el-table-column>
        <el-table-column label="自动核算" width="110"><template #default><el-tag type="info" size="small">停用</el-tag></template></el-table-column>
        <el-table-column prop="review_reason" label="复核说明" min-width="180" show-overflow-tooltip />
        <el-table-column label="操作" width="190" fixed="right">
          <template #default="{ row }">
            <el-button v-if="auth.can('salary:calculate') && ['draft','rejected'].includes(row.review_status)" link type="primary" size="small" @click="openOperationRule(row)">修正</el-button>
            <el-button v-if="auth.can('salary:calculate') && ['draft','rejected'].includes(row.review_status)" link type="primary" size="small" @click="submitOperationRule(row)">提交复核</el-button>
            <el-button v-if="auth.can('salary:calculate') && row.review_status === 'pending_review'" link type="success" size="small" @click="reviewOperationRule(row, 'approved')">通过</el-button>
            <el-button v-if="auth.can('salary:calculate') && row.review_status === 'pending_review'" link type="danger" size="small" @click="reviewOperationRule(row, 'rejected')">退回</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-if="!operationLoading && !operationRules.length" description="暂无规则草案；新增的规则默认停用" :image-size="56" />
    </el-card>

    <el-alert title="调整工资标准会按生效日期新增版本，原标准保留；同一员工同一生效日期不可重复，已核算工资使用保存的快照。" type="info" :closable="false" style="margin-bottom:12px" />
    <!-- 汇总 -->
    <el-row :gutter="16" style="margin-bottom:16px">
      <el-col :span="8"><el-card shadow="never" body-style="padding:16px"><div style="text-align:center"><div style="font-size:28px;font-weight:700;color:var(--el-color-primary)">{{setRows.length}}</div><div style="font-size:13px;color:var(--ad-text-secondary);margin-top:4px">已设置规则人数</div></div></el-card></el-col>
      <el-col :span="8"><el-card shadow="never" body-style="padding:16px"><div style="text-align:center"><div style="font-size:28px;font-weight:700;color:var(--el-color-success)">{{totalBase.toFixed(2)}}</div><div style="font-size:13px;color:var(--ad-text-secondary);margin-top:4px">月工资标准合计/月</div></div></el-card></el-col>
      <el-col :span="8"><el-card shadow="never" body-style="padding:16px"><div style="text-align:center"><div style="font-size:28px;font-weight:700;color:var(--el-color-danger)">{{totalDeduction.toFixed(2)}}</div><div style="font-size:13px;color:var(--ad-text-secondary);margin-top:4px">社保金额合计/月</div></div></el-card></el-col>
    </el-row>

    <!-- 工资标准表 -->
    <div class="sheet-wrapper" :style="{ maxHeight: 'calc(100vh - 320px)' }">
      <table class="rule-sheet" v-if="list.length">
        <thead>
          <tr>
            <th class="col-sm">#</th>
            <th v-for="c in sortableCols" :key="c.key" :class="[c.cls, 'sortable', { 'sort-active': sortKey === c.key }]" @click="setSort(c.key)">
              {{ c.label }}<span v-if="sortKey === c.key" class="sort-arrow">{{ sortDir === 'asc' ? '▲' : '▼' }}</span>
            </th>
            <th class="col-op">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(row, i) in sortedList" :key="row.id">
            <td class="cell-center">{{ i + 1 }}</td>
            <td>{{ row.employee_no || '-' }}</td>
            <td class="cell-name">{{ row.employee_name || '-' }}</td>
            <td>{{ deptLabel(row.employee_id) }}</td>
            <td class="cell-date">{{ row.effective_date }}</td>
            <td class="cell-num"><strong>{{ fmt(row.base_salary) }}</strong></td>
            <td class="cell-num deduction">{{ fmt(row.social_insurance) }}</td>
            <td class="cell-op">
              <el-button text type="primary" size="small" @click="openHistory(row)">版本</el-button>
              <template v-if="row.id">
                <el-button v-if="auth.can('salary:calculate')" text type="primary" size="small" @click="openEdit(row)">调整标准</el-button>
                <el-button v-if="auth.can('salary:calculate')" text type="danger" size="small" @click="handleDelete(row)">删除</el-button>
              </template>
              <el-button v-else-if="auth.can('salary:calculate')" text type="primary" size="small" @click="openAdd(row)">设置</el-button>
            </td>
          </tr>
        </tbody>
      </table>
      <el-empty v-else description="暂无数据，请先设置员工工资标准" :image-size="80" />
    </div>

    <!-- 编辑 Dialog -->
    <el-dialog v-model="showHistory" :title="historyName + ' · 工资标准版本'" width="min(650px,94vw)">
      <el-table :data="historyRows" stripe>
        <el-table-column prop="effective_date" label="生效日期" />
        <el-table-column prop="base_salary" label="月工资标准" />
        <el-table-column prop="social_insurance" label="社保金额" />
        <el-table-column prop="remark" label="备注" />
      </el-table>
    </el-dialog>
    <el-dialog v-model="showDialog" :title="'工资标准 - ' + form.employee_name" width="760px" top="3vh" :close-on-click-modal="false">
      <el-form :model="form" label-width="110px" label-position="top" style="display:grid;grid-template-columns:1fr 1fr;gap:0 20px">
        <el-form-item label="员工" v-if="!isEditing"><el-select v-model="form.employee_id" filterable style="width:100%"><el-option v-for="e in employees" :key="e.id" :label="e.name+' ('+e.employee_no+')'" :value="e.id" /></el-select></el-form-item>
        <el-form-item label="生效日期" required><el-date-picker v-model="form.effective_date" type="date" value-format="YYYY-MM-DD" style="width:100%" /></el-form-item>
        <el-form-item label="月工资标准 (元)"><el-input-number v-model="form.base_salary" :min="0" :precision="2" style="width:100%" /></el-form-item>
        <el-form-item label="社保金额 (元)"><el-input-number v-model="form.social_insurance" :min="0" :precision="2" style="width:100%" /></el-form-item>
        <el-form-item label="备注" style="grid-column:1/3"><el-input v-model="form.remark" type="textarea" :rows="2" /></el-form-item>
      </el-form>
      <template #footer><el-button @click="showDialog=false">取消</el-button><el-button v-if="auth.can('salary:calculate')" @click="handleSave" :loading="saving" type="primary">保存</el-button></template>
    </el-dialog>

    <!-- 批量设置 Dialog -->
    <el-dialog v-model="showBatchDialog" title="批量设置工资标准" width="560px" :close-on-click-modal="false">
      <el-form :model="batchForm" label-width="100px">
        <el-form-item label="适用员工" required>
          <el-select v-model="batchForm.employee_ids" multiple filterable style="width:100%" placeholder="选择需要设置规则的员工">
            <el-option v-for="e in employees" :key="e.id" :label="e.name+' ('+e.employee_no+')'" :value="e.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="生效日期" required>
          <el-date-picker v-model="batchForm.effective_date" type="date" value-format="YYYY-MM-DD" style="width:100%" />
        </el-form-item>
        <el-divider>统一设置以下标准（留空则不修改）</el-divider>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px">
          <el-form-item label="月工资标准"><el-input-number v-model="batchForm.base_salary" :min="0" :precision="2" style="width:100%" /></el-form-item>
          <el-form-item label="社保金额"><el-input-number v-model="batchForm.social_insurance" :min="0" :precision="2" style="width:100%" /></el-form-item>
        </div>
      </el-form>
      <template #footer><el-button @click="showBatchDialog=false">取消</el-button><el-button v-if="auth.can('salary:calculate')" @click="handleBatchSave" :loading="batchSaving" type="primary">批量保存</el-button></template>
    </el-dialog>

    <el-dialog v-model="operationDialog" :title="operationEditingId ? '修正外勤计薪规则草案' : '新增外勤计薪规则草案'" width="620px" :close-on-click-modal="false">
      <el-alert title="草案复核通过后仍不会改动工资结果。自动计薪须在后续接入已确认的考勤、作业和财务依据后另行启用。" type="warning" :closable="false" style="margin-bottom:14px" />
      <el-form :model="operationForm" label-position="top">
        <el-form-item label="规则类型" required><el-select v-model="operationForm.rule_type" style="width:100%"><el-option label="高空作业补贴" value="aerial_allowance" /><el-option label="作业提成" value="commission" /><el-option label="出车补贴" value="dispatch_allowance" /></el-select></el-form-item>
        <el-form-item label="规则名称" required><el-input v-model="operationForm.name" maxlength="128" /></el-form-item>
        <el-form-item label="计算方式" required><el-select v-model="operationForm.calculation_method" style="width:100%"><el-option label="固定金额" value="fixed" /><el-option label="按趟金额" value="per_trip" /><el-option label="按比例" value="percentage" /></el-select></el-form-item>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px">
          <el-form-item v-if="operationForm.calculation_method !== 'percentage'" label="金额（元）" required><el-input-number v-model="operationForm.amount" :min="0.01" :precision="2" style="width:100%" /></el-form-item>
          <el-form-item v-else label="比例（%）" required><el-input-number v-model="operationForm.rate" :min="0.0001" :max="100" :precision="4" style="width:100%" /></el-form-item>
          <el-form-item label="月封顶（元）"><el-input-number v-model="operationForm.monthly_cap" :min="0" :precision="2" style="width:100%" /></el-form-item>
          <el-form-item label="生效日期" required><el-date-picker v-model="operationForm.effective_from" type="date" value-format="YYYY-MM-DD" style="width:100%" /></el-form-item>
          <el-form-item label="结束日期"><el-date-picker v-model="operationForm.effective_to" type="date" value-format="YYYY-MM-DD" clearable style="width:100%" /></el-form-item>
        </div>
        <el-form-item label="政策依据与说明" required><el-input v-model="operationForm.reason" type="textarea" :rows="3" maxlength="2000" show-word-limit /></el-form-item>
      </el-form>
      <template #footer><el-button @click="operationDialog=false">取消</el-button><el-button type="primary" :loading="operationSaving" @click="saveOperationRule">保存停用草案</el-button></template>
    </el-dialog>
  </AppPage>
</template>

<script setup lang="ts">
import { useDepartments } from '@/composables/useDepartments'
import { useAuthStore } from '@/stores/auth'
import HrSectionNav from '@/components/hr/HrSectionNav.vue'
const auth = useAuthStore()

import { ref, computed, onMounted } from "vue"
import {
  getSalaryRules, type SalaryRuleItem, createSalaryRule, deleteSalaryRule,
  getSalaryOperationRules, createSalaryOperationRule, submitSalaryOperationRule,
  reviewSalaryOperationRule, updateSalaryOperationRule, type SalaryOperationRuleItem, type SalaryOperationRuleDraft,
  type SalaryOperationRuleMethod, type SalaryOperationRuleType,
} from "@/api/salaryRules"
import { getAttendanceEmployees, type EmployeeOption } from "@/api/attendance"
import { ElMessage, ElMessageBox } from "element-plus"
import { getErrorMessage } from '@/utils/error'
import { AppPage, PageHeader } from "@/components/ui"

const { departmentOptions: DEPTS } = useDepartments()

/* ====== state ====== */
interface RuleRow {
  employee_id: string
  employee_no: string
  employee_name: string
  id?: string
  effective_date: string
  base_salary?: number | null
  social_insurance?: number | null
  remark?: string
}
const allVersions = ref<SalaryRuleItem[]>([])
const showHistory = ref(false)
const historyName = ref('')
const historyRows = ref<SalaryRuleItem[]>([])
function openHistory(row: RuleRow) {
  historyName.value = row.employee_name
  historyRows.value = allVersions.value.filter(r => r.employee_id === row.employee_id)
  showHistory.value = true
}
const list = ref<RuleRow[]>([])
const employees = ref<EmployeeOption[]>([])
const loading = ref(false)
const fEmp = ref("")
const fDept = ref("")
const showDialog = ref(false)
const isEditing = ref(false)
const saving = ref(false)


const initForm = {
  employee_id: "", effective_date: "", base_salary: 0,
  social_insurance: null, remark: "", employee_name: "",
}
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const form = ref<any>({ ...initForm })

/* batch */
const showBatchDialog = ref(false)
const batchSaving = ref(false)
const initBatchForm = {
  employee_ids: [], effective_date: "", base_salary: null, social_insurance: null,
}
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const batchForm = ref<any>({ ...initBatchForm })

const operationRules = ref<SalaryOperationRuleItem[]>([])
const operationLoading = ref(false)
const operationSaving = ref(false)
const operationDialog = ref(false)
const operationEditingId = ref('')
interface OperationRuleForm {
  rule_type: SalaryOperationRuleType
  calculation_method: SalaryOperationRuleMethod
  name: string
  amount: number
  rate: number | null
  monthly_cap: number | null
  effective_from: string
  effective_to: string
  reason: string
}
const initOperationForm = (): OperationRuleForm => ({
  rule_type: 'aerial_allowance',
  name: '',
  calculation_method: 'fixed',
  amount: 0,
  rate: null as number | null,
  monthly_cap: null as number | null,
  effective_from: '',
  effective_to: '',
  reason: '',
})
const operationForm = ref<OperationRuleForm>(initOperationForm())

/* ====== helpers ====== */
const fmt = (v: unknown) => v != null ? Number(v).toFixed(2) : "-"
const deptLabel = (eid: string) => {
  const emp = employees.value.find(e => e.id === eid)
  if (!emp || !emp.department) return "-"
  const d = DEPTS.value.find(d => d.value === emp.department)
  return d ? d.label : emp.department
}

/* ====== sorting ====== */
const sortableCols = [
  { key: "employee_no", label: "工号", cls: "col-emp" },
  { key: "employee_name", label: "姓名", cls: "col-emp" },
  { key: "department", label: "部门", cls: "col-dept" },
  { key: "effective_date", label: "生效日期", cls: "col-date" },
  { key: "base_salary", label: "月工资标准", cls: "col-num" },
  { key: "social_insurance", label: "社保金额", cls: "col-num" },
] as const
const sortKey = ref<string>("employee_no")
const sortDir = ref<"asc" | "desc">("asc")

const sortVal = (row: RuleRow, key: string): string | number => {
  switch (key) {
    case "employee_no": return row.employee_no || ""
    case "employee_name": return row.employee_name || ""
    case "department": return deptLabel(row.employee_id)
    case "effective_date": return row.effective_date || ""
    case "base_salary": return row.base_salary ?? 0
    case "social_insurance": return row.social_insurance ?? 0
    default: return ""
  }
}
function setSort(key: string) {
  if (sortKey.value === key) sortDir.value = sortDir.value === "asc" ? "desc" : "asc"
  else { sortKey.value = key; sortDir.value = "asc" }
}

/* ====== filters / sorted ====== */
const filteredList = computed(() => {
  let rows = list.value
  if (fEmp.value) rows = rows.filter(r => r.employee_id === fEmp.value)
  if (fDept.value) {
    const deptEmps = employees.value.filter(e => e.department === fDept.value).map(e => e.id)
    rows = rows.filter(r => deptEmps.includes(r.employee_id))
  }
  return rows
})
const sortedList = computed(() => {
  if (!sortKey.value) return filteredList.value
  const dir = sortDir.value === "asc" ? 1 : -1
  return [...filteredList.value].sort((a, b) => {
    const va = sortVal(a, sortKey.value), vb = sortVal(b, sortKey.value)
    if (va < vb) return -dir
    if (va > vb) return dir
    return 0
  })
})

/* ====== totals ====== */
const setRows = computed(() => filteredList.value.filter(r => r.id))
const totalBase = computed(() => setRows.value.reduce((s, r) => s + (r.base_salary || 0), 0))
const totalDeduction = computed(() => setRows.value.reduce((s, r) => s + (r.social_insurance || 0), 0))

/* ====== data ====== */
async function fetchData() {
  loading.value = true
  try {
    // 名单（在职员工）+ 规则合并：未设规则员工也展示，操作列显示「设置」
    const rules = []
    for (let page = 1; ; page++) {
      const r = await getSalaryRules({ page, page_size: 100 })
      rules.push(...r.items)
      if (rules.length >= r.total || !r.items.length) break
    }
    allVersions.value = rules
    const ruleMap = new Map<string, typeof rules[number]>()
    const today = new Date().toLocaleDateString('sv-SE')
    for (const rule of rules) if (!ruleMap.has(rule.employee_id) && rule.effective_date <= today) ruleMap.set(rule.employee_id, rule)
    list.value = employees.value.map(e => {
      const rule = ruleMap.get(e.id)
      return {
        employee_id: e.id,
        employee_no: e.employee_no,
        employee_name: e.name,
        id: rule?.id,
        effective_date: rule?.effective_date ?? "",
        base_salary: rule?.base_salary ?? null,
        social_insurance: rule?.social_insurance ?? null,
        remark: rule?.remark ?? "",
      }
    })
  } finally { loading.value = false }
}

async function fetchOperationRules() {
  operationLoading.value = true
  try { operationRules.value = await getSalaryOperationRules() || [] }
  catch (error: unknown) { ElMessage.error(getErrorMessage(error)) }
  finally { operationLoading.value = false }
}

function operationTypeLabel(type: SalaryOperationRuleItem['rule_type']) {
  return { aerial_allowance: '高空作业补贴', commission: '作业提成', dispatch_allowance: '出车补贴' }[type]
}
function operationMethodLabel(method: SalaryOperationRuleItem['calculation_method'], amount: string | number, rate?: string | number | null) {
  if (method === 'percentage') return `按比例 ${Number(rate || 0)}%`
  return `${method === 'per_trip' ? '按趟' : '固定'} ¥${Number(amount || 0).toFixed(2)}`
}
function operationStatusLabel(status: SalaryOperationRuleItem['review_status']) {
  return { draft: '草稿', pending_review: '待复核', approved: '已复核', rejected: '已退回' }[status]
}
function operationStatusType(status: SalaryOperationRuleItem['review_status']) {
  return { draft: 'info', pending_review: 'warning', approved: 'success', rejected: 'danger' }[status]
}

function openOperationRule(row?: SalaryOperationRuleItem) {
  operationEditingId.value = row?.id || ''
  operationForm.value = row ? {
    rule_type: row.rule_type,
    name: row.name,
    calculation_method: row.calculation_method,
    amount: Number(row.amount || 0),
    rate: row.rate == null ? null : Number(row.rate),
    monthly_cap: row.monthly_cap == null ? null : Number(row.monthly_cap),
    effective_from: row.effective_from,
    effective_to: row.effective_to || '',
    reason: row.reason,
  } : initOperationForm()
  operationDialog.value = true
}

async function saveOperationRule() {
  if (!operationForm.value.name.trim() || !operationForm.value.effective_from || !operationForm.value.reason.trim()) {
    ElMessage.warning('请填写规则名称、生效日期和政策依据')
    return
  }
  if (operationForm.value.calculation_method === 'percentage' && !(Number(operationForm.value.rate) > 0)) {
    ElMessage.warning('比例规则须填写大于0且不超过100的比例')
    return
  }
  if (operationForm.value.calculation_method !== 'percentage' && !(operationForm.value.amount > 0)) {
    ElMessage.warning('金额须大于0')
    return
  }
  const draft: SalaryOperationRuleDraft = {
    ...operationForm.value,
    amount: operationForm.value.calculation_method === 'percentage' ? 0 : operationForm.value.amount,
    rate: operationForm.value.calculation_method === 'percentage' ? operationForm.value.rate : null,
    effective_to: operationForm.value.effective_to || null,
  }
  operationSaving.value = true
  try {
    if (operationEditingId.value) await updateSalaryOperationRule(operationEditingId.value, draft)
    else await createSalaryOperationRule(draft)
    ElMessage.success('规则草案已保存，仍为停用状态')
    operationDialog.value = false
    await fetchOperationRules()
  } catch (error: unknown) { ElMessage.error(getErrorMessage(error)) }
  finally { operationSaving.value = false }
}

async function submitOperationRule(row: SalaryOperationRuleItem) {
  try {
    await ElMessageBox.confirm('提交后需由其他薪资授权人复核。审核通过后规则仍保持停用，不参与自动工资计算。', '提交规则复核', { type: 'warning' })
    await submitSalaryOperationRule(row.id)
    ElMessage.success('规则已提交复核')
    await fetchOperationRules()
  } catch (error: unknown) {
    if (error !== 'cancel') ElMessage.error(getErrorMessage(error))
  }
}

async function reviewOperationRule(row: SalaryOperationRuleItem, decision: 'approved' | 'rejected') {
  try {
    const { value } = await ElMessageBox.prompt('填写复核说明', decision === 'approved' ? '复核通过' : '退回修改', { inputType: 'textarea', inputValidator: value => Boolean(value?.trim()) || '请填写复核说明', confirmButtonText: '提交' })
    await reviewSalaryOperationRule(row.id, decision, value)
    ElMessage.success(decision === 'approved' ? '复核通过；规则仍停用' : '已退回草案')
    await fetchOperationRules()
  } catch (error: unknown) {
    if (error !== 'cancel' && error !== 'close') ElMessage.error(getErrorMessage(error))
  }
}

async function loadEmps() { employees.value = (await getAttendanceEmployees()) || [] }

function openEdit(r: RuleRow) {
  isEditing.value = true
  form.value = { ...r, effective_date: new Date().toLocaleDateString('sv-SE'), employee_name: r.employee_name || '' }
  showDialog.value = true
}
function openAdd(r: RuleRow) {
  isEditing.value = false
  form.value = { ...initForm, employee_id: r.employee_id, employee_name: r.employee_name }
  showDialog.value = true
}
async function handleSave() {
  saving.value = true
  try {
    if (!form.value.effective_date) { ElMessage.warning('请选择新标准的生效日期'); return }
    await createSalaryRule(form.value)
    ElMessage.success('新版本已保存，原标准保留')
    showDialog.value = false
    await fetchData()
  } catch (e: unknown) { ElMessage.error((e as { message?: string })?.message || "保存失败") }
  finally { saving.value = false }
}

async function handleDelete(r: RuleRow) {
  if (!r.id) return
  await ElMessageBox.confirm("确定删除此工资标准？", "提示", { type: "warning" })
  await deleteSalaryRule(r.id)
  ElMessage.success("已删除")
  await fetchData()
}

/* batch */
function openBatchEdit() {
  batchForm.value = { ...initBatchForm, effective_date: new Date().toISOString().slice(0, 10) }
  showBatchDialog.value = true
}
async function handleBatchSave() {
  if (!batchForm.value.employee_ids?.length) {
    ElMessage.warning("请选择员工")
    return
  }
  if (!batchForm.value.effective_date) { ElMessage.warning("请选择生效日期"); return }
  batchSaving.value = true
  let ok = 0, fail = 0
  for (const eid of batchForm.value.employee_ids) {
    try {
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const data: any = {
        employee_id: eid,
        effective_date: batchForm.value.effective_date,
      }
      if (batchForm.value.base_salary != null) data.base_salary = batchForm.value.base_salary
      if (batchForm.value.social_insurance != null) data.social_insurance = batchForm.value.social_insurance
      await createSalaryRule(data)
      ok++
    } catch { fail++ }
  }
  showBatchDialog.value = false
  batchSaving.value = false
  ElMessage.success(`批量完成：成功 ${ok} 人${fail ? `，失败 ${fail} 人` : ''}`)
  await fetchData()
}

onMounted(async () => { await loadEmps(); await Promise.all([fetchData(), fetchOperationRules()]) })
</script>

<style scoped>
.sheet-wrapper { overflow-x: auto; overflow-y: auto; border: 1px solid var(--ad-border); border-radius: 4px; background: var(--ad-card); padding-bottom: 14px; }
.rule-sheet { width: 100%; border-collapse: collapse; font-size: 15px; white-space: nowrap; }
.rule-sheet th, .rule-sheet td { border: 1px solid var(--ad-border); padding: 7px 10px; }
.rule-sheet thead th { background: var(--ad-darker); position: sticky; top: 0; z-index: 2; font-weight: 600; color: var(--ad-text); }
.rule-sheet th.sortable { cursor: pointer; user-select: none; }
.rule-sheet th.sortable:hover { color: var(--el-color-primary); }
.rule-sheet th.sort-active { color: var(--el-color-primary); }
.sort-arrow { margin-left: 3px; font-size: 10px; }
.col-sm { width: 40px; text-align: center; }
.col-emp { min-width: 70px; }
.col-dept { width: 75px; text-align: center; }
.col-date { width: 100px; text-align: center; }
.col-num { min-width: 85px; text-align: right; }
.col-op { width: 100px; text-align: center; }
.cell-center { text-align: center; }
.cell-name { font-weight: 600; color: var(--ad-text); }
.cell-date { text-align: center; font-family: "SF Mono", "Courier New", monospace; color: var(--ad-text-secondary); }
.cell-num { text-align: right; font-family: "SF Mono", "Courier New", monospace; color: var(--ad-text-secondary); }
.cell-num.deduction { color: var(--el-color-danger); }
.cell-op { text-align: center; }
</style>
