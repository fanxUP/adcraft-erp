<template>
  <AppPage class="page">
    <PageHeader
      :title="contract ? `合同详情 · ${contract.contract_no}` : '合同详情'"
      :description="contract?.customer_name ? `客户：${contract.customer_name}` : '查看合同金额、项目与收款关联'"
    >
      <template #actions>
        <el-button text @click="$router.push('/contracts')">
          <el-icon><ArrowLeft /></el-icon> 返回
        </el-button>
        <el-button v-if="contract?.contract_type === '框架合同' && contract.customer_id &&
          auth.canAll(['contract:read','contract:update','order:create','order:read','order:view_price','order_item:view_price'])"
          type="primary" @click="$router.push({name:'OrderCreate',query:{framework:contract.id}})">合同下建单</el-button>
        <el-button v-if="contract" type="primary" plain @click="openEditContract">编辑合同</el-button>
      </template>
    </PageHeader>

    <StatePanel
      v-if="loadError && !contract"
      state="error"
      action-label="重试"
      @action="reload"
    />

    <div v-else-if="contract">

    <!-- 合同信息 -->
    <el-card class="info-card">
      <template #header><span>合同信息</span></template>
      <el-descriptions :column="2" border v-loading="loadingContract">
        <el-descriptions-item label="合同编号">{{ contract?.contract_no || '-' }}</el-descriptions-item>
        <el-descriptions-item label="客户名称">{{ contract?.customer_name || '-' }}</el-descriptions-item>
        <el-descriptions-item label="合同类型">{{ contract?.contract_type || "框架合同" }}</el-descriptions-item>
        <el-descriptions-item label="状态">
          <StatusTag v-if="contract" :status="contract.status_view || contract.status" size="sm" />
        </el-descriptions-item>
        <el-descriptions-item label="合同金额">{{ formatMoney(contract?.total_amount) }}</el-descriptions-item>
        <el-descriptions-item label="已收金额">{{ formatMoney(contract?.paid_amount) }}</el-descriptions-item>
        <el-descriptions-item label="未收金额">
          <span :class="{ 'text-danger': (contract?.unpaid_amount || 0) > 0 }">{{ formatMoney(contract?.unpaid_amount) }}</span>
        </el-descriptions-item>
        <el-descriptions-item label="签约日期">{{ formatDate(contract?.sign_date) || '-' }}</el-descriptions-item>
        <el-descriptions-item label="生效日期">{{ formatDate(contract?.start_date) || '-' }}</el-descriptions-item>
        <el-descriptions-item label="结束日期">{{ formatDate(contract?.end_date) || '-' }}</el-descriptions-item>
        <el-descriptions-item label="我方签约人">{{ contract?.our_signatory || '-' }}</el-descriptions-item>
        <el-descriptions-item label="客户签约人">{{ contract?.customer_signatory || '-' }}</el-descriptions-item>
        <el-descriptions-item label="条款内容" :span="2">
          <pre v-if="contract?.content" style="white-space: pre-wrap; margin: 0;">{{ contract.content }}</pre>
          <span v-else>-</span>
        </el-descriptions-item>
        <el-descriptions-item label="合同原件" :span="2">
          <el-button
            v-if="contract?.attachment_name && contract"
            link
            type="primary"
            @click="handleDownloadContract"
          >
            {{ contract.attachment_name }}
          </el-button>
          <span v-else>-</span>
        </el-descriptions-item>
        <el-descriptions-item label="备注" :span="2">{{ contract?.remark || '-' }}</el-descriptions-item>
      </el-descriptions>
    </el-card>

    <!-- 项目列表 -->
    <el-card class="project-card">
      <template #header>
        <div class="card-header">
          <span>项目列表</span>
          <el-button size="small" @click="openAddProject" type="danger">添加项目</el-button>
        </div>
      </template>

      <el-table :data="projects" v-loading="loadingProjects" stripe>
        <el-table-column label="关联编号" width="180">
          <template #default="{ row }">
            {{ row.orders?.[0]?.order_no || '-' }}
          </template>
        </el-table-column>
        <el-table-column label="部门/科室" width="130">
          <template #default="{ row }">
            {{ row.department || row.orders?.[0]?.department || '-' }}
          </template>
        </el-table-column>
        <el-table-column prop="project_name" label="项目名称" min-width="160" />
        <el-table-column label="已收金额" width="120" align="right">
          <template #default="{ row }">{{ formatMoney(row.paid_amount) }}</template>
        </el-table-column>
        <el-table-column label="未收金额" width="120" align="right">
          <template #default="{ row }">
            <span :class="{ 'text-danger': (row.unpaid_amount || 0) > 0 }">{{ formatMoney(row.unpaid_amount) }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="remark" label="备注" min-width="120" show-overflow-tooltip />
        <el-table-column label="附件" width="100">
          <template #default="{ row }">
            <el-button
              v-if="row.attachment_name"
              link
              type="primary"
              @click="handleDownloadProject(row)"
            >
              下载
            </el-button>
            <span v-else>-</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="140" fixed="right">
          <template #default="{ row }">
            <el-button text type="primary" size="small" @click="openEditProject(row)">编辑</el-button>
            <el-button text type="danger" size="small" @click="handleDeleteProject(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>

      <el-pagination
        v-if="projectTotal > 0"
        v-model:current-page="projectPage"
        v-model:page-size="projectPageSize"
        :page-sizes="[10, 20, 50]"
        :total="projectTotal"
        layout="total, sizes, prev, pager, next"
        style="margin-top:16px; justify-content:flex-end"
        @change="fetchProjects"
      />
    </el-card>

    </div>

    <!-- 编辑合同对话框 -->
    <el-dialog v-model="editVisible" title="编辑框架合同" width="960px" :close-on-click-modal="false" @closed="resetEditForm">
      <el-form :model="editForm" label-position="right" label-width="120px">
        <el-form-item label="客户" required>
          <el-select v-model="editForm.customer_id" placeholder="请选择客户" filterable style="width:100%">
            <el-option v-for="c in customerOptions" :key="c.id" :label="c.name" :value="c.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="合同名称">
          <el-input v-model="editForm.project_name" placeholder="合同名称" />
        </el-form-item>
        <el-form-item label="签约日期">
          <el-date-picker v-model="editForm.sign_date" type="date" style="width:100%" value-format="YYYY-MM-DD" />
        </el-form-item>
        <el-form-item label="生效日期">
          <el-date-picker v-model="editForm.start_date" type="date" style="width:100%" value-format="YYYY-MM-DD" @change="onStartDateChange" />
        </el-form-item>
        <el-form-item label="结束日期">
          <el-date-picker v-model="editForm.end_date" type="date" style="width:100%" value-format="YYYY-MM-DD" />
        </el-form-item>
        <el-form-item label="我方签约人">
          <el-input v-model="editForm.our_signatory" />
        </el-form-item>
        <el-form-item label="客户签约人">
          <el-input v-model="editForm.customer_signatory" />
        </el-form-item>
        <el-form-item label="条款内容">
          <el-input v-model="editForm.content" type="textarea" :rows="3" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="editForm.remark" type="textarea" :rows="2" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editVisible = false">取消</el-button>
        <el-button :loading="editSaving" @click="saveEdit" type="primary">保存</el-button>
      </template>
    </el-dialog>

    <!-- 添加/编辑项目对话框 -->
    <el-dialog v-model="projectVisible" :title="projectEditingId ? '编辑项目' : '添加项目'" width="960px" :close-on-click-modal="false" @closed="resetProjectForm">
      <el-form :model="projectForm" label-position="right" label-width="120px">
        <el-form-item label="客户">
          <el-input :model-value="contract?.customer_name" disabled />
        </el-form-item>
        <el-form-item label="部门/科室">
          <el-input v-model="projectForm.department" placeholder="部门/科室" />
        </el-form-item>
        <el-form-item label="项目名称" required>
          <el-select v-model="projectForm.project_name" placeholder="选择或输入项目名称" filterable allow-create style="width:100%">
            <el-option v-for="n in availableProjectNames" :key="n" :label="n" :value="n" />
          </el-select>
        </el-form-item>
        <el-form-item label="项目金额">
          <el-input-number v-model="projectForm.project_amount" :min="0" :precision="2" style="width:100%" />
        </el-form-item>
        <el-form-item label="关联订单" >
          <el-select v-model="projectForm.resource_id" filterable clearable style="width:100%" popper-style="width: auto;" @change="onResourceSelect">
            <el-option v-for="r in allResources" :key="r.id" :label="`${r.doc_no} — ${r.department || '-'} — ${r.project_name} — ${formatMoney(r.total_amount)}`" :value="r.id">
              <span style="white-space: nowrap;">【订单】 {{ r.doc_no }} — {{ r.department || '-' }} — {{ r.project_name }} — {{ formatMoney(r.total_amount) }}</span>
            </el-option>
          </el-select>
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="projectForm.remark" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item label="附件">
          <el-upload
            :auto-upload="false"
            :limit="1"
            :on-change="onProjectAttChange"
            :on-remove="onProjectAttRemove"
            :file-list="projectAttFileList"
            accept=".pdf,.doc,.docx,.jpg,.jpeg,.png"
          >
            <el-button plain>选择文件</el-button>
          </el-upload>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="projectVisible = false">取消</el-button>
        <el-button :loading="projectSaving" @click="saveProject" type="primary">保存</el-button>
      </template>
    </el-dialog>
  </AppPage>
</template>

<script setup lang="ts">
import { useAuthStore } from '@/stores/auth'
const auth = useAuthStore()
import { formatDate, addYears } from '@/utils/datetime'
import { formatMoney } from '@/utils/format'
import { ref, reactive, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { downloadContractAttachment, getContract, updateContract } from '@/api/contracts'
import {
  getContractProject, getContractProjects,
  createContractProject, updateContractProject, deleteContractProject,
  uploadContractProjectAttachment, deleteContractProjectAttachment,
  downloadContractProjectAttachment, getAvailableResources,
} from '@/api/framework-contracts'
import { getCustomers } from '@/api/customers'
import { downloadBlob } from '@/utils/download'
import type {
  ContractDetailResponse,
  FrameworkContractProjectDetailResponse,
  ContractResourceItem,
} from '@/types/api'
import { AppPage, PageHeader, StatePanel, StatusTag } from '@/components/ui'

const route = useRoute()
const contractId = route.params.id as string

// ── 合同信息 ──
const loadingContract = ref(false)
const contract = ref<ContractDetailResponse | null>(null)
const loadError = ref(false)

async function loadContract() {
  loadingContract.value = true
  loadError.value = false
  try {
    contract.value = await getContract(contractId)
  } catch {
    loadError.value = true
  } finally { loadingContract.value = false }
}

function reload() {
  void Promise.all([loadContract(), fetchProjects()])
}

async function handleDownloadContract() {
  if (!contract.value?.attachment_name) return
  const blob = await downloadContractAttachment(contract.value.id)
  downloadBlob(blob, contract.value.attachment_name)
}

async function handleDownloadProject(row: FrameworkContractProjectDetailResponse) {
  if (!row.attachment_name) return
  const blob = await downloadContractProjectAttachment(row.id)
  downloadBlob(blob, row.attachment_name)
}

// ── 项目列表 ──
const loadingProjects = ref(false)
const projects = ref<FrameworkContractProjectDetailResponse[]>([])
const projectTotal = ref(0)
const projectPage = ref(1)
const projectPageSize = ref(20)

async function fetchProjects() {
  loadingProjects.value = true
  try {
    const data = await getContractProjects(contractId, { page: projectPage.value, page_size: projectPageSize.value })
    projects.value = data.items
    projectTotal.value = data.total
  } finally { loadingProjects.value = false }
}

async function handleDeleteProject(row: FrameworkContractProjectDetailResponse) {
  try {
    await ElMessageBox.confirm('确定删除该项目？', '提示', { type: 'warning' })
    await deleteContractProject(row.id)
    ElMessage.success('已删除')
    fetchProjects()
    loadContract()
  } catch { /* canceled */ }
}

// ── 编辑合同 ──
const editVisible = ref(false)
const editSaving = ref(false)
const customerOptions = ref<{ id: string; name: string }[]>([])

const editForm = reactive({
  customer_id: '',
  project_name: '',
  sign_date: null as string | null,
  start_date: null as string | null,
  end_date: null as string | null,
  our_signatory: '',
  customer_signatory: '',
  content: '',
  remark: '',
})

function resetEditForm() {
  Object.assign(editForm, {
    customer_id: '', project_name: '', sign_date: null, start_date: null, end_date: null,
    our_signatory: '', customer_signatory: '', content: '', remark: '',
  })
}

async function loadCustomersForEdit() {
  try {
    const data = await getCustomers({ page_size: 200 })
    customerOptions.value = (data.items as { id: string; name: string }[]).map(c => ({ id: c.id, name: c.name }))
  } catch { /* ignore */ }
}

// 选择生效日期后自动填充结束日期 = 生效日期 + 1 年（已有结束日期则不覆盖）
function onStartDateChange(val: string | null) {
  if (!val) return
  if (!editForm.end_date) {
    editForm.end_date = addYears(val, 1)
  }
}

function openEditContract() {
  if (!contract.value) return
  editForm.customer_id = contract.value.customer_id
  editForm.project_name = contract.value.project_name || ''
  editForm.sign_date = contract.value.sign_date || null
  editForm.start_date = contract.value.start_date || null
  editForm.end_date = contract.value.end_date || null
  editForm.our_signatory = contract.value.our_signatory || ''
  editForm.customer_signatory = contract.value.customer_signatory || ''
  editForm.content = contract.value.content || ''
  editForm.remark = contract.value.remark || ''
  loadCustomersForEdit()
  editVisible.value = true
}

async function saveEdit() {
  if (!editForm.customer_id) { ElMessage.warning('请选择客户'); return }
  editSaving.value = true
  try {
    const customer = customerOptions.value.find(c => c.id === editForm.customer_id)
    await updateContract(contractId, {
      customer_id: editForm.customer_id,
      customer_name: customer?.name || '',
      project_name: editForm.project_name || null,
      sign_date: editForm.sign_date || null,
      start_date: editForm.start_date || null,
      end_date: editForm.end_date || null,
      our_signatory: editForm.our_signatory || null,
      customer_signatory: editForm.customer_signatory || null,
      content: editForm.content || null,
      remark: editForm.remark || null,
    })
    ElMessage.success('已更新')
    editVisible.value = false
    loadContract()
  } catch { /* handled */ } finally { editSaving.value = false }
}

// ── 添加/编辑项目 ──
const projectVisible = ref(false)
const projectSaving = ref(false)
const projectEditingId = ref('')

const projectForm = reactive({
  department: '',
  project_name: '',
  project_amount: 0,
  resource_id: '' as string,
  resource_type: '' as string,
  remark: '',
})

const allResources = ref<ContractResourceItem[]>([])
const availableProjectNames = ref<string[]>([])
const pendingProjectAtt = ref<File | null>(null)
const projectAttFileList = ref<{ name: string; url?: string }[]>([])
const existingProjectAtt = ref<{ path?: string; name?: string }>({})

function onProjectAttChange(file: { raw?: File }) { pendingProjectAtt.value = file.raw ?? null }
function onProjectAttRemove() { pendingProjectAtt.value = null }

function onResourceSelect(val: string) {
  if (!val) { projectForm.resource_type = ''; return }
  const r = allResources.value.find(r => r.id === val)
  if (r) {
    projectForm.resource_type = r.doc_type || ''
    if (!projectForm.project_name) projectForm.project_name = r.project_name
    if (!projectForm.project_amount) projectForm.project_amount = r.total_amount || 0
    if (!projectForm.department) projectForm.department = r.department || ''
  }
}

function resetProjectForm() {
  Object.assign(projectForm, { department: '', project_name: '', project_amount: 0, resource_id: '', resource_type: '', remark: '' })
  pendingProjectAtt.value = null
  projectAttFileList.value = []
  existingProjectAtt.value = {}
  projectEditingId.value = ''
}

async function loadAvailableResources() {
  if (!contract.value) return
  try {
    const data = await getAvailableResources(
      contract.value.customer_id,
      contractId,
      projectEditingId.value || undefined  // 编辑时传递当前项目ID
    )
    // 只加载订单资源
    const merged: ContractResourceItem[] = []
    for (const o of data.orders || []) merged.push({ ...o, doc_type: 'order' })
    allResources.value = merged
    availableProjectNames.value = data.project_names || []
  } catch { /* ignore */ }
}

async function openAddProject() {
  resetProjectForm()
  await loadAvailableResources()
  projectVisible.value = true
}

async function openEditProject(row: FrameworkContractProjectDetailResponse) {
  resetProjectForm()
  projectEditingId.value = row.id
  const detail = await getContractProject(row.id).catch(() => null)
  if (!detail) return
  projectForm.department = detail.department || ''
  projectForm.project_name = detail.project_name
  projectForm.project_amount = detail.project_amount
  // 合并已有关联资源
  const existingResources: ContractResourceItem[] = []
  for (const o of detail.orders || []) existingResources.push({ ...o, doc_type: 'order' })
  projectForm.resource_id = existingResources[0]?.id || ''
  projectForm.resource_type = existingResources[0]?.doc_type || ''
  projectForm.remark = detail.remark || ''
  existingProjectAtt.value = { path: detail.attachment_path, name: detail.attachment_name }
  if (detail.attachment_name) {
    projectAttFileList.value = [{ name: detail.attachment_name }]
  }
  await loadAvailableResources()
  // 编辑时把已关联但不在 allResources 中的资源加回来（去重）
  const existingIds = new Set(allResources.value.map(r => r.id))
  if (detail.orders) {
    for (const o of detail.orders) {
      if (!existingIds.has(o.id)) {
        allResources.value.push({ ...o, doc_type: 'order' } as ContractResourceItem)
        existingIds.add(o.id)
      }
    }
  }
  projectVisible.value = true
}

async function saveProject() {
  if (!projectForm.project_name) { ElMessage.warning('请输入项目名称'); return }
  if (!contract.value) return
  projectSaving.value = true
  try {
    const payload = {
      contract_id: contractId,
      customer_id: contract.value.customer_id,
      customer_name: contract.value.customer_name,
      department: projectForm.department || null,
      project_name: projectForm.project_name,
      project_amount: projectForm.project_amount || 0,
      order_ids: projectForm.resource_id ? [projectForm.resource_id] : [],
      remark: projectForm.remark || null,
    }
    let project: FrameworkContractProjectDetailResponse
    if (projectEditingId.value) {
      project = await updateContractProject(projectEditingId.value, {
        department: payload.department,
        project_name: payload.project_name,
        project_amount: payload.project_amount,
        order_ids: projectForm.resource_id ? [projectForm.resource_id] : [],
        remark: payload.remark,
      })
      if (pendingProjectAtt.value) {
        await uploadContractProjectAttachment(project.id, pendingProjectAtt.value)
      } else if (projectAttFileList.value.length === 0 && existingProjectAtt.value.path) {
        await deleteContractProjectAttachment(project.id)
      }
    } else {
      project = await createContractProject(contractId, payload)
      if (pendingProjectAtt.value) {
        await uploadContractProjectAttachment(project.id, pendingProjectAtt.value)
      }
    }
    ElMessage.success(projectEditingId.value ? '已更新' : '已添加')
    projectVisible.value = false
    fetchProjects()
    loadContract()
  } catch { /* handled */ } finally { projectSaving.value = false }
}

onMounted(() => {
  loadContract()
  fetchProjects()
})
</script>

<style scoped>
.info-card { margin-bottom: 16px; }
.project-card { margin-bottom: 16px; }
.card-header { display: flex; justify-content: space-between; align-items: center; }
.text-danger { color: var(--el-color-danger); font-weight: 500; }
</style>
