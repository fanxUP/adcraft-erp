<template>
  <AppPage class="page">
    <PageHeader title="应收管理" description="统一查看客户欠款、收款记录和订单回款状态">
      <template #actions>
        <el-button
          v-if="activeTab === 'payments' && canRegisterInLedger"
          data-ai-target="receivable-register-payment"
          type="primary"
          @click="openLedgerRegistration"
        >
          去银行台账登记
        </el-button>
      </template>
    </PageHeader>

    <el-tabs v-model="activeTab">
      <!-- ===== Tab 1: 客户欠款总览 ===== -->
      <el-tab-pane label="客户欠款总览" name="debt">
        <!-- 统计卡片 -->
        <el-row :gutter="16" style="margin-bottom: 16px">
          <el-col :span="6">
            <el-card shadow="never" class="stat-card">
              <div class="stat-label">业务总金额</div>
              <div class="stat-value">{{ formatMoney(stats.totalOrder) }}</div>
            </el-card>
          </el-col>
          <el-col :span="6">
            <el-card shadow="never" class="stat-card">
              <div class="stat-label">已收金额</div>
              <div class="stat-value text-success">{{ formatMoney(stats.totalPaid) }}</div>
            </el-card>
          </el-col>
          <el-col :span="6">
            <el-card shadow="never" class="stat-card">
              <div class="stat-label">待收欠款</div>
              <div class="stat-value text-danger">{{ formatMoney(stats.totalDebt) }}</div>
            </el-card>
          </el-col>
          <el-col :span="6">
            <el-card shadow="never" class="stat-card">
              <div class="stat-label">客户总数</div>
              <div class="stat-value">{{ debtList.length }} 个</div>
            </el-card>
          </el-col>
        </el-row>

        <!-- 客户欠款表（可展开） -->
        <DataTableShell :state="debtTableState" aria-label="客户欠款总览">
          <template #error><StatePanel state="error" action-label="重试" @action="fetchDebts" /></template>
          <el-table
            :data="debtList"
            v-loading="debtLoading"
            stripe
            empty-text="暂无欠款客户"
            row-key="customer_id"
          >
          <el-table-column type="expand">
            <template #default="{ row }">
              <div v-if="row.standalone_orders?.length" style="padding: 12px 24px">
                <strong>独立订单应收</strong>
                <el-table :data="row.standalone_orders" border style="margin-top: 10px">
                  <el-table-column prop="order_no" label="订单编号" min-width="180" />
                  <el-table-column prop="project_name" label="项目" min-width="180" />
                  <el-table-column prop="total_amount" label="结算金额" width="130" />
                  <el-table-column prop="unpaid_amount" label="待收" width="130" />
                  <el-table-column label="操作" width="160"><template #default="{ row: direct }"><el-button text type="primary" @click="router.push(`/orders/${direct.id}?tab=changes`)">查看订单及收付款</el-button></template></el-table-column>
                </el-table>
              </div>
              <!-- 合同（主要） -->
              <template v-if="row.contracts?.length">
                <div style="margin: 8px 0 4px 48px; font-weight: 600; color: var(--ad-text);">合同</div>
                <el-table :data="row.contracts" size="small" stripe style="margin: 4px 0 12px 48px; width: calc(100% - 48px)">
                  <el-table-column type="expand">
                    <template #default="{ row: ct }">
                      <div v-if="!ct.orders?.length && !ct.quotes?.length" style="padding: 8px 16px; color: #999">暂无关联单据</div>
                      <template v-if="ct.orders?.length">
                        <div style="margin: 4px 0 4px 24px; font-weight: 600; font-size: 13px;">关联订单</div>
                        <el-table :data="ct.orders" size="small" stripe style="margin: 2px 0 8px 24px; width: calc(100% - 48px)">
                          <el-table-column prop="order_no" label="订单编号" width="180" />
                          <el-table-column label="部门/科室" width="120">
                            <template #default="{ row: o }">{{ o.department || '-' }}</template>
                          </el-table-column>
                          <el-table-column prop="project_name" label="项目名称" min-width="200" />
                          <el-table-column label="订单金额" width="120">
                              <template #default="{ row: o }">{{ formatMoney(o.total_amount) }}</template>
                          </el-table-column>
                          <el-table-column label="已收" width="120">
                              <template #default="{ row: o }">{{ formatMoney(o.paid_amount) }}</template>
                          </el-table-column>
                          <el-table-column label="欠款" width="120">
                            <template #default="{ row: o }">
                              <span class="text-danger">{{ formatMoney(o.unpaid_amount) }}</span>
                            </template>
                          </el-table-column>
                          <el-table-column label="状态" width="100">
                            <template #default="{ row: o }">
                              <StatusTag :status="o.status_view || o.status" size="sm" />
                            </template>
                          </el-table-column>
                        </el-table>
                      </template>
                      <template v-if="ct.quotes?.length">
                        <div style="margin: 4px 0 4px 24px; font-weight: 600; font-size: 13px;">关联报价</div>
                        <el-table :data="ct.quotes" size="small" stripe style="margin: 2px 0 8px 24px; width: calc(100% - 48px)">
                          <el-table-column prop="quote_no" label="报价编号" width="180" />
                          <el-table-column label="部门/科室" width="120">
                            <template #default="{ row: o }">{{ o.department || '-' }}</template>
                          </el-table-column>
                          <el-table-column prop="project_name" label="项目名称" min-width="200" />
                          <el-table-column label="金额" width="120">
                              <template #default="{ row: q }">{{ formatMoney(q.total_amount) }}</template>
                          </el-table-column>
                          <el-table-column label="状态" width="100">
                            <template #default="{ row: q }">
                              <StatusTag :status="q.status_view || q.status" size="sm" />
                            </template>
                          </el-table-column>
                        </el-table>
                      </template>
                    </template>
                  </el-table-column>
                  <el-table-column prop="contract_no" label="合同编号" width="180" />
                  <el-table-column prop="project_name" label="合同名称" min-width="180" />
                  <el-table-column prop="contract_type" label="合同类型" width="100" />
                  <el-table-column label="合同金额" width="120">
                    <template #default="{ row: ct }">{{ formatMoney(ct.total_amount) }}</template>
                  </el-table-column>
                  <el-table-column label="已收" width="120">
                    <template #default="{ row: ct }">{{ formatMoney(ct.paid_amount) }}</template>
                  </el-table-column>
                  <el-table-column label="欠款" width="120">
                    <template #default="{ row: ct }">
                      <span class="text-danger">{{ formatMoney(ct.unpaid_amount) }}</span>
                    </template>
                  </el-table-column>
                  <el-table-column label="类型" width="100">
                    <template #default="{ row: ct }">
                      <el-tag v-if="ct.contract_type === '框架合同'" type="warning" size="small">框架</el-tag>
                      <el-tag v-else type="primary" size="small">常规</el-tag>
                    </template>
                  </el-table-column>
                  <el-table-column label="状态" width="100">
                    <template #default="{ row: ct }">
                      <StatusTag :status="ct.status_view || ct.status" size="sm" />
                    </template>
                  </el-table-column>
                  <el-table-column v-if="canAdjustAllocation" label="操作" width="150" fixed="right">
                    <template #default="{ row: ct }">
                      <el-button text type="primary" size="small" @click="openAllocationAdjustment(ct)">调整收款分配</el-button>
                    </template>
                  </el-table-column>
                </el-table>
              </template>
            </template>
          </el-table-column>
          <el-table-column prop="customer_name" label="客户名称" min-width="160" />
          <el-table-column label="合同" width="60" align="center">
            <template #default="{ row }">{{ row.contract_count }}</template>
          </el-table-column>
          <el-table-column label="合同总额" width="120">
            <template #default="{ row }">{{ formatMoney(row.total_order_amount) }}</template>
          </el-table-column>
          <el-table-column label="已收金额" width="120">
            <template #default="{ row }">{{ formatMoney(row.total_paid) }}</template>
          </el-table-column>
          <el-table-column label="欠款金额" width="120">
            <template #default="{ row }">
              <span class="text-danger">{{ formatMoney(row.debt_amount) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="最后收款" width="120">
            <template #default="{ row }">{{ formatDate(row.last_payment_date) || '-' }}</template>
          </el-table-column>
          </el-table>
        </DataTableShell>
      </el-tab-pane>

      <el-tab-pane label="收款记录" name="payments">
        <PageToolbar aria-label="收款记录筛选">
          <el-select v-model="receiptView" aria-label="收款来源" style="width: 135px" @change="changeView">
            <el-option v-if="canReadBank" label="银行台账" value="bank" />
            <el-option :label="canReadBank ? '其他收款' : '收款明细'" value="payments" />
            <el-option label="历史归档" value="archive" />
          </el-select>
          <template v-if="receiptView === 'bank'">
            <el-select v-model="filters.account" placeholder="收款账户" clearable filterable style="width: 200px" @change="search">
              <el-option v-for="account in accounts" :key="account.id" :label="account.label" :value="account.id" />
            </el-select>
            <el-select v-model="filters.status" placeholder="关联状态" clearable style="width: 130px" @change="search">
              <el-option label="待关联" value="unlinked" />
              <el-option label="已关联" value="linked" />
              <el-option label="待核对" value="review" />
            </el-select>
            <el-date-picker
              v-model="filters.period"
              type="daterange"
              value-format="YYYY-MM-DD"
              start-placeholder="开始日期"
              end-placeholder="结束日期"
              @change="search"
            />
            <el-input
              v-model="filters.keyword"
              placeholder="户名、摘要、合同编号"
              clearable
              maxlength="120"
              style="width: 205px"
              @keyup.enter="search"
              @clear="search"
            />
          </template>
          <el-select
            v-if="contractOptions.length"
            v-model="filters.contract"
            placeholder="筛选合同"
            clearable
            filterable
            style="width: 230px"
            @change="search"
          >
            <el-option v-for="c in contractOptions" :key="c.id" :label="formatContractOption(c)" :value="c.id" />
          </el-select>
          <el-select v-if="orderOptions.length || filters.order" v-model="filters.order" placeholder="筛选订单" clearable filterable style="width: 190px" @change="search">
            <el-option v-for="o in orderOptions" :key="o.id" :label="formatOrderOption(o)" :value="o.id" />
          </el-select>
          <el-select v-if="debtList.length" v-model="filters.customer" placeholder="筛选客户" clearable filterable style="width: 175px" @change="search">
            <el-option v-for="customer in debtList" :key="customer.customer_id" :label="customer.customer_name" :value="customer.customer_id" />
          </el-select>
          <el-button type="primary" @click="search">搜索</el-button>
          <el-button v-if="hasFilters" @click="clearFilters">清空</el-button>
        </PageToolbar>

        <p v-if="associationOrder && receiptView === 'bank'" class="form-hint">从下方选择到账流水，关联时可分配给当前订单。</p>
        <p v-if="receiptView === 'archive'" class="form-hint">历史收款及原分配供查账使用，当前应收按有效收款重新计算。</p>

        <DataTableShell :state="paymentTableState" aria-label="收款记录">
          <template #error><StatePanel state="error" action-label="重试" @action="fetchPayments" /></template>
          <el-table v-if="receiptView === 'bank'" :data="bankReceipts" v-loading="paymentLoading" stripe row-key="id" empty-text="暂无符合条件的主营业务收入">
            <el-table-column prop="entry_date" label="到账日期" width="115" />
            <el-table-column label="收款账户" min-width="175">
              <template #default="{ row }">{{ accountLabel(row) }}</template>
            </el-table-column>
            <el-table-column prop="counterparty_name" label="对方户名" min-width="180" show-overflow-tooltip>
              <template #default="{ row }">{{ row.counterparty_name || '—' }}</template>
            </el-table-column>
            <el-table-column prop="summary" label="摘要" min-width="165" show-overflow-tooltip />
            <el-table-column label="金额" width="135" align="right">
              <template #default="{ row }">{{ formatMoney(Number(row.amount)) }}</template>
            </el-table-column>
            <el-table-column label="关联合同" min-width="165">
              <template #default="{ row }">
                <router-link v-if="row.contract_id && auth.can('contract:read')" :to="{ name: 'ContractDetail', params: { id: row.contract_id } }">
                  {{ row.contract_no }}
                </router-link>
                <span v-else>{{ row.contract_no || '—' }}</span>
              </template>
            </el-table-column>
            <el-table-column label="状态" width="100">
              <template #default="{ row }">
                <el-tag v-if="row.status === 'linked'" size="small" type="success">已关联</el-tag>
                <el-tag v-else-if="row.status === 'review'" size="small" type="warning" title="涉及历史退款或预收转分配">待核对</el-tag>
                <el-tag v-else size="small" type="info">待关联</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="120" fixed="right">
              <template #default="{ row }">
                <el-button v-if="row.status === 'unlinked' && canAssociate" text type="primary" size="small" @click="openAssociation(row)">关联</el-button>
                <el-button v-if="row.status === 'linked' && canUnlink" text type="danger" size="small" :disabled="saving" @click="handleUnlink(row)">解除关联</el-button>
              </template>
            </el-table-column>
          </el-table>
          <el-table v-else :data="paymentList" v-loading="paymentLoading" stripe row-key="id">
            <el-table-column prop="payment_no" label="收款编号" width="180" />
            <el-table-column prop="contract_no" label="合同编号" width="160" />
            <el-table-column label="分配订单" min-width="160">
              <template #default="{ row }">{{ formatPaymentAllocation(row) }}</template>
            </el-table-column>
            <el-table-column prop="customer_name" label="客户名称" min-width="160" />
            <el-table-column label="金额" width="135" align="right">
              <template #default="{ row }">{{ formatMoney(row.amount) }}</template>
            </el-table-column>
            <el-table-column label="收款日期" width="120">
              <template #default="{ row }">{{ formatDate(row.paid_at) }}</template>
            </el-table-column>
            <el-table-column label="状态" width="100">
              <template #default="{ row }">
                <el-tag v-if="receiptView === 'archive'" size="small" type="info">已归档</el-tag>
                <StatusTag v-else :status="row.status_view || (row.is_voided ? 'voided' : 'active')" size="sm" />
              </template>
            </el-table-column>
            <el-table-column prop="remark" label="摘要" min-width="175" />
            <el-table-column v-if="receiptView === 'archive'" label="凭证" width="95">
              <template #default="{ row }">
                <a v-if="receiptFileUrl(row.receipt_url)" :href="receiptFileUrl(row.receipt_url)" target="_blank" rel="noopener noreferrer">查看</a>
                <span v-else>—</span>
              </template>
            </el-table-column>
            <el-table-column v-if="receiptView !== 'archive' && canUnlink" label="操作" width="95" fixed="right">
              <template #default="{ row }">
                <el-button v-if="!row.is_voided && !row.bank_sourced" text type="danger" size="small" @click="handleVoid(row)">作废</el-button>
              </template>
            </el-table-column>
          </el-table>
          <template #footer>
            <el-pagination
              v-if="payTotal > 0"
              v-model:current-page="payPage"
              v-model:page-size="payPageSize"
              :page-sizes="[10, 20, 50, 100]"
              :total="payTotal"
              layout="total, sizes, prev, pager, next"
              @change="fetchPayments"
            />
          </template>
        </DataTableShell>
      </el-tab-pane>
    </el-tabs>

    <el-dialog v-model="showDialog" title="关联合同" width="min(640px, 94vw)" :close-on-click-modal="false">
      <template v-if="selectedReceipt">
        <el-descriptions :column="2" border size="small" class="receipt-description">
          <el-descriptions-item label="到账日期">{{ selectedReceipt.entry_date }}</el-descriptions-item>
          <el-descriptions-item label="收款账户">{{ accountLabel(selectedReceipt) }}</el-descriptions-item>
          <el-descriptions-item label="对方户名">{{ selectedReceipt.counterparty_name || '—' }}</el-descriptions-item>
          <el-descriptions-item label="本次关联金额">{{ formatMoney(Number(selectedReceipt.amount)) }}</el-descriptions-item>
          <el-descriptions-item v-if="selectedReceipt.summary" label="摘要" :span="2">{{ selectedReceipt.summary }}</el-descriptions-item>
        </el-descriptions>
        <el-form label-position="top">
          <el-form-item label="收款合同" required>
            <el-select v-model="form.contract" placeholder="搜索合同编号、合同名称或客户" filterable clearable :loading="debtLoading" style="width: 100%" @change="chooseContract">
              <el-option v-for="contract in associationContracts" :key="contract.id" :label="formatContractOption(contract)" :value="contract.id" />
            </el-select>
          </el-form-item>
          <el-form-item v-if="selectedContract" label="分配订单">
            <el-select v-model="form.order" placeholder="按合同自动分配" filterable clearable style="width: 100%">
              <el-option v-for="order in selectedContractOrders" :key="order.id" :label="formatOrderOption(order)" :value="order.id" />
            </el-select>
            <div class="form-hint">未指定订单时，系统按合同关联订单分配，余款记在合同下。</div>
          </el-form-item>
          <el-descriptions v-if="selectedContract" :column="2" border size="small">
            <el-descriptions-item label="合同金额">{{ formatMoney(selectedContract.total_amount) }}</el-descriptions-item>
            <el-descriptions-item label="累计已收">{{ formatMoney(selectedContract.paid_amount) }}</el-descriptions-item>
            <el-descriptions-item label="当前待收">{{ formatMoney(selectedContract.unpaid_amount) }}</el-descriptions-item>
            <el-descriptions-item label="关联后待收">{{ associationError ? '—' : formatMoney(remainingAfterLink) }}</el-descriptions-item>
          </el-descriptions>
          <el-alert v-if="associationError" :title="associationError" type="warning" :closable="false" class="association-alert" />
        </el-form>
      </template>
      <template #footer>
        <el-button :disabled="saving" @click="showDialog = false">取消</el-button>
        <el-button type="primary" :disabled="!selectedContract || !!associationError" :loading="saving" @click="confirmAssociation">确认关联</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="allocationDialogVisible"
      :title="allocationDialogTitle"
      width="min(1120px, 96vw)"
      :close-on-click-modal="false"
      destroy-on-close
    >
      <div v-loading="allocationLoading" class="allocation-editor">
        <el-alert v-if="allocationRequestError && !allocationPlan" :title="allocationRequestError" type="error" :closable="false" />
        <template v-if="allocationPlan">
          <el-alert
            title="调整只改变合同内收款归属，到账金额、收款日期和银行台账流水保持不变。"
            description="保存会追加分配变更记录；按现有资金安全规则，调整后的收款不能直接作废或解除关联。若合同关联本身错误，请先解除关联并重新关联合同。"
            type="info"
            :closable="false"
            show-icon
          />
          <el-descriptions :column="4" border size="small" class="allocation-summary">
            <el-descriptions-item label="客户">{{ allocationPlan.contract.customer_name }}</el-descriptions-item>
            <el-descriptions-item label="合同金额">{{ formatMoney(Number(allocationPlan.contract.total_amount)) }}</el-descriptions-item>
            <el-descriptions-item label="合同已收（固定）">{{ formatMoney(Number(allocationPlan.contract.paid_amount)) }}</el-descriptions-item>
            <el-descriptions-item label="合同待收">{{ formatMoney(Number(allocationPlan.contract.unpaid_amount)) }}</el-descriptions-item>
          </el-descriptions>

          <div class="allocation-section-heading">订单余额预览</div>
          <el-table :data="allocationPlan.orders" size="small" border stripe>
            <el-table-column prop="order_no" label="订单编号" width="170" />
            <el-table-column prop="project_name" label="项目名称" min-width="170" show-overflow-tooltip />
            <el-table-column label="订单金额" width="125" align="right">
              <template #default="{ row }">{{ formatMoney(Number(row.total_amount)) }}</template>
            </el-table-column>
            <el-table-column label="当前已收" width="125" align="right">
              <template #default="{ row }">{{ formatMoney(Number(row.paid_amount)) }}</template>
            </el-table-column>
            <el-table-column label="调整后已收" width="135" align="right">
              <template #default="{ row }">{{ formatMoney(proposedOrderPaid(row)) }}</template>
            </el-table-column>
            <el-table-column label="调整后待收" width="135" align="right">
              <template #default="{ row }">
                <span :class="proposedOrderUnpaid(row) > 0 ? 'text-danger' : 'text-success'">
                  {{ formatMoney(proposedOrderUnpaid(row)) }}
                </span>
              </template>
            </el-table-column>
          </el-table>

          <div class="allocation-toolbar">
            <span class="form-hint">每笔收款可拆分到多个订单；保留在“合同预收/暂不分配”的金额仍计入合同已收。</span>
            <div>
              <el-button size="small" :disabled="!editableAllocationPayments.length" @click="autoAllocateByUnpaid">按待收余额生成草案</el-button>
              <el-button size="small" :disabled="!editableAllocationPayments.length" @click="restoreAllocationDraft">恢复当前分配</el-button>
            </div>
          </div>

          <div v-if="!allocationPlan.payments.length" class="form-hint">该合同暂无可查看的有效收款记录。</div>
          <el-card v-for="payment in allocationPlan.payments" :key="payment.payment_id" shadow="never" class="allocation-receipt-card">
            <template #header>
              <div class="allocation-receipt-header">
                <strong>{{ payment.payment_no }}</strong>
                <span>{{ Number(payment.amount) < 0 ? '退款' : '到账' }} {{ formatMoney(Number(payment.amount)) }}</span>
                <span>{{ formatDate(payment.paid_at) || '日期未登记' }}</span>
                <el-tag size="small" :type="payment.bank_sourced ? 'success' : 'info'">{{ payment.bank_sourced ? '银行台账' : '其他收款' }}</el-tag>
                <el-tag v-if="payment.inferred_legacy" size="small" type="warning">按历史订单归属识别</el-tag>
                <el-tag v-if="!payment.editable" size="small" type="warning">只读</el-tag>
              </div>
            </template>
            <template v-if="payment.editable">
              <el-table :data="allocationTargets" size="small" border>
                <el-table-column prop="label" label="分配目标" min-width="200" />
                <el-table-column label="本次分配金额" width="230" align="right">
                  <template #default="{ row: target }">
                    <el-input-number
                      v-model="allocationDraft[payment.payment_id][target.key]"
                      :min="0"
                      :precision="2"
                      :step="1"
                      controls-position="right"
                      :disabled="allocationSaving"
                    />
                  </template>
                </el-table-column>
              </el-table>
              <div class="form-hint">
                本次可调整分配 {{ formatMoney(Number(payment.allocated_total)) }}；未进入合同分配的 {{ formatMoney(Number(payment.unallocated_amount)) }} 会保持原状。
              </div>
            </template>
            <template v-else>
              <el-alert :title="payment.lock_reason || '该收款当前不可调整'" type="warning" :closable="false" />
              <el-table v-if="payment.allocations.length" :data="payment.allocations" size="small" border style="margin-top: 8px">
                <el-table-column prop="order_no" label="当前归属" min-width="220" />
                <el-table-column label="金额" width="160" align="right">
                  <template #default="{ row }">{{ formatMoney(Number(row.amount)) }}</template>
                </el-table-column>
              </el-table>
            </template>
          </el-card>

          <el-form label-position="top" class="allocation-reason-form">
            <el-form-item label="调整原因（写入操作日志）" required>
              <el-input v-model="allocationReason" type="textarea" :rows="2" maxlength="500" show-word-limit placeholder="例如：按客户指定的订单重新核对收款归属" />
            </el-form-item>
          </el-form>
          <el-alert v-if="allocationValidationError" :title="allocationValidationError" type="warning" :closable="false" />
          <el-alert v-if="allocationRequestError" type="error" :closable="false" class="allocation-request-error">
            <template #title>{{ allocationRequestError }}</template>
            <el-button v-if="allocationRequestError.includes('已被其他操作更新')" link type="primary" @click="reloadAllocationPlan">
              加载最新方案并重置草案
            </el-button>
          </el-alert>
        </template>
      </div>
      <template #footer>
        <el-button :disabled="allocationSaving" @click="allocationDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="allocationSaving" :disabled="!canSaveAllocation" @click="saveAllocationAdjustment">确认调整</el-button>
      </template>
    </el-dialog>
  </AppPage>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  adjustContractAllocationPlan,
  getBankReceipts,
  getContractAllocationPlan,
  getPayments,
  voidPayment,
  getCustomerDebt,
  linkBankReceipt,
  unlinkBankReceipt,
  type BankReceipt,
  type BankReceiptStatus,
  type ContractAllocationPlan,
  type ContractAllocationPlanOrder,
} from '@/api/payments'
import { getCompanyAccountOptions, type CompanyAccount } from '@/api/companyAccounts'
import type { CustomerDebtContract, CustomerDebtItem, CustomerDebtOrder, PaymentResponse } from '@/types/api'
import { useAuthStore } from '@/stores/auth'
import { getErrorMessage } from '@/utils/error'
import { formatDate } from '@/utils/datetime'
import { formatMoney } from '@/utils/format'
import { AppPage, DataTableShell, PageHeader, PageToolbar, StatePanel, StatusTag } from '@/components/ui'

type ContractOption = CustomerDebtContract & { customer_name: string }
type ReceiptView = 'bank' | 'payments' | 'archive'
const CONTRACT_ALLOCATION_KEY = '__contract_credit__'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const canReadBank = computed(() => auth.can('company_account:ledger_read'))
const canRegisterInLedger = computed(() => auth.canAll(['company_account:ledger_read', 'company_account:ledger_create']))
const canAssociate = computed(() => canReadBank.value && auth.canAll(['payment:create', 'report:view_financial']))
const canUnlink = computed(() => auth.can('payment:void'))
const canAdjustAllocation = computed(() => auth.canAll(['payment:read', 'payment:allocate', 'report:view_financial']))

const activeTab = ref('debt')
const debtLoading = ref(false)
const debtError = ref(false)
const debtList = ref<CustomerDebtItem[]>([])
const debtTableState = computed(() => {
  if (debtError.value) return 'error' as const
  if (debtLoading.value) return 'loading' as const
  return debtList.value.length ? 'ready' as const : 'empty' as const
})
const stats = computed(() => ({
  totalOrder: debtList.value.reduce((sum, customer) => sum + customer.total_order_amount, 0),
  totalPaid: debtList.value.reduce((sum, customer) => sum + customer.total_paid, 0),
  totalDebt: debtList.value.reduce((sum, customer) => sum + customer.debt_amount, 0),
}))

async function fetchDebts() {
  if (!auth.can('report:view_financial')) return
  debtLoading.value = true
  debtError.value = false
  try {
    debtList.value = await getCustomerDebt()
  } catch {
    debtError.value = true
  } finally {
    debtLoading.value = false
  }
}

const receiptView = ref<ReceiptView>(canReadBank.value ? 'bank' : 'payments')
const accounts = ref<CompanyAccount[]>([])
const filters = reactive({
  account: '', contract: '', order: '', customer: '', entry: '', keyword: '',
  status: '' as BankReceiptStatus | '',
  period: null as [string, string] | null,
})
const associationOrder = ref('')
const paymentLoading = ref(false)
const paymentError = ref(false)
const bankReceipts = ref<BankReceipt[]>([])
const paymentList = ref<PaymentResponse[]>([])
const payTotal = ref(0)
const payPage = ref(1)
const payPageSize = ref(20)
let requestSequence = 0

const contractOptions = computed<ContractOption[]>(() => debtList.value.flatMap(customer =>
  (customer.contracts || []).map(contract => ({ ...contract, customer_name: customer.customer_name })),
))
const orderOptions = computed(() => Array.from(new Map(
  debtList.value.flatMap(customer => [
    ...(customer.standalone_orders || []), ...(customer.contracts || []).flatMap(contract => contract.orders || []),
  ]).map(order => [order.id, order]),
).values()))
const hasFilters = computed(() => Object.values(filters).some(Boolean) || !!associationOrder.value)
const paymentTableState = computed(() => {
  if (paymentError.value) return 'error' as const
  if (paymentLoading.value) return 'loading' as const
  const rows = receiptView.value === 'bank' ? bankReceipts.value : paymentList.value
  return rows.length ? 'ready' as const : 'empty' as const
})

async function fetchPayments() {
  const sequence = ++requestSequence
  paymentLoading.value = true
  paymentError.value = false
  try {
    const common = {
      page: payPage.value, page_size: payPageSize.value,
      order_id: filters.order || undefined, contract_id: filters.contract || undefined,
      customer_id: filters.customer || undefined,
    }
    if (receiptView.value === 'bank') {
      const result = await getBankReceipts({
        ...common, account_id: filters.account || undefined, status: filters.status || undefined,
        start_date: filters.period?.[0], end_date: filters.period?.[1],
        keyword: filters.keyword.trim() || undefined, entry_id: filters.entry || undefined,
      })
      if (sequence !== requestSequence) return
      bankReceipts.value = result.items
      payTotal.value = result.total
    } else {
      const result = await getPayments({
        ...common, archived: receiptView.value === 'archive',
        exclude_bank_receipts: receiptView.value !== 'archive' && canReadBank.value,
      })
      if (sequence !== requestSequence) return
      paymentList.value = result.items
      payTotal.value = result.total
    }
  } catch {
    if (sequence === requestSequence) paymentError.value = true
  } finally {
    if (sequence === requestSequence) paymentLoading.value = false
  }
}

function search() {
  payPage.value = 1
  void fetchPayments()
}

function changeView() {
  payTotal.value = 0
  search()
}

function clearFilters() {
  associationOrder.value = ''
  Object.assign(filters, { account: '', contract: '', order: '', customer: '', entry: '', keyword: '', status: '', period: null })
  search()
}

function applyRoute() {
  const orderId = typeof route.query.order_id === 'string' ? route.query.order_id : ''
  associationOrder.value = typeof route.query.associate_order_id === 'string' ? route.query.associate_order_id : ''
  filters.entry = typeof route.query.bank_entry_id === 'string' ? route.query.bank_entry_id : ''
  filters.order = orderId
  if (route.query.section === 'payments' || orderId || associationOrder.value || filters.entry) {
    activeTab.value = 'payments'
  }
  if (associationOrder.value && canReadBank.value) filters.status = 'unlinked'
  search()
}

function openLedgerRegistration() {
  void router.push({ name: 'BankLedger', query: {
    action: 'register_income',
    ...(filters.account ? { account_id: filters.account } : {}),
    ...(associationOrder.value || filters.order ? { order_id: associationOrder.value || filters.order } : {}),
  } })
}

function accountLabel(row: BankReceipt) {
  return row.account_last_four ? `${row.account_name}（尾号 ${row.account_last_four}）` : row.account_name
}

function formatContractOption(contract: ContractOption) {
  return `${contract.contract_no} · ${contract.customer_name} · ${contract.project_name}`
}

function formatOrderOption(order: CustomerDebtOrder) {
  return `${order.order_no} · ${order.project_name} · 待收 ${formatMoney(order.unpaid_amount)}`
}

function formatPaymentAllocation(row: PaymentResponse) {
  if (!row.allocations?.length) return row.order_no || '—'
  const totals = new Map<string, { label: string; amount: number }>()
  for (const allocation of row.allocations) {
    const key = allocation.document_id || CONTRACT_ALLOCATION_KEY
    const existing = totals.get(key)
    const label = allocation.document_id
      ? orderOptions.value.find(order => order.id === allocation.document_id)?.order_no || row.order_no || '订单'
      : '合同预收'
    totals.set(key, { label, amount: (existing?.amount || 0) + Number(allocation.amount || 0) })
  }
  return [...totals.values()].filter(item => Math.abs(item.amount) >= 0.005).map(item => item.label).join('、') || '—'
}

function receiptFileUrl(path?: string) {
  const relative = path?.replace(/^\/?uploads\//, '')
  if (!relative || relative.startsWith('/') || /^[a-z]+:/i.test(relative)) return ''
  const segments = relative.split('/')
  if (segments.some(segment => !segment || segment === '.' || segment === '..' || segment.includes('\\'))) return ''
  return '/uploads/' + segments.map(encodeURIComponent).join('/')
}

const showDialog = ref(false)
const saving = ref(false)
const selectedReceipt = ref<BankReceipt | null>(null)
const form = reactive({ contract: '', order: '' })

const allocationDialogVisible = ref(false)
const allocationLoading = ref(false)
const allocationSaving = ref(false)
const allocationPlan = ref<ContractAllocationPlan | null>(null)
const allocationContractId = ref('')
const allocationContractNo = ref('')
const allocationReason = ref('')
const allocationRequestError = ref('')
const allocationDraft = reactive<Record<string, Record<string, number>>>({})
const allocationDialogTitle = computed(() => `调整合同收款分配 · ${allocationContractNo.value || ''}`)
const allocationTargets = computed(() => [
  { key: CONTRACT_ALLOCATION_KEY, label: '合同预收 / 暂不分配' },
  ...(allocationPlan.value?.orders || []).map(order => ({ key: order.id, label: `${order.order_no} · ${order.project_name}` })),
])
const editableAllocationPayments = computed(() => allocationPlan.value?.payments.filter(payment => payment.editable) || [])

function cents(value: string | number | null | undefined) {
  return Math.round(Number(value || 0) * 100)
}

function fromCents(value: number) {
  return value / 100
}

function initializeAllocationDraft(plan: ContractAllocationPlan) {
  for (const key of Object.keys(allocationDraft)) delete allocationDraft[key]
  for (const payment of plan.payments) {
    if (!payment.editable) continue
    const values: Record<string, number> = { [CONTRACT_ALLOCATION_KEY]: 0 }
    for (const order of plan.orders) values[order.id] = 0
    for (const line of payment.allocations) {
      const key = line.order_id || CONTRACT_ALLOCATION_KEY
      if (key in values) values[key] = fromCents(cents(line.amount))
    }
    allocationDraft[payment.payment_id] = values
  }
}

function allocationDraftTotalCents(paymentId: string) {
  return Object.values(allocationDraft[paymentId] || {}).reduce((sum, amount) => sum + cents(amount), 0)
}

const hasAllocationChanges = computed(() => {
  const plan = allocationPlan.value
  if (!plan) return false
  return plan.payments.some(payment => {
    if (!payment.editable) return false
    const draft = allocationDraft[payment.payment_id] || {}
    const current = new Map(payment.allocations.map(line => [line.order_id || CONTRACT_ALLOCATION_KEY, cents(line.amount)]))
    return allocationTargets.value.some(target => cents(draft[target.key]) !== (current.get(target.key) || 0))
  })
})

const allocationValidationError = computed(() => {
  const plan = allocationPlan.value
  if (!plan) return ''
  for (const payment of editableAllocationPayments.value) {
    if (allocationDraftTotalCents(payment.payment_id) !== cents(payment.allocated_total)) {
      return `${payment.payment_no} 的分配合计需要保持 ${formatMoney(Number(payment.allocated_total))}。`
    }
  }
  for (const order of plan.orders) {
    const editableCents = editableAllocationPayments.value.reduce(
      (sum, payment) => sum + cents(allocationDraft[payment.payment_id]?.[order.id]), 0,
    )
    const plannedCents = cents(order.fixed_paid_amount) + editableCents
    const currentCents = cents(order.paid_amount)
    const limitCents = cents(order.total_amount)
    if (plannedCents < 0) return `${order.order_no} 调整后已收金额不能小于零。`
    if (plannedCents > limitCents && plannedCents > currentCents) return `${order.order_no} 调整后会新增超收，请重新分配。`
  }
  return ''
})

const canSaveAllocation = computed(() => Boolean(
  allocationPlan.value
  && editableAllocationPayments.value.length
  && hasAllocationChanges.value
  && allocationReason.value.trim()
  && !allocationValidationError.value
  && !allocationRequestError.value
  && !allocationLoading.value
  && !allocationSaving.value,
))

function proposedOrderPaid(order: ContractAllocationPlanOrder) {
  const editableCents = editableAllocationPayments.value.reduce(
    (sum, payment) => sum + cents(allocationDraft[payment.payment_id]?.[order.id]), 0,
  )
  return fromCents(cents(order.fixed_paid_amount) + editableCents)
}

function proposedOrderUnpaid(order: ContractAllocationPlanOrder) {
  return Math.max(0, fromCents(cents(order.total_amount) - cents(proposedOrderPaid(order))))
}

async function openAllocationAdjustment(contract: ContractOption) {
  if (!canAdjustAllocation.value) return
  allocationContractId.value = contract.id
  allocationContractNo.value = contract.contract_no
  allocationDialogVisible.value = true
  allocationLoading.value = true
  allocationPlan.value = null
  allocationRequestError.value = ''
  allocationReason.value = ''
  try {
    const plan = await getContractAllocationPlan(contract.id)
    allocationPlan.value = plan
    initializeAllocationDraft(plan)
  } catch (error) {
    allocationRequestError.value = getErrorMessage(error, '读取合同收款分配失败')
    ElMessage.error(allocationRequestError.value)
  } finally {
    allocationLoading.value = false
  }
}

function restoreAllocationDraft() {
  if (!allocationPlan.value) return
  initializeAllocationDraft(allocationPlan.value)
  allocationReason.value = ''
  allocationRequestError.value = ''
}

function autoAllocateByUnpaid() {
  const plan = allocationPlan.value
  if (!plan) return
  const projected = new Map(plan.orders.map(order => [order.id, cents(order.fixed_paid_amount)]))
  for (const payment of editableAllocationPayments.value) {
    let remaining = cents(payment.allocated_total)
    const draft = allocationDraft[payment.payment_id]
    for (const target of allocationTargets.value) draft[target.key] = 0
    for (const order of plan.orders) {
      if (remaining <= 0) break
      const alreadyPaid = projected.get(order.id) || 0
      const capacity = Math.max(0, cents(order.total_amount) - alreadyPaid)
      const assigned = Math.min(remaining, capacity)
      if (assigned <= 0) continue
      draft[order.id] = fromCents(assigned)
      projected.set(order.id, alreadyPaid + assigned)
      remaining -= assigned
    }
    draft[CONTRACT_ALLOCATION_KEY] = fromCents(remaining)
  }
}

async function reloadAllocationPlan() {
  if (!allocationContractId.value || allocationLoading.value) return
  try {
    await ElMessageBox.confirm('加载最新分配会丢弃当前未保存的调整。是否继续？', '刷新分配方案', {
      confirmButtonText: '加载最新方案', cancelButtonText: '继续编辑', type: 'warning',
    })
  } catch {
    return
  }
  allocationLoading.value = true
  try {
    const plan = await getContractAllocationPlan(allocationContractId.value)
    allocationPlan.value = plan
    initializeAllocationDraft(plan)
    allocationReason.value = ''
    allocationRequestError.value = ''
  } catch (error) {
    allocationRequestError.value = getErrorMessage(error, '刷新分配方案失败')
  } finally {
    allocationLoading.value = false
  }
}

async function saveAllocationAdjustment() {
  const plan = allocationPlan.value
  if (!plan || !canSaveAllocation.value) return
  const changedCount = editableAllocationPayments.value.filter(payment => {
    const current = new Map(payment.allocations.map(line => [line.order_id || CONTRACT_ALLOCATION_KEY, cents(line.amount)]))
    return allocationTargets.value.some(target => cents(allocationDraft[payment.payment_id]?.[target.key]) !== (current.get(target.key) || 0))
  }).length
  try {
    await ElMessageBox.confirm(
      `即将调整 ${changedCount} 笔收款的合同内分配。到账金额和银行流水不变，是否确认？`,
      '确认调整收款分配',
      { confirmButtonText: '确认调整', cancelButtonText: '返回检查', type: 'warning', distinguishCancelAndClose: true },
    )
  } catch {
    return
  }
  allocationSaving.value = true
  allocationRequestError.value = ''
  try {
    const updated = await adjustContractAllocationPlan(plan.contract.id, {
      expected_revision: plan.revision,
      reason: allocationReason.value.trim(),
      payments: editableAllocationPayments.value.map(payment => ({
        payment_id: payment.payment_id,
        allocations: allocationTargets.value.map(target => ({
          order_id: target.key === CONTRACT_ALLOCATION_KEY ? null : target.key,
          amount: Number(allocationDraft[payment.payment_id]?.[target.key] || 0).toFixed(2),
        })),
      })),
    })
    allocationPlan.value = updated
    initializeAllocationDraft(updated)
    allocationDialogVisible.value = false
    ElMessage.success('合同收款分配已调整，原到账流水保持不变')
    await Promise.all([fetchDebts(), fetchPayments()])
  } catch (error) {
    allocationRequestError.value = getErrorMessage(error, '调整合同收款分配失败')
    if ((error as { status?: number })?.status === 409) {
      allocationRequestError.value = '合同收款分配已被其他操作更新。你填写的草案仍保留，可加载最新方案后重新调整。'
    }
    ElMessage.error(allocationRequestError.value)
  } finally {
    allocationSaving.value = false
  }
}

const selectedContract = computed(() => contractOptions.value.find(contract => contract.id === form.contract))
const selectedContractOrders = computed(() => (selectedContract.value?.orders || []).filter(order =>
  order.status !== 'pending_confirm' && order.status !== 'cancelled' && order.unpaid_amount > 0,
))
const hintOrder = computed(() => associationOrder.value || selectedReceipt.value?.order_id || '')
const associationContracts = computed(() => {
  const counterparty = selectedReceipt.value?.counterparty_name?.trim()
  const score = (contract: ContractOption) =>
    (hintOrder.value && contract.orders?.some(order => order.id === hintOrder.value) ? 2 : 0)
    + (counterparty && counterparty === contract.customer_name ? 1 : 0)
  return contractOptions.value.filter(contract => !['cancelled', 'terminated'].includes(contract.status))
    .sort((a, b) => score(b) - score(a))
})
const associationError = computed(() => {
  if (!selectedReceipt.value || !selectedContract.value) return ''
  const amount = Number(selectedReceipt.value.amount)
  if (amount > selectedContract.value.unpaid_amount) return '流水金额超过合同待收，请核对合同或款项归属。'
  const order = selectedContractOrders.value.find(item => item.id === form.order)
  return order && amount > order.unpaid_amount ? '流水金额超过所选订单待收，请调整分配方式。' : ''
})
const remainingAfterLink = computed(() => Math.max(0,
  (selectedContract.value?.unpaid_amount || 0) - Number(selectedReceipt.value?.amount || 0),
))

function chooseContract() {
  form.order = selectedContractOrders.value.some(order => order.id === hintOrder.value) ? hintOrder.value : ''
}

function openAssociation(row: BankReceipt) {
  selectedReceipt.value = row
  form.contract = ''
  form.order = ''
  showDialog.value = true
  if (debtError.value || !contractOptions.value.length) void fetchDebts()
}

async function confirmAssociation() {
  const entry = selectedReceipt.value
  if (!entry || !selectedContract.value || associationError.value || saving.value) return
  saving.value = true
  try {
    await linkBankReceipt(entry.id, {
      contract_id: form.contract, order_id: form.order || undefined,
      expected_amount: entry.amount, expected_date: entry.entry_date,
    })
    ElMessage.success('已关联合同')
    showDialog.value = false
    await Promise.all([fetchDebts(), fetchPayments()])
  } catch (error) {
    if (!error || typeof error !== 'object' || !('status' in error)) {
      ElMessage.error(getErrorMessage(error, '关联合同失败'))
    }
  } finally {
    saving.value = false
  }
}

async function handleUnlink(row: BankReceipt) {
  if (!row.payment_id || saving.value) return
  try {
    const { value } = await ElMessageBox.prompt('解除后，本笔金额将恢复为合同待收。请输入原因。', '解除关联', {
      confirmButtonText: '解除关联', cancelButtonText: '取消',
      inputValidator: value => (!!value?.trim() && value.trim().length <= 500) || '请输入不超过 500 字的原因',
    })
    saving.value = true
    await unlinkBankReceipt(row.id, { payment_id: row.payment_id, reason: value.trim() })
    ElMessage.success('已解除关联')
    await Promise.all([fetchDebts(), fetchPayments()])
  } catch {
    // Cancellation and response failures are handled by the dialog or API client.
  } finally {
    saving.value = false
  }
}

async function handleVoid(row: PaymentResponse) {
  try {
    const { value } = await ElMessageBox.prompt('请输入作废原因', '作废收款', {
      confirmButtonText: '确定', cancelButtonText: '取消',
      inputValidator: value => !!value?.trim() || '请输入作废原因',
    })
    await voidPayment(row.id, { void_reason: value.trim() })
    ElMessage.success('已作废')
    await Promise.all([fetchDebts(), fetchPayments()])
  } catch (error) {
    if (error !== 'cancel' && error !== 'close') ElMessage.error(getErrorMessage(error, '作废收款失败'))
  }
}

onMounted(() => {
  if (!auth.can('report:view_financial')) activeTab.value = 'payments'
  void fetchDebts()
  if (canReadBank.value) {
    void getCompanyAccountOptions().then(rows => { accounts.value = rows }).catch(() => {})
  }
  applyRoute()
})
watch(() => [route.query.section, route.query.order_id, route.query.associate_order_id, route.query.bank_entry_id], applyRoute)
</script>

<style scoped>
.stat-card { text-align: center; border: 1px solid var(--ad-border); }
.stat-label { font-size: 13px; color: var(--ad-text-secondary); margin-bottom: 4px; }
.stat-value { font-size: 22px; font-weight: 700; color: var(--ad-text); }
.form-hint { margin-top: 4px; color: var(--ad-text-secondary); font-size: 12px; line-height: 1.5; }
.receipt-description { margin-bottom: 16px; }
.association-alert { margin-top: 12px; }
.allocation-editor { min-height: 120px; }
.allocation-summary { margin: 14px 0 18px; }
.allocation-section-heading { margin: 18px 0 8px; font-weight: 600; color: var(--ad-text); }
.allocation-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin: 14px 0 8px; }
.allocation-receipt-card { margin-top: 10px; }
.allocation-receipt-header { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.allocation-reason-form { margin-top: 18px; }
.allocation-request-error { margin-top: 12px; }
@media (max-width: 720px) {
  .allocation-toolbar { align-items: flex-start; }
  .allocation-summary :deep(.el-descriptions__body) { overflow-x: auto; }
  .allocation-receipt-header { gap: 8px; }
}
</style>
